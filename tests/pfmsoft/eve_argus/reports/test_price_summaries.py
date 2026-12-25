"""Contracts for generalized region and system price-summary exports."""

import csv
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner, Result
from whenever import Instant

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.dynamic import read, util
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS, MarketHub
from pfmsoft.eve_argus.pi.catalog import load_catalog
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings

RECEIVED = "2026-10-17T22:07:37.553890662Z"
NAME = 'Mineral, "special"\nvariant'


@dataclass(slots=True, kw_only=True)
class Environment:
    """On-disk local inputs exercised through the registered root CLI."""

    settings: EveArgusSettings
    dynamic_path: Path
    static_path: Path


@pytest.fixture
def environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
) -> Environment:
    """Set up real databases and forbid network resource initialization."""
    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(util.load_table_definitions())
    regions = {hub.region_id: hub.region_name for hub in MARKET_HUBS}
    static_path = make_report_sde(
        dynamic_path,
        {
            "marketGroups": (
                "marketGroupID",
                [{"marketGroupID": 10, "name": {"en": "Minerals"}, "hasTypes": True}],
            ),
            "types": (
                "typeID",
                [
                    {
                        "typeID": 34,
                        "groupID": 1,
                        "marketGroupID": 10,
                        "name": {"en": NAME},
                        "published": True,
                    },
                    {
                        "typeID": 35,
                        "groupID": 1,
                        "marketGroupID": 10,
                        "name": {"en": "Unpublished"},
                        "published": False,
                    },
                    {
                        "typeID": 36,
                        "groupID": 1,
                        "name": {"en": "No group"},
                        "published": True,
                    },
                    {
                        "typeID": 999,
                        "groupID": 1,
                        "name": {"en": "Other system item"},
                        "published": True,
                    },
                ],
            ),
            "mapRegions": (
                "regionID",
                [
                    {
                        "regionID": region_id,
                        "name": {"en": name},
                        "constellationIDs": [],
                        "nebulaID": 1,
                        "position": {"x": 0, "y": 0, "z": 0},
                    }
                    for region_id, name in regions.items()
                ],
            ),
            "mapSolarSystems": (
                "solarSystemID",
                [
                    {
                        "solarSystemID": hub.system_id,
                        "constellationID": 200000 + index,
                        "regionID": hub.region_id,
                        "name": {"en": hub.system_name},
                        "planetIDs": [],
                        "stargateIDs": [],
                        "position": {"x": 0, "y": 0, "z": 0},
                        "radius": 1,
                        "securityStatus": 0.9,
                    }
                    for index, hub in enumerate(MARKET_HUBS)
                ],
            ),
        },
    )
    settings = Mock(spec=EveArgusSettings)
    settings.application_directory = tmp_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.argus_dynamic_database = dynamic_path
    monkeypatch.setattr(
        "pfmsoft.eve_argus.eve_argus.EveArgusResources.__aenter__",
        Mock(side_effect=AssertionError("Export must not initialize ESI resources")),
    )
    return Environment(
        settings=cast(EveArgusSettings, settings),
        dynamic_path=dynamic_path,
        static_path=static_path,
    )


def test_legacy_solar_system_scopes_use_pinned_snapshot(
    environment: Environment,
) -> None:
    """Resolve each system's region and English name from the selected release."""
    from pfmsoft.eve_argus.application._legacy_regions import (
        legacy_solar_system_scopes,
    )
    from pfmsoft.eve_argus.static.snapshot import open_snapshot

    with open_snapshot(environment.settings) as snapshot:
        systems = legacy_solar_system_scopes(snapshot)
    assert systems == {
        hub.system_id: (hub.region_id, hub.system_name) for hub in MARKET_HUBS
    }


def save(
    env: Environment,
    *,
    hub: MarketHub = MARKET_HUBS[0],
    received_at: str = RECEIVED,
) -> int:
    """Save raw regional orders, including items in other systems."""
    with closing(sqlite3.connect(env.dynamic_path)) as connection:
        source_id = connection.execute(
            "SELECT id FROM response_metadata WHERE received_at = ?",
            (received_at,),
        ).fetchone()
        if source_id is None:
            source_id = (
                connection.execute(
                    "INSERT INTO response_metadata (received_at, expires_at) VALUES (?, ?)",
                    (received_at, "2026-10-18T00:00:00Z"),
                ).lastrowid,
            )
        metadata_id = source_id[0]
        assert isinstance(metadata_id, int)
        connection.execute(
            """INSERT OR IGNORE INTO get_markets_region_id_orders_response
            (response_metadata_id, region_id, received_at) VALUES (?, ?, ?)""",
            (metadata_id, hub.region_id, received_at),
        )
        rows = [
            (34, 1, 10000, 100, hub.system_id, hub.station_id),
            (34, 1, 9000, 20, hub.system_id, hub.station_id + 1),
            (34, 1, 1, 5, hub.system_id, hub.station_id),
            (34, 0, 11000, 100, hub.system_id, hub.station_id),
            (34, 0, 2000000, 5, hub.system_id, hub.station_id),
            (35, 1, 10000, 10, hub.system_id, hub.station_id),
            (36, 0, 11000, 10, hub.system_id, hub.station_id),
            (999, 1, 10000, 10, hub.system_id + 1, hub.station_id + 2),
        ]
        connection.executemany(
            """
            INSERT INTO market_orders (
                response_metadata_id, region_id, duration, is_buy_order,
                issued, location_id, min_volume, order_id, price, range_,
                system_id, type_id, volume_remain, volume_total
            ) VALUES (?, ?, 90, ?, ?, ?, 1, ?, ?, 'station', ?, ?, ?, ?)
            """,
            [
                (
                    metadata_id,
                    hub.region_id,
                    buy,
                    received_at,
                    station_id,
                    order_id,
                    cents,
                    system_id,
                    type_id,
                    items,
                    items,
                )
                for order_id, (
                    type_id,
                    buy,
                    cents,
                    items,
                    system_id,
                    station_id,
                ) in enumerate(rows, start=1)
            ],
        )
        connection.commit()
        return metadata_id


def invoke_price_summaries(env: Environment, destination: Path, *args: str) -> Result:
    """Run generalized price-summaries with real SQLite readers."""
    return CliRunner().invoke(
        app,
        [
            "reports",
            "price-summaries",
            *(
                []
                if "--argus-static" in args or "--legacy-static" in args
                else ["--legacy-static"]
            ),
            "--to",
            str(destination),
            *args,
        ],
        obj={SETTINGS_KEY: env.settings},
    )


def save_all(env: Environment) -> None:
    """Give each hub a distinct source timestamp."""
    for index, hub in enumerate(MARKET_HUBS):
        save(env, hub=hub, received_at=f"2026-10-17T22:07:3{index}.553890662Z")


def test_price_summaries_rejects_stale_derived_data(
    environment: Environment, tmp_path: Path
) -> None:
    """Do not generate prices with market paths from another release."""
    save(environment)
    with closing(sqlite3.connect(environment.dynamic_path)) as connection:
        with connection:
            connection.execute(
                "UPDATE sde_market_groups_state SET release_id = 'old-release'"
            )
    destination = tmp_path / "stale-cache"

    result = invoke_price_summaries(
        environment,
        destination,
        "--region-id",
        str(MARKET_HUBS[0].region_id),
        "--quiet",
    )

    assert result.exit_code == 1
    assert "old-release" in result.stderr
    assert "20260101T000000Z" in result.stderr
    assert "eve-argus static sync" in result.stderr
    assert not destination.exists()


@pytest.fixture
def argus_environment(environment: Environment) -> Environment:
    """Prepare an isolated Argus generation matching the legacy fixture."""
    from pfmsoft.eve_argus.static import import_release
    from pfmsoft.eve_argus.static.metadata import supported_schemas
    from pfmsoft.eve_argus.static.source import SdeReleaseSource

    hub = MARKET_HUBS[0]
    save(environment, hub=hub)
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
        "marketGroups": [
            {
                "marketGroupID": 10,
                "name": {"en": "Minerals", "de": "Mineralien"},
                "hasTypes": True,
            }
        ],
        "types": [
            {
                "typeID": 34,
                "groupID": 1,
                "marketGroupID": 10,
                "name": {"en": NAME, "de": "Mineral DE"},
                "published": True,
            },
            {
                "typeID": 35,
                "groupID": 1,
                "marketGroupID": 10,
                "name": {"en": "Unpublished"},
                "published": False,
            },
            {"typeID": 36, "groupID": 1, "name": {"en": "No group"}, "published": True},
            {
                "typeID": 999,
                "groupID": 1,
                "name": {"en": "Other system item"},
                "published": True,
            },
        ],
        "mapRegions": [
            {
                "regionID": hub.region_id,
                "name": {"en": hub.region_name, "de": "Region DE"},
                "constellationIDs": [200],
                "nebulaID": 1,
                "position": {"x": 0, "y": 0, "z": 0},
            }
        ],
        "mapSolarSystems": [
            {
                "solarSystemID": hub.system_id,
                "constellationID": 200,
                "regionID": hub.region_id,
                "name": {"en": hub.system_name, "de": "System DE"},
                "planetIDs": [],
                "stargateIDs": [],
                "position": {"x": 0, "y": 0, "z": 0},
                "radius": 1,
                "securityStatus": 0.9,
            }
        ],
        "industryActivities": [],
        "typeMaterials": [],
        "blueprints": [],
    }.__getitem__
    assert isinstance(environment.settings, Mock)
    environment.settings.configure_mock(language="de")
    import_release(environment.settings, source=source)
    return environment


def test_argus_price_application_without_legacy_imports(
    argus_environment: Environment,
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Collect a native price report without importing the legacy adapter."""
    script = """
from pathlib import Path
from unittest.mock import Mock

from pfmsoft.eve_argus.application.price_summaries import collect_regional_price_summaries
from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings

settings = Mock(spec=EveArgusSettings, language="de")
settings.application_directory = Path(sys.argv[1])
settings.argus_dynamic_database = Path(sys.argv[2])
settings.eve_link_settings = get_settings(settings.application_directory).eve_link_settings
reports = collect_regional_price_summaries(
    settings, region_ids=(int(sys.argv[3]),), argus_static=True
)
assert reports[0].region_name == "Region DE"
assert reports[0].static_release_id == "argus-release"
assert next(row for row in reports[0].records if row.type_id == 34).type_name == "Mineral DE"
"""
    run_without_legacy_static(
        script,
        str(argus_environment.settings.application_directory),
        str(argus_environment.dynamic_path),
        str(MARKET_HUBS[0].region_id),
    )


def test_price_summaries_argus_static_reads_localized_generation(
    argus_environment: Environment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Produce localized reports without the legacy snapshot or path adapter."""
    hub = MARKET_HUBS[0]
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    destination = tmp_path / "argus-price"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "price-summaries",
            "--to",
            str(destination),
            "--region-id",
            str(hub.region_id),
            "--system-id",
            str(hub.system_id),
            "--quiet",
        ],
        obj={SETTINGS_KEY: argus_environment.settings},
    )
    assert result.exit_code == 0, result.output
    reports = [json.loads(path.read_text()) for path in destination.glob("*.json")]
    assert len(reports) == 2
    assert {report["static_release_id"] for report in reports} == {"argus-release"}
    assert {report["region_name"] for report in reports} == {"Region DE"}
    assert {report["system_name"] for report in reports} == {None, "System DE"}
    for report in reports:
        mineral = next(row for row in report["records"] if row["type_id"] == 34)
        assert mineral["type_name"] == "Mineral DE"
        assert mineral["market_group_name"] == "Mineralien"
        assert mineral["market_path_names"] == ["Mineralien"]
    legacy.assert_not_called()


def test_argus_price_summaries_match_legacy_results(
    argus_environment: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preserve price calculations and scope behavior for equivalent inputs."""
    from dataclasses import replace

    from pfmsoft.eve_argus.application import price_summaries as operation
    from pfmsoft.eve_argus.static import TypeRecord

    hub = MARKET_HUBS[0]
    assert isinstance(argus_environment.settings, Mock)
    argus_environment.settings.configure_mock(language="en")
    generated_at = Instant.parse_iso("2026-10-19T00:00:00Z")
    collector = Mock(wraps=operation.collect_price_summaries)
    monkeypatch.setattr(operation, "collect_price_summaries", collector)
    legacy = operation.collect_regional_price_summaries(
        argus_environment.settings,
        region_ids=(hub.region_id,),
        system_ids=(hub.system_id,),
        generated_at=generated_at,
        argus_static=False,
    )
    assert collector.call_count
    assert all(
        isinstance(path, tuple)
        for call in collector.call_args_list
        for path in call.kwargs["market_groups"].values()
    )
    assert all(
        isinstance(record, TypeRecord)
        for call in collector.call_args_list
        for record in call.kwargs["types"].values()
    )
    argus = operation.collect_regional_price_summaries(
        argus_environment.settings,
        region_ids=(hub.region_id,),
        system_ids=(hub.system_id,),
        generated_at=generated_at,
    )
    assert (
        tuple(replace(report, static_release_id="argus-release") for report in legacy)
        == argus
    )


def test_argus_price_missing_catalog_never_falls_back(
    environment: Environment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report missing Argus data without opening Eve-SD or writing reports."""
    save(environment)
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    destination = tmp_path / "missing-argus"
    result = invoke_price_summaries(
        environment,
        destination,
        "--argus-static",
        "--region-id",
        str(MARKET_HUBS[0].region_id),
        "--quiet",
    )
    assert result.exit_code == 1
    assert "Static catalog" in result.output
    assert not destination.exists()
    legacy.assert_not_called()


def test_argus_price_preflight_precedes_type_and_order_reads(
    argus_environment: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the preflight callback before expensive reads in the new path."""
    from pfmsoft.eve_argus.application.price_summaries import (
        PriceSummariesPrepared,
        PriceSummaryEvent,
        collect_regional_price_summaries,
    )

    types = Mock(side_effect=AssertionError("Types must not be read"))
    orders = Mock(side_effect=AssertionError("Orders must not be read"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.ArgusSnapshot.types", types)
    monkeypatch.setattr(read, "market_orders", orders)

    def reject(event: PriceSummaryEvent) -> None:
        if isinstance(event, PriceSummariesPrepared):
            with closing(
                sqlite3.connect(argus_environment.dynamic_path, timeout=0)
            ) as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.rollback()
            raise ValueError("preflight rejected")

    with pytest.raises(ValueError, match="preflight rejected"):
        collect_regional_price_summaries(
            argus_environment.settings,
            region_ids=(MARKET_HUBS[0].region_id,),
            argus_static=True,
            on_event=reject,
        )
    types.assert_not_called()
    orders.assert_not_called()
    with closing(
        sqlite3.connect(argus_environment.dynamic_path, timeout=0)
    ) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.rollback()


def test_price_summary_api_selects_unique_scopes_and_reads_each_region_once(
    environment: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Direct callers receive region-grouped reports from one pinned release."""
    from decimal import Decimal

    from pfmsoft.eve_argus.application.price_summaries import (
        PriceSummariesPrepared,
        PriceSummaryEvent,
        PriceSummaryFinished,
        PriceSummaryStarted,
        collect_regional_price_summaries,
    )

    first, second = MARKET_HUBS[:2]
    save(environment, hub=first, received_at="2026-10-17T22:07:35Z")
    latest = save(environment, hub=first, received_at="2026-10-17T22:07:37Z")
    save(environment, hub=second, received_at="2026-10-17T22:07:38Z")
    read_orders = Mock(wraps=read.market_orders)
    monkeypatch.setattr(read, "market_orders", read_orders)
    events: list[PriceSummaryEvent] = []

    def report(event: PriceSummaryEvent) -> None:
        if isinstance(event, PriceSummariesPrepared):
            assert read_orders.call_count == 0
        events.append(event)

    reports = collect_regional_price_summaries(
        environment.settings,
        region_ids=(first.region_id, second.region_id, first.region_id),
        system_ids=(second.system_id, first.system_id, second.system_id),
        filter_factor=Decimal("10"),
        generated_at=Instant.parse_iso("2026-10-19T00:00:00Z"),
        on_event=report,
        argus_static=False,
    )

    assert [(item.region_id, item.system_id) for item in reports] == [
        (first.region_id, None),
        (first.region_id, first.system_id),
        (second.region_id, None),
        (second.region_id, second.system_id),
    ]
    assert read_orders.call_count == 2
    assert reports[0].response_metadata_id == reports[1].response_metadata_id == latest
    assert {item.static_release_id for item in reports} == {"20260101T000000Z"}
    assert all(
        item.is_stale and item.filter_factor == Decimal("10") for item in reports
    )
    assert 999 in {row.type_id for row in reports[0].records}
    assert 999 not in {row.type_id for row in reports[1].records}
    assert isinstance(events[0], PriceSummariesPrepared)
    assert len(events[0].sources) == 4
    assert [type(event) for event in events] == [
        PriceSummariesPrepared,
        *[
            item
            for _ in range(4)
            for item in (PriceSummaryStarted, PriceSummaryFinished)
        ],
    ]


@pytest.mark.parametrize(
    ("regions", "systems", "error"),
    [
        ((), (), "at least one"),
        ((999999999,), (), "region ID"),
        ((), (999999999,), "system ID"),
    ],
)
def test_price_summary_api_rejects_invalid_scope(
    environment: Environment,
    regions: tuple[int, ...],
    systems: tuple[int, ...],
    error: str,
) -> None:
    """Direct scope validation never depends on Typer exceptions."""
    from pfmsoft.eve_argus.application.price_summaries import (
        collect_regional_price_summaries,
    )

    with pytest.raises(ValueError, match=error):
        collect_regional_price_summaries(
            environment.settings,
            region_ids=regions,
            system_ids=systems,
            argus_static=False,
        )


def test_price_summary_api_requires_all_selected_regions(
    environment: Environment,
) -> None:
    """A missing source snapshot prevents partial collection."""
    from pfmsoft.eve_argus.application.price_summaries import (
        collect_regional_price_summaries,
    )

    first, second = MARKET_HUBS[:2]
    save(environment, hub=first)
    with pytest.raises(
        ValueError, match=f"fetch market-orders --region-id {second.region_id}"
    ):
        collect_regional_price_summaries(
            environment.settings,
            region_ids=(first.region_id, second.region_id),
            argus_static=False,
        )


def test_price_summary_api_hubs_are_deduplicated_and_factor_is_validated(
    environment: Environment,
) -> None:
    """Direct hub selection and filter validation do not require CLI options."""
    from decimal import Decimal

    from pfmsoft.eve_argus.application.price_summaries import (
        collect_regional_price_summaries,
    )

    with pytest.raises(ValueError, match="filter_factor"):
        collect_regional_price_summaries(
            environment.settings,
            hubs=True,
            filter_factor=Decimal("1"),
            argus_static=False,
        )
    save_all(environment)
    reports = collect_regional_price_summaries(
        environment.settings,
        system_ids=(MARKET_HUBS[0].system_id,),
        hubs=True,
        argus_static=False,
    )
    assert [report.system_id for report in reports] == [
        hub.system_id for hub in MARKET_HUBS
    ]


def test_price_summary_preflight_callback_failure_releases_static_lock(
    environment: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller can reject prepared inputs before reading or calculating orders."""
    from pfmsoft.eve_argus.application.price_summaries import (
        PriceSummariesPrepared,
        PriceSummaryEvent,
        collect_regional_price_summaries,
    )

    save(environment)
    read_orders = Mock(wraps=read.market_orders)
    monkeypatch.setattr(read, "market_orders", read_orders)

    def preflight(event: PriceSummaryEvent) -> None:
        if isinstance(event, PriceSummariesPrepared):
            raise ValueError("preflight rejected")

    with pytest.raises(ValueError, match="preflight rejected"):
        collect_regional_price_summaries(
            environment.settings,
            region_ids=(MARKET_HUBS[0].region_id,),
            on_event=preflight,
            argus_static=False,
        )
    read_orders.assert_not_called()
    with closing(sqlite3.connect(environment.dynamic_path, timeout=0)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.rollback()


def test_planetary_operations_uses_real_release_snapshot(
    tmp_path: Path,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
) -> None:
    """Keep embedded PI reports tied to the same actual SDE release."""
    from pfmsoft.eve_argus.application.planetary_operations import (
        collect_planetary_operations,
    )

    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(util.load_table_definitions())
    catalog = load_catalog()
    static_path = make_report_sde(
        dynamic_path,
        {
            "marketGroups": ("marketGroupID", []),
            "types": (
                "typeID",
                [
                    {
                        "typeID": type_id,
                        "groupID": 1,
                        "name": {"en": material.name},
                        "published": True,
                    }
                    for type_id, material in catalog.items()
                ],
            ),
        },
    )
    settings = Mock(spec=EveArgusSettings)
    settings.application_directory = tmp_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.argus_dynamic_database = dynamic_path
    settings.market_history_database = tmp_path / "missing-history.sqlite"
    environment = Environment(
        settings=cast(EveArgusSettings, settings),
        dynamic_path=dynamic_path,
        static_path=static_path,
    )
    save(environment)
    with closing(sqlite3.connect(dynamic_path)) as connection:
        with connection:
            connection.execute(
                "UPDATE market_orders SET type_id = 2393 WHERE type_id = 34"
            )
    report = collect_planetary_operations(settings, argus_static=False)
    assert all(row.average_price is None for row in report.history.records)
    assert not settings.market_history_database.exists()
    output = tmp_path / "operations.html"

    result = CliRunner().invoke(
        app,
        [
            "reports",
            "planetary-operations",
            "--legacy-static",
            "--to",
            str(output),
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )

    assert result.exit_code == 0, (result.output, result.exception)
    html = output.read_text(encoding="utf-8")
    reports = json.loads(html.split("const marketReports = ", 1)[1].split(";\n", 1)[0])
    assert {
        reports[key]["static_release_id"]
        for key in ("jita", "forge-prices", "forge-history")
    } == {"20260101T000000Z"}
    assert any(row["type_id"] == 2393 for row in reports["jita"]["records"])


@pytest.mark.parametrize("grouped", [True, False])
def test_planetary_operations_argus_static_uses_one_generation(
    environment: Environment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    grouped: bool,
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Use native localized paths in all PI reports without the legacy adapter."""
    from pfmsoft.eve_argus.static import import_release
    from pfmsoft.eve_argus.static.metadata import supported_schemas
    from pfmsoft.eve_argus.static.source import SdeReleaseSource

    save(environment)
    with closing(sqlite3.connect(environment.dynamic_path)) as connection, connection:
        connection.execute("UPDATE market_orders SET type_id = 2393 WHERE type_id = 34")
    assert isinstance(environment.settings, Mock)
    environment.settings.configure_mock(
        language="de", market_history_database=tmp_path / "missing-history.sqlite"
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
        "marketGroups": (
            [
                {
                    "marketGroupID": 10,
                    "name": {"en": "Materials", "de": "Materialien"},
                    "hasTypes": True,
                }
            ]
            if grouped
            else []
        ),
        "types": [
            {
                "typeID": type_id,
                "groupID": 1,
                "name": {"en": material.name, "de": f"DE {material.name}"},
                "published": True,
                **({"marketGroupID": 10} if grouped and type_id == 2393 else {}),
            }
            for type_id, material in load_catalog().items()
        ],
        "mapRegions": [],
        "mapSolarSystems": [],
        "industryActivities": [],
        "typeMaterials": [],
        "blueprints": [],
    }.__getitem__
    import_release(environment.settings, source=source)
    run_without_legacy_static(
        """
from pathlib import Path
from unittest.mock import Mock

from pfmsoft.eve_argus.application.planetary_operations import collect_planetary_operations
from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings

settings = Mock(spec=EveArgusSettings, language="de")
settings.application_directory = Path(sys.argv[1])
settings.argus_dynamic_database = Path(sys.argv[2])
settings.market_history_database = Path(sys.argv[3])
settings.eve_link_settings = get_settings(settings.application_directory).eve_link_settings
report = collect_planetary_operations(settings, argus_static=True)
assert report.jita.static_release_id == "argus-release"
assert next(row for row in report.jita.records if row.type_id == 2393).type_name.startswith("DE ")
""",
        str(environment.settings.application_directory),
        str(environment.dynamic_path),
        str(tmp_path / "missing-history.sqlite"),
    )
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    output = tmp_path / "argus-pi.html"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "planetary-operations",
            "--to",
            str(output),
            "--quiet",
        ],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert result.exit_code == 0, (result.output, result.exception)
    html = output.read_text(encoding="utf-8")
    reports = json.loads(html.split("const marketReports = ", 1)[1].split(";\n", 1)[0])
    assert {
        reports[key]["static_release_id"]
        for key in ("jita", "forge-prices", "forge-history")
    } == {"argus-release"}
    mineral = next(row for row in reports["jita"]["records"] if row["type_id"] == 2393)
    assert mineral["type_name"].startswith("DE ")
    for key in ("jita", "forge-prices", "forge-history"):
        row = next(row for row in reports[key]["records"] if row["type_id"] == 2393)
        assert row["market_path_names"] == (["Materialien"] if grouped else None)
    assert all(
        row["average_price"] is None for row in reports["forge-history"]["records"]
    )
    assert not environment.settings.market_history_database.exists()
    legacy.assert_not_called()


def test_planetary_operations_missing_argus_never_falls_back(
    environment: Environment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep missing Argus data explicit and leave output untouched."""
    save(environment)
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    output = tmp_path / "missing-argus.html"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "planetary-operations",
            "--argus-static",
            "--to",
            str(output),
            "--quiet",
        ],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert result.exit_code == 1
    assert "Static catalog" in result.output
    assert not output.exists()
    legacy.assert_not_called()


def test_planetary_operations_api_collects_history_and_price_scopes(
    tmp_path: Path,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
) -> None:
    """Applications receive a consistent report without writing or fetching."""
    from decimal import Decimal

    from pfmsoft.eve_argus.application.planetary_operations import (
        collect_planetary_operations,
    )
    from pfmsoft.eve_argus.market_history import util as history_util

    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(util.load_table_definitions())
    catalog = load_catalog()
    static_path = make_report_sde(
        dynamic_path,
        {
            "marketGroups": ("marketGroupID", []),
            "types": (
                "typeID",
                [
                    {
                        "typeID": type_id,
                        "groupID": 1,
                        "name": {"en": material.name},
                        "published": True,
                    }
                    for type_id, material in catalog.items()
                ],
            ),
        },
    )
    settings = Mock(spec=EveArgusSettings)
    settings.application_directory = tmp_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.argus_dynamic_database = dynamic_path
    settings.market_history_database = tmp_path / "history.sqlite"
    environment = Environment(
        settings=cast(EveArgusSettings, settings),
        dynamic_path=dynamic_path,
        static_path=static_path,
    )
    save(environment)
    with closing(sqlite3.connect(dynamic_path)) as connection, connection:
        connection.execute("UPDATE market_orders SET type_id = 2393 WHERE type_id = 34")
    with closing(sqlite3.connect(settings.market_history_database)) as history:
        history.executescript(history_util.load_table_definitions())
        history.execute(
            """INSERT INTO market_history (
                received_at, expires_at, region_id, type_id, average, date_,
                highest, lowest, order_count, volume
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                RECEIVED,
                "2026-11-18T00:00:00Z",
                MARKET_HUBS[0].region_id,
                2393,
                12345,
                "2026-10-17",
                15000,
                10000,
                5,
                10,
            ),
        )
        history.commit()
    timestamp = Instant.parse_iso("2026-10-18T00:00:00Z")

    report = collect_planetary_operations(
        settings, generated_at=timestamp, argus_static=False
    )

    assert len(report.materials) == len(catalog)
    assert {
        report.jita.static_release_id,
        report.forge.static_release_id,
        report.history.static_release_id,
    } == {"20260101T000000Z"}
    assert {
        report.jita.generated_at,
        report.forge.generated_at,
        report.history.generated_at,
    } == {timestamp.format_iso()}
    assert next(
        row for row in report.history.records if row.type_id == 2393
    ).average_price == Decimal("123.45")
    assert any(row.type_id == 2393 for row in report.jita.records)
    assert not list(tmp_path.glob("*.html"))


@pytest.mark.parametrize("create_database", [False, True])
def test_planetary_operations_api_requires_stored_orders(
    tmp_path: Path, create_database: bool
) -> None:
    """Missing order inputs fail explicitly rather than generating an empty report."""
    from pfmsoft.eve_argus.application.planetary_operations import (
        collect_planetary_operations,
    )

    settings = Mock(spec=EveArgusSettings)
    settings.argus_dynamic_database = tmp_path / "dynamic.sqlite"
    if create_database:
        with closing(sqlite3.connect(settings.argus_dynamic_database)) as connection:
            connection.executescript(util.load_table_definitions())
    with pytest.raises(ValueError, match="fetch market-orders --region-id 10000002"):
        collect_planetary_operations(settings, argus_static=False)


def test_price_summaries_region_and_system_are_distinct_scopes(
    environment: Environment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deduplicate repeated IDs while exporting region and system scopes separately."""
    hub = MARKET_HUBS[0]
    save(environment, hub=hub)
    load_orders = Mock(wraps=read.market_orders)
    monkeypatch.setattr(read, "market_orders", load_orders)
    destination = tmp_path / "scopes"
    result = invoke_price_summaries(
        environment,
        destination,
        "--region-id",
        str(hub.region_id),
        "--region-id",
        str(hub.region_id),
        "--system-id",
        str(hub.system_id),
        "--system-id",
        str(hub.system_id),
        "--filter-factor",
        "10",
        "--quiet",
    )
    assert result.exit_code == 0, result.output
    timestamp = file_safe_string(RECEIVED)
    region_path = (
        destination
        / f"price-summary-{file_safe_string(hub.region_name)}-{timestamp}.json"
    )
    system_path = (
        destination
        / f"price-summary-{file_safe_string(hub.system_name)}-{timestamp}.json"
    )
    region_report = json.loads(region_path.read_text())
    system_report = json.loads(system_path.read_text())
    assert len(list(destination.iterdir())) == 4
    assert load_orders.call_count == 1
    assert region_report["schema_version"] == system_report["schema_version"] == 3
    assert (
        region_report["static_release_id"]
        == system_report["static_release_id"]
        == ("20260101T000000Z")
    )
    assert region_report["scope"] == "region"
    assert region_report["region_id"] == hub.region_id
    assert region_report["region_name"] == hub.region_name
    assert region_report["system_id"] is None
    assert region_report["system_name"] is None
    assert region_report["filter_factor"] == "10"
    assert 999 in {row["type_id"] for row in region_report["records"]}
    region_csv = list(
        csv.DictReader(StringIO(region_path.with_suffix(".csv").read_text()))
    )
    assert [int(row["type_id"]) for row in region_csv] == [
        row["type_id"] for row in region_report["records"]
    ]
    assert {row["filter_factor"] for row in region_csv} == {"10"}
    assert {row["static_release_id"] for row in region_csv} == {"20260101T000000Z"}
    assert system_report["scope"] == "system"
    assert system_report["system_id"] == hub.system_id
    assert system_report["system_name"] == hub.system_name
    assert 999 not in {row["type_id"] for row in system_report["records"]}


def test_price_summaries_system_only_and_hubs_are_deduplicated(
    environment: Environment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resolve system-only regions and deduplicate explicit scopes against --hubs."""
    save_all(environment)
    destination = tmp_path / "system-only"
    result = invoke_price_summaries(
        environment, destination, "--system-id", str(MARKET_HUBS[0].system_id)
    )
    assert result.exit_code == 0, result.output
    system_json = next(destination.glob("*.json"))
    system_report = json.loads(system_json.read_text())
    assert system_report["region_id"] == MARKET_HUBS[0].region_id
    assert system_report["system_id"] == MARKET_HUBS[0].system_id
    assert system_json.name.startswith("price-summary-Jita-")

    original_json = system_json.read_bytes()
    read_orders = Mock(wraps=read.market_orders)
    monkeypatch.setattr(read, "market_orders", read_orders)
    collision = invoke_price_summaries(
        environment, destination, "--system-id", str(MARKET_HUBS[0].system_id)
    )
    assert collision.exit_code == 1
    assert "--overwrite" in collision.output
    assert system_json.read_bytes() == original_json
    read_orders.assert_not_called()
    overwritten = invoke_price_summaries(
        environment,
        destination,
        "--system-id",
        str(MARKET_HUBS[0].system_id),
        "--overwrite",
        "--quiet",
    )
    assert overwritten.exit_code == 0, overwritten.output

    hubs_destination = tmp_path / "with-hubs"
    result = invoke_price_summaries(
        environment,
        hubs_destination,
        "--system-id",
        str(MARKET_HUBS[0].system_id),
        "--region-id",
        str(MARKET_HUBS[0].region_id),
        "--hubs",
        "--quiet",
    )
    assert result.exit_code == 0, result.output
    assert len(list(hubs_destination.iterdir())) == 12
    assert len(list(hubs_destination.glob("price-summary-Jita-*.json"))) == 1
    assert len(list(hubs_destination.glob("price-summary-The_Forge-*.json"))) == 1


def test_price_summaries_validation_and_missing_snapshot(
    environment: Environment, tmp_path: Path
) -> None:
    """Reject missing/invalid selections and show actionable fetch guidance."""
    runner = CliRunner()
    no_selection = runner.invoke(
        app,
        [
            "reports",
            "price-summaries",
            "--legacy-static",
            "--to",
            str(tmp_path / "none"),
        ],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert no_selection.exit_code == 2
    assert "--region-id" in no_selection.output

    invalid_factor = invoke_price_summaries(
        environment,
        tmp_path / "invalid-factor",
        "--region-id",
        str(MARKET_HUBS[0].region_id),
        "--filter-factor",
        "1",
    )
    assert invalid_factor.exit_code == 2
    assert "--filter-factor" in invalid_factor.output

    unknown_system = invoke_price_summaries(
        environment,
        tmp_path / "unknown-system",
        "--system-id",
        "999999999",
    )
    assert unknown_system.exit_code == 2
    assert "Unknown or invalid system ID" in unknown_system.output

    missing_hub = MARKET_HUBS[1]
    save(environment, hub=MARKET_HUBS[0])
    missing = invoke_price_summaries(
        environment,
        tmp_path / "missing",
        "--system-id",
        str(missing_hub.system_id),
        "--quiet",
    )
    assert missing.exit_code == 1
    assert missing_hub.region_name in missing.output
    assert f"fetch market-orders --region-id {missing_hub.region_id}" in missing.output
    assert not (tmp_path / "missing").exists()
