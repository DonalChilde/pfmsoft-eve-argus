"""Corporation blueprint collection, rendering, and CLI regression tests."""

import asyncio
import csv
import json
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing, nullcontext
from dataclasses import asdict, dataclass, fields, replace
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Literal
from unittest.mock import AsyncMock, Mock

import msgspec
import pytest
from pfmsoft.eve_link import EsiError, EsiFailure, EsiResult, EsiSuccess, EveLink
from typer.testing import CliRunner
from whenever import Instant

from pfmsoft.eve_argus.dynamic.models import (
    CorporationBlueprintRecord,
    CorporationBlueprintsDataset,
)
from pfmsoft.eve_argus.esi import fetch
from pfmsoft.eve_argus.eve_sde_msgspec.models import Localized, TypesRecord
from pfmsoft.eve_argus.reports.corp_blueprints import (
    CorporationBlueprintsReport,
    classify_blueprint_quantity,
    collect_corporation_blueprints_report,
    collect_universe_name_ids,
)
from pfmsoft.eve_argus.reports.corp_blueprints_render import (
    render_corporation_blueprints_json,
    render_corporation_blueprints_markdown,
    render_missing_bpo_csv,
    render_owned_blueprints_csv,
)
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup

RELEASE = "20260101T000000Z"


@dataclass(slots=True, kw_only=True)
class Inputs:
    """In-memory source data and mocked ESI names for repeatable reports."""

    blueprints: CorporationBlueprintsDataset
    types: dict[int, TypesRecord]
    groups: dict[int, DerivedMarketGroup]
    names: AsyncMock


@pytest.fixture
def inputs(monkeypatch: pytest.MonkeyPatch) -> Inputs:
    """Include stacks, originals, copy-only ownership, and out-of-universe types."""
    blueprint = CorporationBlueprintRecord(
        corporation_id=98000001,
        item_id=1000000000001,
        type_id=100,
        location_id=60009454,
        location_flag="CorpSAG1",
        quantity=-1,
        material_efficiency=10,
        time_efficiency=12,
        runs=-1,
        response_metadata_id=1,
    )
    records = [
        blueprint,
        replace(
            blueprint,
            item_id=blueprint.item_id + 1,
            quantity=3,
            material_efficiency=9,
            time_efficiency=20,
        ),
        replace(
            blueprint,
            item_id=blueprint.item_id + 2,
            type_id=101,
            quantity=-2,
            runs=7,
            location_id=1040000000001,
        ),
        replace(
            blueprint, item_id=blueprint.item_id + 3, type_id=102, location_id=2004
        ),
    ]
    type_record = TypesRecord(
        typeID=100,
        name=Localized(en="Blueprint | A\nname"),
        marketGroupID=20,
        basePrice=123.45,
        groupID=1,
        portionSize=1,
        published=True,
    )
    group = DerivedMarketGroup(
        path_ids=(2,),
        path_names=("Blueprints",),
        type_ids=(),
    )
    response = EsiResult(
        input_index=0,
        request={},
        result=EsiSuccess(
            data=[
                {"id": 98000001, "name": "Example Corp", "category": "corporation"},
                {"id": 60009454, "name": "Station | A", "category": "station"},
            ],
            http_status=200,
            received_at=datetime(2026, 10, 18, tzinfo=UTC),
            expires_at=None,
            cache_status="miss",
        ),
    )
    names = AsyncMock(return_value=[response])
    monkeypatch.setattr(fetch, "universe_names", names)
    return Inputs(
        blueprints=CorporationBlueprintsDataset(
            corporation_id=98000001,
            response_metadata_id=1,
            received_at="2026-10-17T22:07:58.349474424Z",
            expires_at="2026-10-17T23:00:00Z",
            argus_expires_at=None,
            records={row.item_id: row for row in reversed(records)},
        ),
        types={
            100: type_record,
            101: msgspec.structs.replace(
                type_record,
                typeID=101,
                name=Localized(en="Copy only"),
                basePrice=msgspec.UNSET,
            ),
            102: msgspec.structs.replace(
                type_record,
                typeID=102,
                name=Localized(en="Unpublished"),
                published=False,
                marketGroupID=msgspec.UNSET,
            ),
            103: msgspec.structs.replace(
                type_record, typeID=103, name=Localized(en="Missing")
            ),
        },
        groups={
            2: group,
            20: replace(
                group,
                path_ids=(2, 20),
                path_names=("Blueprints", "Components"),
                type_ids=(100, 101, 103),
            ),
        },
        names=names,
    )


def collect(inputs: Inputs) -> CorporationBlueprintsReport:
    """Collect a report using a fixed clock and mocked network dependencies."""
    return asyncio.run(
        collect_corporation_blueprints_report(
            blueprints=inputs.blueprints,
            types=inputs.types,
            market_groups=inputs.groups,
            static_release_id=RELEASE,
            esi_link=Mock(spec=EveLink),
            generated_at=Instant.parse_iso("2026-10-18T00:00:00Z"),
        )
    )


@pytest.mark.parametrize(
    "quantity,kind,count",
    [
        (-1, "original", 1),
        (-2, "copy", 1),
        (1, "stack", 1),
        (5, "stack", 5),
    ],
)
def test_quantity_classification(quantity: int, kind: str, count: int) -> None:
    """Sentinels classify items without interpreting copy runs as copy counts."""
    assert classify_blueprint_quantity(quantity) == (kind, count)


@pytest.mark.parametrize("quantity", [0, -3, -100])
def test_invalid_quantity(quantity: int) -> None:
    """Unknown quantities cannot silently reduce or inflate original counts."""
    with pytest.raises(ValueError, match="quantity"):
        classify_blueprint_quantity(quantity)


def test_complete_collection(inputs: Inputs) -> None:
    """All source rows survive; copy-only types remain missing originals."""
    report = collect(inputs)
    assert len(report.inventory) == 4
    assert [row.item_id for row in report.inventory] == sorted(
        inputs.blueprints.records
    )
    for row in report.inventory:
        for field in fields(CorporationBlueprintRecord):
            assert getattr(row, field.name) == getattr(
                inputs.blueprints.records[row.item_id], field.name
            )
    owned = {row.type_id: row for row in report.owned_bpos}
    assert owned[100].quantity == 4
    assert (owned[100].material_efficiency, owned[100].time_efficiency) == (10, 12)
    assert owned[100].selected_item_id == 1000000000001
    assert owned[102].in_comparison_universe is False
    assert {row.type_id for row in report.missing_bpos} == {101, 103}
    assert report.inventory[2].blueprint_kind == "copy"
    assert report.inventory[2].item_count == 1
    assert report.inventory[2].runs == 7
    assert report.inventory[2].location_name == "UNKNOWN"
    assert report.inventory[3].location_name == "UNKNOWN"
    assert report.inventory[0].location_name == "Station | A"
    assert report.is_stale is True
    assert report.corporation_name == "Example Corp"
    inputs.names.assert_awaited_once()
    assert inputs.names.call_args.kwargs["ids"] == {98000001, 60009454}


@pytest.mark.parametrize(
    "root",
    [((2,), ()), ((1, 2), ("Root", "Blueprints")), ((), ())],
)
def test_native_blueprint_paths_reject_invalid_root_before_network(
    inputs: Inputs, root: tuple[tuple[int, ...], tuple[str, ...]]
) -> None:
    """Malformed native blueprint roots cannot define the comparison universe."""
    groups = {
        group_id: (group.path_ids, group.path_names)
        for group_id, group in inputs.groups.items()
    }
    groups[2] = root
    with pytest.raises(ValueError, match="blueprint market group root"):
        asyncio.run(
            collect_corporation_blueprints_report(
                blueprints=inputs.blueprints,
                types=inputs.types,
                market_groups=groups,
                static_release_id=RELEASE,
                esi_link=Mock(spec=EveLink),
                generated_at=Instant.parse_iso("2026-10-18T00:00:00Z"),
            )
        )
    inputs.names.assert_not_awaited()


@pytest.mark.parametrize(
    "location", [2004, 30000001, 59999999, 64000000, 2**31, 1040000000001]
)
def test_lookup_excludes_nonstation_namespaces(inputs: Inputs, location: int) -> None:
    """Only the station ID namespace is eligible for location resolution."""
    base = next(iter(inputs.blueprints.records.values()))
    row = replace(base, location_id=location)
    data = replace(inputs.blueprints, records={row.item_id: row})
    assert collect_universe_name_ids(data) == {98000001}


@pytest.mark.parametrize("location", [60000000, 63999999])
def test_station_candidate_boundaries(inputs: Inputs, location: int) -> None:
    """Station range boundaries remain candidates, subject to response validation."""
    base = next(iter(inputs.blueprints.records.values()))
    row = replace(base, location_id=location)
    assert collect_universe_name_ids(
        replace(inputs.blueprints, records={row.item_id: row})
    ) == {98000001, location}


def test_mismatched_static_key_is_explicit(inputs: Inputs) -> None:
    """Incorrect type keys cannot create a false comparison universe."""
    inputs.types[100] = msgspec.structs.replace(inputs.types[100], typeID=999)
    with pytest.raises(ValueError, match="key 100"):
        collect(inputs)
    inputs.names.assert_not_awaited()


def test_empty_inventory_has_full_missing_set(inputs: Inputs) -> None:
    """An empty snapshot never falls back to older inventory or loses missing types."""
    inputs.blueprints = replace(inputs.blueprints, records={})
    report = collect(inputs)
    assert report.inventory == report.owned_bpos == ()
    assert {row.type_id for row in report.missing_bpos} == {100, 101, 103}


def test_unset_publication_and_zero_base_price(inputs: Inputs) -> None:
    """Unspecified publication is not eligible; zero is a known base price."""
    inputs.types[101] = msgspec.structs.replace(
        inputs.types[101], published=msgspec.UNSET
    )
    inputs.types[103] = msgspec.structs.replace(inputs.types[103], basePrice=0)
    report = collect(inputs)
    assert report.inventory[2].published is False
    assert [(row.type_id, row.base_price) for row in report.missing_bpos] == [(103, 0)]


@pytest.mark.parametrize(
    "problem",
    [
        "quantity",
        "type",
        "group",
        "root",
        "corporation",
        "response",
        "record_key",
    ],
)
def test_invalid_source_fails_before_network(
    inputs: Inputs,
    problem: Literal[
        "quantity", "type", "group", "root", "corporation", "response", "record_key"
    ],
) -> None:
    """Static/source inconsistencies fail explicitly without requesting names."""
    row = next(iter(inputs.blueprints.records.values()))
    match problem:
        case "quantity":
            row = replace(row, quantity=0)
        case "type":
            row = replace(row, type_id=999)
        case "group":
            inputs.types[100] = msgspec.structs.replace(
                inputs.types[100], marketGroupID=999
            )
        case "root":
            inputs.groups.pop(2)
        case "corporation":
            row = replace(row, corporation_id=98000002)
        case "response":
            row = replace(row, response_metadata_id=99)
        case "record_key":
            inputs.blueprints = replace(inputs.blueprints, records={999: row})
    if problem != "record_key":
        inputs.blueprints = replace(inputs.blueprints, records={row.item_id: row})
    with pytest.raises(ValueError):
        collect(inputs)
    inputs.names.assert_not_awaited()


@pytest.mark.parametrize(
    "problem", ["batch", "empty", "missing_corp", "category", "malformed", "conflict"]
)
def test_lookup_failures(
    inputs: Inputs,
    problem: Literal[
        "batch", "empty", "missing_corp", "category", "malformed", "conflict"
    ],
) -> None:
    """Failed requests and invalid names are never disguised as UNKNOWN locations."""
    match problem:
        case "batch":
            failure = EsiResult(
                input_index=0,
                request={},
                result=EsiFailure(error=EsiError(code="http", message="HTTP 503")),
            )
            inputs.names.return_value.append(failure)
        case "empty":
            inputs.names.return_value = []
        case "missing_corp":
            inputs.names.return_value[0].result.data.pop(0)
        case "category":
            inputs.names.return_value[0].result.data[1]["category"] = "inventory_type"
        case "malformed":
            inputs.names.return_value[0].result.data = [{}]
        case "conflict":
            inputs.names.return_value[0].result.data.append(
                {"id": 98000001, "name": "Other Corp", "category": "corporation"}
            )
    with pytest.raises((ValueError, RuntimeError)):
        collect(inputs)


def test_missing_station_name_is_unknown(inputs: Inputs) -> None:
    """An omitted location name retains its raw ID and diagnostic."""
    inputs.names.return_value[0].result.data.pop()
    report = collect(inputs)
    assert report.inventory[0].location_name == "UNKNOWN"
    assert any("60009454" in warning for warning in report.warnings)


def test_location_collision_with_corporation_stays_unknown(inputs: Inputs) -> None:
    """A nonstation location must not reuse a coincidentally resolved corporation name."""
    row = next(iter(inputs.blueprints.records.values()))
    row = replace(row, location_id=inputs.blueprints.corporation_id)
    inputs.blueprints = replace(inputs.blueprints, records={row.item_id: row})
    assert collect(inputs).inventory[0].location_name == "UNKNOWN"


def test_best_original_ties_are_deterministic(inputs: Inputs) -> None:
    """Raw quantity then smallest item ID breaks equal actual ME/TE pairs."""
    base = inputs.blueprints.records[1000000000001]
    rows = [
        replace(base, item_id=30, quantity=2),
        replace(base, item_id=10, quantity=2),
        replace(base, item_id=1, quantity=1),
    ]
    inputs.blueprints = replace(
        inputs.blueprints, records={row.item_id: row for row in rows}
    )
    summary = collect(inputs).owned_bpos[0]
    assert summary.selected_item_id == 10
    assert summary.quantity == 5


@pytest.mark.parametrize(
    "expires,argus,expected",
    [
        (None, None, None),
        ("2026-10-19T00:00:00Z", None, False),
        ("2026-10-18T00:00:00Z", None, True),
        ("2026-10-17T00:00:00Z", "2026-10-19T00:00:00Z", False),
    ],
)
def test_freshness(
    inputs: Inputs, expires: str | None, argus: str | None, expected: bool | None
) -> None:
    """Argus expiry takes precedence and exact expiry is stale."""
    inputs.blueprints = replace(
        inputs.blueprints, expires_at=expires, argus_expires_at=argus
    )
    report = collect(inputs)
    assert report.is_stale is expected
    markdown = render_corporation_blueprints_markdown(report)
    assert ("**STALE:**" in markdown) == (expected is True)
    if expected is None:
        assert "no source expiration" in markdown
    elif expected is False:
        assert "current at report generation" in markdown


def test_all_formats_are_consistent_and_markdown_tables_align(inputs: Inputs) -> None:
    """Four outputs retain counts, IDs, nulls and escaped names without diagnostics."""
    report = collect(inputs)
    before = asdict(report)
    parsed = json.loads(render_corporation_blueprints_json(report))
    owned = list(csv.DictReader(StringIO(render_owned_blueprints_csv(report))))
    missing = list(csv.DictReader(StringIO(render_missing_bpo_csv(report))))
    assert {int(row["item_id"]) for row in owned} == set(inputs.blueprints.records)
    assert {int(row["type_id"]) for row in missing} == {101, 103}
    assert owned[0]["type_name"] == "Blueprint | A\nname"
    assert owned[0]["market_path"] == "Blueprints/Components"
    assert owned[0]["received_at"] == report.received_at
    assert next(row for row in missing if row["type_id"] == "101")["base_price"] == ""
    assert parsed["missing_bpos"][0]["base_price"] is None
    assert parsed["inventory"][2]["runs"] == 7
    assert parsed["static_release_id"] == RELEASE
    assert all(row["static_release_id"] == RELEASE for row in owned + missing)
    markdown = render_corporation_blueprints_markdown(report)
    assert "Blueprint \\| A<br>name" in markdown
    assert "Station \\| A" in markdown
    assert report.received_at in markdown
    assert RELEASE in markdown
    assert "**STALE:**" in markdown
    assert all(warning not in markdown for warning in report.warnings)
    for heading in (
        "Owned Blueprint Originals",
        "Missing Blueprint Originals",
        "Originals and Stacks Inventory",
        "Blueprint Copies Inventory",
    ):
        assert f"## {heading}" in markdown
    tables = re.findall(r"(?:^\|.*\n)+", markdown, re.MULTILINE)
    assert tables
    for table in tables:
        counts = [len(re.findall(r"(?<!\\)\|", line)) for line in table.splitlines()]
        assert len(counts) >= 3
        assert len(set(counts)) == 1
    for row in report.inventory:
        assert str(row.item_id) in markdown
    assert asdict(report) == before
    inputs.names.assert_awaited_once()


def test_empty_output_headers_and_missing_inventory_messages(inputs: Inputs) -> None:
    """Empty CSVs retain fixed columns and Markdown shows explicit empty states."""
    inputs.blueprints = replace(inputs.blueprints, records={})
    report = collect(inputs)
    assert "item_id" in render_owned_blueprints_csv(report).splitlines()[0]
    assert list(csv.DictReader(StringIO(render_owned_blueprints_csv(report)))) == []
    assert "No originals or stacks" in render_corporation_blueprints_markdown(report)
    assert "No blueprint copies" in render_corporation_blueprints_markdown(report)


@pytest.mark.parametrize("empty", [False, True])
def test_root_cli_four_files_and_latest_snapshot(
    inputs: Inputs,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
    empty: bool,
) -> None:
    """Real readers/collector/renderers select the scoped latest snapshot and write four files."""
    from pfmsoft.eve_argus.cli import app
    from pfmsoft.eve_argus.cli.reports import corporation_blueprints as command
    from pfmsoft.eve_argus.dynamic import util, write
    from pfmsoft.eve_argus.esi.models import GetCorporationsCorporationIdBlueprints
    from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
    from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings

    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(util.load_table_definitions())
        source = GetCorporationsCorporationIdBlueprints.model_validate(
            {
                "corporation_id": inputs.blueprints.corporation_id,
                "received_at": "2026-10-16T00:00:00Z",
                "expires_at": None,
                "blueprints": [
                    asdict(row) for row in inputs.blueprints.records.values()
                ],
            }
        )
        write.corporation_blueprints(connection, source)
        write.corporation_blueprints(
            connection,
            source.model_copy(
                update={
                    "received_at": inputs.blueprints.received_at,
                    "blueprints": [] if empty else source.blueprints,
                }
            ),
        )
        write.corporation_blueprints(
            connection,
            source.model_copy(
                update={
                    "received_at": "2026-10-19T00:00:00Z",
                    "corporation_id": 98000002,
                }
            ),
        )
        static_path = make_report_sde(
            dynamic_path,
            {
                "marketGroups": (
                    "marketGroupID",
                    [
                        {
                            "marketGroupID": 2,
                            "name": {"en": "Blueprints"},
                            "hasTypes": False,
                        },
                        {
                            "marketGroupID": 20,
                            "name": {"en": "Components"},
                            "parentGroupID": 2,
                            "hasTypes": True,
                        },
                    ],
                ),
                "types": (
                    "typeID",
                    [msgspec.to_builtins(record) for record in inputs.types.values()],
                ),
            },
        )
        resources = Mock()
        manager = Mock()
        manager.__aenter__ = AsyncMock(return_value=resources)
        manager.__aexit__ = AsyncMock(return_value=False)
        monkeypatch.setattr(command, "EveArgusResources", Mock(return_value=manager))
        settings = Mock(spec=EveArgusSettings)
        settings.application_directory = tmp_path
        settings.argus_dynamic_database = dynamic_path
        settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
        settings.compatibility_date = None
        settings.corporation_id = None
        settings.character_id = None
        settings.credential_name = None
        name_responses = inputs.names.return_value

        async def lookup_without_static_lock(
            *_args: object, **_kwargs: object
        ) -> object:
            with closing(sqlite3.connect(dynamic_path, timeout=0)) as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.rollback()
            return name_responses

        inputs.names.side_effect = lookup_without_static_lock
        args = [
            "reports",
            "corporation-blueprints",
            "--legacy-static",
            "--corporation-id",
            "98000001",
            "--to",
            str(tmp_path / "reports"),
        ]
        result = CliRunner().invoke(app, args, obj={SETTINGS_KEY: settings})
        assert result.exit_code == 0, result.output
        stem = f"corporation-blueprints-98000001-{file_safe_string(inputs.blueprints.received_at)}"
        paths = {p.name: p for p in (tmp_path / "reports").iterdir()}
        assert set(paths) == {
            f"{stem}.json",
            f"{stem}.md",
            f"{stem}-owned.csv",
            f"{stem}-missing-bpo.csv",
        }
        parsed = json.loads(paths[f"{stem}.json"].read_text())
        assert parsed["response_metadata_id"] == 2
        assert parsed["static_release_id"] == RELEASE
        assert len(parsed["inventory"]) == (0 if empty else 4)
        assert len(parsed["missing_bpos"]) == (3 if empty else 2)
        assert "UNKNOWN; private" not in result.output
        inputs.names.assert_awaited_once()

        # Refuse all four existing output names before enrichment.
        denied = CliRunner().invoke(app, args, obj={SETTINGS_KEY: settings})
        assert denied.exit_code != 0
        assert "--overwrite" in denied.output
        inputs.names.assert_awaited_once()
        quiet = CliRunner().invoke(
            app, [*args, "--overwrite", "--quiet"], obj={SETTINGS_KEY: settings}
        )
        assert quiet.exit_code == 0, quiet.output
        assert "Wrote" not in quiet.output
        contents = {path: path.read_text() for path in paths.values()}
        with connection:
            connection.execute(
                "UPDATE sde_market_groups_state SET release_id = 'stale'"
            )
        stale = CliRunner().invoke(
            app, [*args, "--overwrite", "--quiet"], obj={SETTINGS_KEY: settings}
        )
        assert stale.exit_code == 1
        assert "Derived market groups are for release stale" in stale.stderr
        assert inputs.names.await_count == 2
        assert {path: path.read_text() for path in paths.values()} == contents
        with connection:
            connection.execute(
                "UPDATE sde_market_groups_state SET release_id = ?", (RELEASE,)
            )
        incompatible = msgspec.to_builtins(inputs.types[100])
        incompatible["groupID"] = "incompatible"
        with (
            closing(sqlite3.connect(static_path)) as static,
            static,
        ):
            static.execute(
                """
                UPDATE records_int SET record_json = ?
                WHERE record_key = 100
                  AND content_id = (
                      SELECT content_id FROM release_datasets
                      WHERE release_id = ? AND dataset_name = 'types'
                  )
                """,
                (msgspec.json.encode(incompatible), RELEASE),
            )
        invalid = CliRunner().invoke(
            app, [*args, "--overwrite", "--quiet"], obj={SETTINGS_KEY: settings}
        )
        assert invalid.exit_code == 1
        assert f"Cannot validate types for release {RELEASE}" in invalid.stderr
        assert inputs.names.await_count == 2
        assert {path: path.read_text() for path in paths.values()} == contents


def test_blueprint_application_prepares_and_collects(
    inputs: Inputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prepare a pinned snapshot, then enrich it with a caller-owned link."""
    from pfmsoft.eve_argus.application import corporation_blueprints as operation
    from pfmsoft.eve_argus.dynamic.models import CorporationBlueprintsResponse
    from pfmsoft.eve_argus.settings import EveArgusSettings
    from pfmsoft.eve_argus.static import TypeRecord

    response = CorporationBlueprintsResponse(
        corporation_id=inputs.blueprints.corporation_id,
        response_metadata_id=inputs.blueprints.response_metadata_id,
        received_at=inputs.blueprints.received_at,
        expires_at=inputs.blueprints.expires_at,
        argus_expires_at=inputs.blueprints.argus_expires_at,
    )
    snapshot = Mock()
    snapshot.release_id = RELEASE
    snapshot.records.return_value = list(inputs.types.items())
    snapshot.market_groups.return_value = inputs.groups
    snapshot.market_group_paths.return_value = {
        group_id: (group.path_ids, group.path_names)
        for group_id, group in inputs.groups.items()
    }
    manager = Mock()
    manager.__enter__ = Mock(return_value=snapshot)
    manager.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot", Mock(return_value=manager)
    )
    monkeypatch.setattr(
        operation.dynamic_read,
        "corporation_blueprints_responses",
        Mock(return_value=[response]),
    )
    reader = Mock(return_value=inputs.blueprints)
    monkeypatch.setattr(operation.dynamic_read, "corporation_blueprints", reader)
    seen: list[CorporationBlueprintsResponse] = []
    prepared = operation.prepare_corporation_blueprints(
        Mock(spec=EveArgusSettings),
        corporation_id=response.corporation_id,
        on_selected=seen.append,
        argus_static=False,
    )
    assert prepared.market_groups == {
        group_id: (group.path_ids, group.path_names)
        for group_id, group in inputs.groups.items()
    }
    assert all(isinstance(record, TypeRecord) for record in prepared.types.values())
    assert prepared.types[100].base_price == 123.45
    assert seen == [response]
    assert (
        reader.call_args.kwargs["response_metadata_id"] == response.response_metadata_id
    )
    manager.__exit__.assert_called_once()
    report = asyncio.run(
        operation.collect_prepared_corporation_blueprints(
            prepared,
            esi_link=Mock(spec=EveLink),
            generated_at=Instant.parse_iso("2026-10-18T00:00:00Z"),
        )
    )
    assert report.static_release_id == RELEASE
    assert report.corporation_id == response.corporation_id


def test_argus_blueprints_match_legacy_and_keep_full_comparison_universe(
    inputs: Inputs,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Keep missing originals, base prices, and provenance without Eve-SD."""
    from pfmsoft.eve_argus.application import corporation_blueprints as operation
    from pfmsoft.eve_argus.cli import app
    from pfmsoft.eve_argus.cli.reports import corporation_blueprints as command
    from pfmsoft.eve_argus.dynamic import util, write
    from pfmsoft.eve_argus.esi.models import GetCorporationsCorporationIdBlueprints
    from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
    from pfmsoft.eve_argus.static import import_release
    from pfmsoft.eve_argus.static.metadata import supported_schemas
    from pfmsoft.eve_argus.static.source import SdeReleaseSource

    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(util.load_table_definitions())
        write.corporation_blueprints(
            connection,
            GetCorporationsCorporationIdBlueprints.model_validate(
                {
                    "corporation_id": inputs.blueprints.corporation_id,
                    "received_at": inputs.blueprints.received_at,
                    "expires_at": inputs.blueprints.expires_at,
                    "blueprints": [
                        asdict(row) for row in inputs.blueprints.records.values()
                    ],
                }
            ),
        )
    groups: list[dict[str, object]] = [
        {
            "marketGroupID": 2,
            "name": {"en": "Blueprints", "de": "DE Blueprints"},
            "hasTypes": False,
        },
        {
            "marketGroupID": 20,
            "name": {"en": "Components", "de": "DE Components"},
            "parentGroupID": 2,
            "hasTypes": True,
        },
    ]
    types = [msgspec.to_builtins(record) for record in inputs.types.values()]
    for row in types:
        row["name"]["de"] = f"DE {row['name']['en']}"
    make_report_sde(
        dynamic_path,
        {"marketGroups": ("marketGroupID", groups), "types": ("typeID", types)},
    )
    settings = Mock(spec=EveArgusSettings)
    settings.application_directory = tmp_path
    settings.argus_dynamic_database = dynamic_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.language = "en"
    settings.corporation_id = None
    prepared = operation.prepare_corporation_blueprints(
        settings, corporation_id=98000001, argus_static=False
    )
    clock = Instant.parse_iso("2026-10-18T00:00:00Z")
    legacy_report = asyncio.run(
        operation.collect_prepared_corporation_blueprints(
            prepared, esi_link=Mock(spec=EveLink), generated_at=clock
        )
    )
    source = Mock(spec=SdeReleaseSource)
    source.release_id = "argus-release"
    source.build_number = 1
    source.tenant = "tranquility"
    source.schema.side_effect = supported_schemas().__getitem__
    source.records.side_effect = {
        "categories": [
            {"categoryID": 1, "name": {"en": "Category"}, "published": True}
        ],
        "groups": [{"groupID": 1, "categoryID": 1, "name": {"en": "Group"}}],
        "metaGroups": [],
        "marketGroups": groups,
        "types": types,
        "mapRegions": [],
        "mapSolarSystems": [],
        "industryActivities": [],
        "typeMaterials": [],
        "blueprints": [],
    }.__getitem__
    import_release(settings, source=source)
    run_without_legacy_static(
        """
from pathlib import Path
from typing import get_type_hints
from unittest.mock import Mock

from pfmsoft.eve_argus.application.corporation_blueprints import (
    PreparedCorporationBlueprints, prepare_corporation_blueprints
)
from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings

settings = Mock(spec=EveArgusSettings, language="en")
settings.application_directory = Path(sys.argv[1])
settings.argus_dynamic_database = Path(sys.argv[2])
settings.eve_link_settings = get_settings(settings.application_directory).eve_link_settings
get_type_hints(PreparedCorporationBlueprints)
prepared = prepare_corporation_blueprints(settings, corporation_id=98000001, argus_static=True)
assert prepared.static_release_id == "argus-release"
assert prepared.market_groups[20] == ((2, 20), ("Blueprints", "Components"))
""",
        str(tmp_path),
        str(dynamic_path),
    )
    legacy_open = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy_open)

    def preflight(_response: object) -> None:
        with closing(sqlite3.connect(dynamic_path, timeout=0)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.rollback()

    prepared = operation.prepare_corporation_blueprints(
        settings, corporation_id=98000001, on_selected=preflight
    )
    assert prepared.market_groups[2] == ((2,), ("Blueprints",))
    assert prepared.market_groups[20] == ((2, 20), ("Blueprints", "Components"))
    report = asyncio.run(
        operation.collect_prepared_corporation_blueprints(
            prepared, esi_link=Mock(spec=EveLink), generated_at=clock
        )
    )
    assert report == replace(legacy_report, static_release_id="argus-release")
    assert {row.type_id for row in report.missing_bpos} == {101, 103}
    settings.language = "de"
    manager = Mock()
    manager.__aenter__ = AsyncMock(return_value=Mock())
    manager.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(command, "EveArgusResources", Mock(return_value=manager))
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "corporation-blueprints",
            "--corporation-id",
            "98000001",
            "--to",
            str(tmp_path / "argus-blueprints"),
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, (result.output, result.exception)
    report_file = next((tmp_path / "argus-blueprints").glob("*.json"))
    payload = json.loads(report_file.read_text())
    assert payload["static_release_id"] == "argus-release"
    assert all(row["type_name"].startswith("DE ") for row in payload["inventory"])
    assert all(row["name"].startswith("DE ") for row in payload["missing_bpos"])
    assert payload["missing_bpos"][0]["market_path"] == [
        "DE Blueprints",
        "DE Components",
    ]
    assert inputs.names.await_args is not None
    assert inputs.names.await_args.kwargs["language"] == "de"
    legacy_open.assert_not_called()


def test_missing_argus_blueprints_fails_before_network(
    inputs: Inputs, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A missing Argus catalog must not open the legacy snapshot or ESI."""
    from pfmsoft.eve_argus.cli import app
    from pfmsoft.eve_argus.cli.reports import corporation_blueprints as command
    from pfmsoft.eve_argus.dynamic import util
    from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings

    settings = get_settings(tmp_path)
    with closing(sqlite3.connect(settings.argus_dynamic_database)) as connection:
        connection.executescript(util.load_table_definitions())
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    resources = Mock()
    monkeypatch.setattr(command, "EveArgusResources", resources)
    output = tmp_path / "missing-blueprints"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "corporation-blueprints",
            "--corporation-id",
            "98000001",
            "--to",
            str(output),
            "--argus-static",
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Static catalog" in result.output
    assert not output.exists()
    resources.assert_not_called()
    legacy.assert_not_called()
    inputs.names.assert_not_awaited()


def test_blueprint_application_preflight_precedes_read(
    inputs: Inputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rejected destination avoids reading the stored inventory."""
    from pfmsoft.eve_argus.application import corporation_blueprints as operation
    from pfmsoft.eve_argus.dynamic.models import CorporationBlueprintsResponse
    from pfmsoft.eve_argus.settings import EveArgusSettings

    response = CorporationBlueprintsResponse(
        corporation_id=inputs.blueprints.corporation_id,
        response_metadata_id=inputs.blueprints.response_metadata_id,
        received_at=inputs.blueprints.received_at,
        expires_at=inputs.blueprints.expires_at,
        argus_expires_at=inputs.blueprints.argus_expires_at,
    )
    snapshot = Mock()
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot",
        Mock(return_value=nullcontext(snapshot)),
    )
    monkeypatch.setattr(
        operation.dynamic_read,
        "corporation_blueprints_responses",
        Mock(return_value=[response]),
    )
    reader = Mock()
    monkeypatch.setattr(operation.dynamic_read, "corporation_blueprints", reader)

    def reject(_response: CorporationBlueprintsResponse) -> None:
        raise ValueError("preflight rejected")

    with pytest.raises(ValueError, match="preflight rejected"):
        operation.prepare_corporation_blueprints(
            Mock(spec=EveArgusSettings),
            corporation_id=response.corporation_id,
            on_selected=reject,
            argus_static=False,
        )
    reader.assert_not_called()
    inputs.names.assert_not_awaited()


def test_shared_markdown_escaping() -> None:
    """The shared helper preserves jobs behavior and escapes blueprint names safely."""
    from pfmsoft.eve_argus.helpers.markdown import markdown_cell

    assert markdown_cell("<a> | [x]*_\r\nnext") == "&lt;a&gt; \\| \\[x\\]\\*\\_<br>next"


@pytest.mark.parametrize(
    "failure",
    [
        "missing_corporation",
        "no_snapshot",
        "destination_file",
        "collect",
        "render",
        "write",
        "existing_missing_csv",
    ],
)
def test_cli_errors_are_visible_without_partial_success(
    inputs: Inputs,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failure: Literal[
        "missing_corporation",
        "no_snapshot",
        "destination_file",
        "collect",
        "render",
        "write",
        "existing_missing_csv",
    ],
) -> None:
    """Quiet never hides errors and preflight considers every one of the four files."""
    from jinja2 import UndefinedError

    from pfmsoft.eve_argus.application import corporation_blueprints as operation
    from pfmsoft.eve_argus.cli import app
    from pfmsoft.eve_argus.cli.reports import corporation_blueprints as command
    from pfmsoft.eve_argus.dynamic.models import CorporationBlueprintsResponse
    from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
    from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings

    report = collect(inputs)
    inputs.names.reset_mock()
    settings = Mock(spec=EveArgusSettings)
    settings.corporation_id = 98000001
    resources = Mock()
    manager = Mock()
    manager.__aenter__ = AsyncMock(return_value=resources)
    manager.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(command, "EveArgusResources", Mock(return_value=manager))
    response = CorporationBlueprintsResponse(
        corporation_id=report.corporation_id,
        response_metadata_id=report.response_metadata_id,
        received_at=report.received_at,
        expires_at=report.expires_at,
        argus_expires_at=report.argus_expires_at,
    )
    reader = Mock(return_value=[response])
    monkeypatch.setattr(
        operation.dynamic_read, "corporation_blueprints_responses", reader
    )
    monkeypatch.setattr(
        operation.dynamic_read,
        "corporation_blueprints",
        Mock(return_value=inputs.blueprints),
    )
    snapshot = Mock()
    snapshot.release_id = RELEASE
    snapshot.records.return_value = list(inputs.types.items())
    snapshot.market_groups.return_value = inputs.groups
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot",
        Mock(return_value=nullcontext(snapshot)),
    )
    collector = AsyncMock(return_value=report)
    monkeypatch.setattr(command, "collect_prepared_corporation_blueprints", collector)
    destination = tmp_path / "reports"
    match failure:
        case "missing_corporation":
            settings.corporation_id = None
            expected = "--corporation-id"
        case "no_snapshot":
            reader.return_value = []
            expected = "fetch corporation-blueprints"
        case "destination_file":
            destination.write_text("file")
            expected = "not a directory"
        case "collect":
            collector.side_effect = RuntimeError("Network failed")
            expected = "Network failed"
        case "render":
            monkeypatch.setattr(
                command,
                "render_corporation_blueprints_markdown",
                Mock(side_effect=UndefinedError("Bad template")),
            )
            expected = "Bad template"
        case "write":
            monkeypatch.setattr(
                Path, "open", Mock(side_effect=PermissionError("Denied"))
            )
            expected = "Denied"
        case "existing_missing_csv":
            destination.mkdir()
            stem = f"corporation-blueprints-98000001-{file_safe_string(report.received_at)}"
            (destination / f"{stem}-missing-bpo.csv").write_text("preserve me")
            expected = "--overwrite"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "corporation-blueprints",
            "--legacy-static",
            "--to",
            str(destination),
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code != 0
    assert expected in " ".join(result.output.split())
    assert "Wrote" not in result.output
    if failure in (
        "missing_corporation",
        "no_snapshot",
        "destination_file",
        "existing_missing_csv",
    ):
        collector.assert_not_awaited()
    if failure == "existing_missing_csv":
        assert len(list(destination.iterdir())) == 1
        assert next(destination.iterdir()).read_text() == "preserve me"


def test_nonmarket_published_originals_remain_visible(inputs: Inputs) -> None:
    """Nonmarket published originals remain visible without expanding comparison."""
    inputs.types[102] = msgspec.structs.replace(inputs.types[102], published=True)
    report = collect(inputs)
    summary = next(row for row in report.owned_bpos if row.type_id == 102)
    assert summary.in_comparison_universe is False
    assert summary.market_path is None
    assert "Not in market" in render_corporation_blueprints_markdown(report)


def test_no_missing_rows_retains_csv_headers(inputs: Inputs) -> None:
    """A fully owned catalogue has a header-only missing CSV and Markdown message."""
    inputs.types = {100: inputs.types[100], 102: inputs.types[102]}
    records = {
        key: row for key, row in inputs.blueprints.records.items() if row.type_id != 101
    }
    inputs.blueprints = replace(inputs.blueprints, records=records)
    report = collect(inputs)
    assert report.missing_bpos == ()
    assert "type_id" in render_missing_bpo_csv(report).splitlines()[0]
    assert list(csv.DictReader(StringIO(render_missing_bpo_csv(report)))) == []
    assert "No missing blueprint originals" in render_corporation_blueprints_markdown(
        report
    )
