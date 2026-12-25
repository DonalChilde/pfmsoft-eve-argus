"""Contracts for per-region stored market-history summary reports."""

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
from pfmsoft.eve_argus.cli.reports import history_summary as command
from pfmsoft.eve_argus.dynamic import util as dynamic_util
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.market_history import util as history_util
from pfmsoft.eve_argus.market_history.helpers import first_possible_date
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings

REGION_ID = MARKET_HUBS[0].region_id
REGION_NAME = MARKET_HUBS[0].region_name
RECEIVED_RECENT = "2026-10-21T12:00:00Z"
RECEIVED_OLD = "2026-10-02T12:00:00Z"


def test_collectors_do_not_import_legacy_static_models(
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Native report collectors load without the generated Eve-SD models."""
    script = """
import importlib
from typing import get_type_hints

history = importlib.import_module("pfmsoft.eve_argus.reports.history_summary")
prices = importlib.import_module("pfmsoft.eve_argus.reports.price_summaries")
station = importlib.import_module("pfmsoft.eve_argus.reports.station_trades")
hub = importlib.import_module("pfmsoft.eve_argus.reports.hub_trades")
blueprints = importlib.import_module("pfmsoft.eve_argus.reports.corp_blueprints")
jobs = importlib.import_module("pfmsoft.eve_argus.reports.corp_industry_jobs")
scrapmetal = importlib.import_module("pfmsoft.eve_argus.reports.scrapmetal")
get_type_hints(history.collect_history_summary_report)
get_type_hints(prices.collect_price_summaries)
get_type_hints(station.collect_station_trades)
get_type_hints(hub.collect_hub_trades)
get_type_hints(blueprints.collect_corporation_blueprints_report)
get_type_hints(jobs.collect_corporation_jobs_report)
get_type_hints(scrapmetal.collect_scrapmetal_deals)
scrapmetal.StaticType.__value__
scrapmetal.StaticMaterials.__value__
"""
    run_without_legacy_static(script)


@dataclass(slots=True, kw_only=True)
class ReportEnvironment:
    """Synthetic history and static databases for command integration tests."""

    settings: EveArgusSettings
    history_path: Path
    static_path: Path


def _insert_history(
    connection: sqlite3.Connection,
    *,
    type_id: int,
    day: str,
    received_at: str,
    average: int,
    highest: int,
    lowest: int,
    order_count: int,
    volume: int,
    argus_expires_at: str | None = None,
) -> None:
    """Insert a daily history record; prices are stored as cents."""
    connection.execute(
        """INSERT INTO market_history (
            received_at, expires_at, argus_expires_at, region_id, type_id,
            average, date_, highest, lowest, order_count, volume
        ) VALUES (?, '2099-01-01T00:00:00Z', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            received_at,
            argus_expires_at,
            REGION_ID,
            type_id,
            average,
            day,
            highest,
            lowest,
            order_count,
            volume,
        ),
    )


@pytest.fixture
def environment(
    tmp_path: Path,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
) -> ReportEnvironment:
    """Create databases with two types, one complete market path, and history rows."""
    history_path = tmp_path / "market-history.sqlite"
    with closing(sqlite3.connect(history_path)) as connection:
        connection.executescript(history_util.load_table_definitions())
        _insert_history(
            connection,
            type_id=34,
            day="2026-10-20",
            received_at=RECEIVED_RECENT,
            average=206,
            highest=300,
            lowest=100,
            order_count=4,
            volume=30,
            argus_expires_at="2026-10-20T00:00:00Z",
        )
        _insert_history(
            connection,
            type_id=34,
            day="2026-10-18",
            received_at=RECEIVED_RECENT,
            average=400,
            highest=500,
            lowest=300,
            order_count=7,
            volume=10,
            argus_expires_at="2026-10-20T00:00:00Z",
        )
        _insert_history(
            connection,
            type_id=35,
            day="2026-10-01",
            received_at=RECEIVED_OLD,
            average=100,
            highest=100,
            lowest=100,
            order_count=1,
            volume=2,
        )
        connection.commit()

    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(dynamic_util.load_table_definitions())
    region_names = {hub.region_id: hub.region_name for hub in MARKET_HUBS}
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
                        "name": {"en": "Tritanium"},
                        "marketGroupID": 10,
                        "published": True,
                    },
                    {
                        "typeID": 35,
                        "groupID": 1,
                        "name": {"en": "Pyerite"},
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
                    for region_id, name in region_names.items()
                ],
            ),
        },
    )

    settings = Mock(spec=EveArgusSettings)
    settings.market_history_database = history_path
    settings.application_directory = tmp_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.argus_dynamic_database = dynamic_path
    return ReportEnvironment(
        settings=cast(EveArgusSettings, settings),
        history_path=history_path,
        static_path=static_path,
    )


def invoke(environment: ReportEnvironment, destination: Path, *args: str) -> Result:
    """Run the registered report command with synthetic configured settings."""
    return CliRunner().invoke(
        app,
        [
            "reports",
            "history-summary",
            *(
                []
                if "--argus-static" in args or "--legacy-static" in args
                else ["--legacy-static"]
            ),
            "--to",
            str(destination),
            *args,
        ],
        obj={SETTINGS_KEY: environment.settings},
    )


@pytest.fixture
def argus_environment(environment: ReportEnvironment) -> ReportEnvironment:
    """Prepare an Argus generation equivalent to the legacy report fixture."""
    from pfmsoft.eve_argus.static import import_release
    from pfmsoft.eve_argus.static.metadata import supported_schemas
    from pfmsoft.eve_argus.static.source import SdeReleaseSource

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
                "name": {"en": "Tritanium", "de": "Tritanium DE"},
                "published": True,
            },
            {"typeID": 35, "groupID": 1, "name": {"en": "Pyerite"}, "published": True},
        ],
        "mapRegions": [
            {
                "regionID": REGION_ID,
                "name": {"en": REGION_NAME, "de": "Region DE"},
                "constellationIDs": [],
                "nebulaID": 1,
                "position": {"x": 0, "y": 0, "z": 0},
            }
        ],
        "mapSolarSystems": [],
        "industryActivities": [],
        "typeMaterials": [],
        "blueprints": [],
    }.__getitem__
    assert isinstance(environment.settings, Mock)
    environment.settings.configure_mock(language="de")
    import_release(environment.settings, source=source)
    return environment


def test_argus_history_application_without_legacy_imports(
    argus_environment: ReportEnvironment,
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Collect a native report without importing the legacy static adapter."""
    script = """
from pathlib import Path
from unittest.mock import Mock

from pfmsoft.eve_argus.application.history_summary import collect_history_summaries
from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings

settings = Mock(spec=EveArgusSettings, language="de")
settings.application_directory = Path(sys.argv[1])
settings.market_history_database = Path(sys.argv[2])
settings.eve_link_settings = get_settings(settings.application_directory).eve_link_settings
reports = collect_history_summaries(settings, region_ids=(int(sys.argv[3]),), argus_static=True)
assert reports[0].region_name == "Region DE"
assert reports[0].static_release_id == "argus-release"
assert next(row for row in reports[0].records if row.type_id == 34).type_name == "Tritanium DE"
"""
    run_without_legacy_static(
        script,
        str(argus_environment.settings.application_directory),
        str(argus_environment.history_path),
        str(REGION_ID),
    )


def test_argus_history_summary_localizes_without_legacy_snapshot(
    argus_environment: ReportEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep report fields and localized paths without falling back to Eve-SD."""
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    destination = tmp_path / "argus-history"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "history-summary",
            "--to",
            str(destination),
            "--region-id",
            str(REGION_ID),
            "--period",
            "3",
            "--start-date",
            "2026-10-20",
            "--quiet",
        ],
        obj={SETTINGS_KEY: argus_environment.settings},
    )
    assert result.exit_code == 0, result.output
    (path,) = destination.glob("*.json")
    report = json.loads(path.read_text())
    assert report["region_name"] == "Region DE"
    assert report["static_release_id"] == "argus-release"
    mineral = next(row for row in report["records"] if row["type_id"] == 34)
    assert mineral["type_name"] == "Tritanium DE"
    assert mineral["market_group_name"] == "Mineralien"
    assert mineral["market_path_names"] == ["Mineralien"]
    legacy.assert_not_called()


def test_argus_history_missing_catalog_never_falls_back(
    environment: ReportEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing Argus catalog cannot trigger a legacy read or output."""
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    destination = tmp_path / "missing-argus"
    result = invoke(
        environment,
        destination,
        "--argus-static",
        "--region-id",
        str(REGION_ID),
        "--quiet",
    )
    assert result.exit_code == 1
    assert "Static catalog" in result.output
    assert not destination.exists()
    legacy.assert_not_called()


def test_argus_history_matches_legacy_and_does_not_hold_dynamic_lock(
    argus_environment: ReportEnvironment,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep summary metrics without the legacy lock or derived-group adapter."""
    from dataclasses import replace

    from pfmsoft.eve_argus.application import history_summary as operation
    from pfmsoft.eve_argus.application.history_summary import HistorySummaryEvent
    from pfmsoft.eve_argus.static import TypeRecord

    assert isinstance(argus_environment.settings, Mock)
    argus_environment.settings.configure_mock(language="en")
    generated_at = Instant.parse_iso("2026-11-02T18:00:00Z")
    collector = Mock(wraps=operation.collect_history_summary_report)
    monkeypatch.setattr(operation, "collect_history_summary_report", collector)
    legacy = operation.collect_history_summaries(
        argus_environment.settings,
        region_ids=(REGION_ID,),
        period_days=3,
        start_date="2026-10-20",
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
    events: list[HistorySummaryEvent] = []

    def observe(event: HistorySummaryEvent) -> None:
        with closing(
            sqlite3.connect(
                argus_environment.settings.argus_dynamic_database, timeout=0
            )
        ) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.rollback()
        events.append(event)

    argus = operation.collect_history_summaries(
        argus_environment.settings,
        region_ids=(REGION_ID,),
        period_days=3,
        start_date="2026-10-20",
        generated_at=generated_at,
        on_event=observe,
    )
    assert (
        tuple(replace(report, static_release_id="argus-release") for report in legacy)
        == argus
    )
    assert [event.kind for event in events] == ["starting"]


def test_history_report_accepts_native_static_market_paths() -> None:
    """Native paths enrich grouped types and preserve ungrouped types."""
    from pfmsoft.eve_argus.reports.history_summary import (
        HistorySummaryInput,
        collect_history_summary_report,
    )
    from pfmsoft.eve_argus.static import TypeRecord

    report = collect_history_summary_report(
        region_id=REGION_ID,
        region_name=REGION_NAME,
        period_days=3,
        start_date=None,
        summaries=tuple(
            HistorySummaryInput(
                type_id=type_id, dates=(), records=(), latest_record=None
            )
            for type_id in (34, 35)
        ),
        types={
            34: TypeRecord(
                type_id=34, group_id=1, name="Tritanium", market_group_id=10
            ),
            35: TypeRecord(type_id=35, group_id=1, name="Pyerite"),
        },
        market_groups={10: ((1, 10), ("Root", "Minerals"))},
        static_release_id="source",
        generated_at=Instant.parse_iso("2026-11-02T18:00:00Z"),
    )
    assert (
        report.records[0].market_group_id,
        report.records[0].market_group_name,
        report.records[0].market_path_ids,
        report.records[0].market_path_names,
    ) == (10, "Minerals", (1, 10), ("Root", "Minerals"))
    assert report.records[1].market_path_ids is None


@pytest.mark.parametrize(
    "path",
    [((), ()), ((10,), ()), ((1,), ("Wrong",))],
)
def test_history_report_rejects_invalid_native_market_paths(
    path: tuple[tuple[int, ...], tuple[str, ...]],
) -> None:
    """Reject missing, incomplete, or mismatched native paths."""
    from pfmsoft.eve_argus.reports.history_summary import (
        HistorySummaryInput,
        collect_history_summary_report,
    )
    from pfmsoft.eve_argus.static import TypeRecord

    with pytest.raises(ValueError, match="Invalid static market path"):
        collect_history_summary_report(
            region_id=REGION_ID,
            region_name=REGION_NAME,
            period_days=3,
            start_date=None,
            summaries=(
                HistorySummaryInput(
                    type_id=34, dates=(), records=(), latest_record=None
                ),
            ),
            types={
                34: TypeRecord(
                    type_id=34, group_id=1, name="Tritanium", market_group_id=10
                )
            },
            market_groups={10: path},
            static_release_id="source",
            generated_at=Instant.parse_iso("2026-11-02T18:00:00Z"),
        )


def test_history_summary_api_returns_reports_without_writing_files(
    environment: ReportEnvironment, tmp_path: Path
) -> None:
    """Collect release-pinned results directly and report empty regions as events."""
    from pfmsoft.eve_argus.application.history_summary import (
        collect_history_summaries,
    )

    events = []
    generated_at = Instant.parse_iso("2026-11-02T18:00:00Z")
    reports = collect_history_summaries(
        environment.settings,
        region_ids=(REGION_ID, MARKET_HUBS[1].region_id, REGION_ID),
        period_days=3,
        start_date="2026-10-20",
        generated_at=generated_at,
        on_event=events.append,
        argus_static=False,
    )

    assert [report.region_id for report in reports] == [
        REGION_ID,
        MARKET_HUBS[1].region_id,
    ]
    assert reports[0].static_release_id == "20260101T000000Z"
    assert reports[0].generated_at == generated_at.format_iso()
    assert {row.type_id for row in reports[0].records} == {34, 35}
    assert reports[1].records == ()
    assert [(event.kind, event.region_id) for event in events] == [
        ("starting", REGION_ID),
        ("starting", MARKET_HUBS[1].region_id),
        ("empty", MARKET_HUBS[1].region_id),
    ]
    assert not list(tmp_path.glob("history-summary-*"))


def test_history_summary_api_rejects_unknown_region(
    environment: ReportEnvironment,
) -> None:
    """Reject invalid regions without depending on the CLI or writing files."""
    from pfmsoft.eve_argus.application.history_summary import (
        InvalidHistoryRegionError,
        collect_history_summaries,
    )

    events = []
    with pytest.raises(InvalidHistoryRegionError, match="999"):
        collect_history_summaries(
            environment.settings,
            region_ids=(REGION_ID, 999),
            on_event=events.append,
            argus_static=False,
        )
    assert events == []


@pytest.mark.parametrize(
    ("region_ids", "period_days", "start_date"),
    [
        ((), 10, None),
        ((REGION_ID,), 0, None),
        ((REGION_ID,), 10, "2026-2-01"),
        ((REGION_ID,), 10, "2026-11-03"),
    ],
)
def test_history_summary_api_rejects_invalid_options(
    environment: ReportEnvironment,
    region_ids: tuple[int, ...],
    period_days: int,
    start_date: str | None,
) -> None:
    """Validate direct API requests independently of Typer's option checks."""
    from pfmsoft.eve_argus.application.history_summary import (
        collect_history_summaries,
    )

    with pytest.raises(ValueError):
        collect_history_summaries(
            environment.settings,
            region_ids=region_ids,
            period_days=period_days,
            start_date=start_date,
            generated_at=Instant.parse_iso("2026-11-02T18:00:00Z"),
            argus_static=False,
        )


def test_history_summary_formats_keep_window_and_market_path(
    environment: ReportEnvironment, tmp_path: Path
) -> None:
    """Emit exact per-type metrics and retain metadata for an empty window."""
    destination = tmp_path / "reports"
    result = invoke(
        environment,
        destination,
        "--region-id",
        str(REGION_ID),
        "--period",
        "3",
        "--start-date",
        "2026-10-20",
        "--quiet",
    )
    assert result.exit_code == 0, result.output
    assert "Warning" in result.output
    assert "Tritanium (34)" in result.output
    json_path = next(destination.glob("history-summary-The_Forge-3d-2026-10-20-*.json"))
    csv_path = json_path.with_suffix(".csv")
    report = json.loads(json_path.read_text())
    assert report["schema_version"] == 2
    assert report["static_release_id"] == "20260101T000000Z"
    assert report["report"] == "history-summary"
    assert report["region_id"] == REGION_ID
    assert report["region_name"] == REGION_NAME
    assert report["period_days"] == 3
    assert report["start_date"] == "2026-10-20"
    assert [row["type_id"] for row in report["records"]] == [34, 35]

    tritanium, pyerite = report["records"]
    assert tritanium["newest_date"] == "2026-10-20"
    assert tritanium["oldest_date"] == "2026-10-18"
    assert tritanium["missing_days"] == 1
    assert tritanium["highest_price"] == "3.50"
    assert tritanium["average_price"] == "2.55"
    assert tritanium["lowest_price"] == "1.50"
    assert tritanium["average_daily_order_count"] == 3
    assert tritanium["average_daily_volume"] == "13.33333333333333333333333333"
    assert tritanium["argus_expires_at"] == "2026-10-20T00:00:00Z"
    assert tritanium["is_stale"] is True
    assert tritanium["market_group_id"] == 10
    assert tritanium["market_group_name"] == "Minerals"
    assert tritanium["market_path_ids"] == [10]
    assert tritanium["market_path_names"] == ["Minerals"]

    assert pyerite["newest_date"] == "2026-10-20"
    assert pyerite["oldest_date"] == "2026-10-18"
    assert pyerite["missing_days"] == 3
    assert pyerite["highest_price"] is None
    assert pyerite["average_price"] is None
    assert pyerite["average_daily_order_count"] is None
    assert pyerite["average_daily_volume"] is None
    assert pyerite["received_at"] == RECEIVED_OLD
    assert pyerite["expires_at"] == "2099-01-01T00:00:00Z"
    assert pyerite["is_stale"] is False
    assert pyerite["market_group_id"] is None
    assert pyerite["market_path_ids"] is None

    csv_rows = list(csv.DictReader(StringIO(csv_path.read_text())))
    assert {row["static_release_id"] for row in csv_rows} == {"20260101T000000Z"}
    assert [int(row["type_id"]) for row in csv_rows] == [34, 35]
    assert csv_rows[0]["average_price"] == "2.55"
    assert csv_rows[0]["market_path_ids"] == "10"
    assert csv_rows[1]["average_price"] == ""
    assert csv_rows[1]["received_at"] == RECEIVED_OLD
    assert csv_rows[1]["market_path_ids"] == ""
    assert file_safe_string(report["generated_at"]) in json_path.name


def test_history_summary_rejects_stale_derived_data(
    environment: ReportEnvironment, tmp_path: Path
) -> None:
    """Never render a report using paths from another release."""
    with closing(sqlite3.connect(environment.settings.argus_dynamic_database)) as db:
        with db:
            db.execute("UPDATE sde_market_groups_state SET release_id = 'old-release'")
    destination = tmp_path / "stale-cache"

    result = invoke(environment, destination, "--region-id", str(REGION_ID), "--quiet")

    assert result.exit_code == 1
    assert "old-release" in result.stderr
    assert "20260101T000000Z" in result.stderr
    assert "eve-argus static sync" in result.stderr
    assert not destination.exists()


def test_history_summary_reports_incompatible_region_schema(
    tmp_path: Path,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
) -> None:
    """Identify a used dataset whose records cannot be decoded."""
    dynamic_path = tmp_path / "dynamic.sqlite"
    history_path = tmp_path / "market-history.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(dynamic_util.load_table_definitions())
    with closing(sqlite3.connect(history_path)) as connection:
        connection.executescript(history_util.load_table_definitions())
    static_path = make_report_sde(
        dynamic_path,
        {
            "marketGroups": ("marketGroupID", []),
            "types": ("typeID", []),
            "mapRegions": (
                "regionID",
                [{"regionID": REGION_ID, "name": {"en": 123}}],
            ),
        },
    )
    settings = Mock(spec=EveArgusSettings)
    settings.market_history_database = history_path
    settings.application_directory = tmp_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.argus_dynamic_database = dynamic_path
    environment = ReportEnvironment(
        settings=cast(EveArgusSettings, settings),
        history_path=history_path,
        static_path=static_path,
    )
    destination = tmp_path / "invalid-record"

    result = invoke(environment, destination, "--region-id", str(REGION_ID), "--quiet")

    assert result.exit_code == 1
    assert "mapRegions" in result.stderr
    assert "20260101T000000Z" in result.stderr
    assert "Update to the latest SDE release" in result.stderr
    assert not destination.exists()


def test_history_summary_default_uses_per_type_windows(
    environment: ReportEnvironment, tmp_path: Path
) -> None:
    """Without --start-date, each type's latest request yields its own date window."""
    result = invoke(
        environment,
        tmp_path / "reports",
        "--region-id",
        str(REGION_ID),
        "--period",
        "2",
    )
    assert result.exit_code == 0, result.output
    report = json.loads(next((tmp_path / "reports").glob("*.json")).read_text())
    assert report["start_date"] is None
    rows = {row["type_id"]: row for row in report["records"]}
    assert rows[34]["newest_date"] == first_possible_date(RECEIVED_RECENT)
    assert rows[35]["newest_date"] == first_possible_date(RECEIVED_OLD)
    assert rows[34]["newest_date"] != rows[35]["newest_date"]


def test_history_summary_hubs_adds_regions_and_deduplicates(
    environment: ReportEnvironment, tmp_path: Path
) -> None:
    """The hub flag adds distinct configured regions to explicit selections."""
    destination = tmp_path / "hubs"
    result = invoke(
        environment,
        destination,
        "--region-id",
        str(REGION_ID),
        "--hubs",
        "--quiet",
    )
    assert result.exit_code == 0, result.output
    assert len(list(destination.glob("*.json"))) == len(
        {hub.region_id for hub in MARKET_HUBS}
    )
    assert len(list(destination.glob("history-summary-The_Forge-*.json"))) == 1
    assert "no stored market history" in result.output
    for hub in MARKET_HUBS[1:]:
        empty_json = next(
            destination.glob(
                f"history-summary-{file_safe_string(hub.region_name)}-*.json"
            )
        )
        assert json.loads(empty_json.read_text())["records"] == []
        assert (
            len(
                list(
                    csv.DictReader(StringIO(empty_json.with_suffix(".csv").read_text()))
                )
            )
            == 0
        )


def test_history_summary_validation_and_overwrite(
    environment: ReportEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Require a selection and protect existing output unless overwrite is set."""
    no_selection = CliRunner().invoke(
        app,
        [
            "reports",
            "history-summary",
            "--legacy-static",
            "--to",
            str(tmp_path / "none"),
        ],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert no_selection.exit_code == 2
    assert "--region-id" in no_selection.output

    invalid_date = invoke(
        environment,
        tmp_path / "invalid-date",
        "--region-id",
        str(REGION_ID),
        "--start-date",
        "not-a-date",
    )
    assert invalid_date.exit_code == 2
    assert "--start-date" in invalid_date.output

    destination = tmp_path / "overwrite"
    monkeypatch.setattr(
        command,
        "Instant",
        Mock(now=Mock(return_value=Instant.parse_iso("2026-11-02T18:00:00Z"))),
    )
    result = invoke(environment, destination, "--region-id", str(REGION_ID), "--quiet")
    assert result.exit_code == 0, result.output
    json_path = next(destination.glob("*.json"))
    original = json_path.read_bytes()
    collision = invoke(
        environment, destination, "--region-id", str(REGION_ID), "--quiet"
    )
    assert collision.exit_code == 1
    assert "--overwrite" in collision.output
    assert json_path.read_bytes() == original
    replaced = invoke(
        environment,
        destination,
        "--region-id",
        str(REGION_ID),
        "--overwrite",
        "--quiet",
    )
    assert replaced.exit_code == 0, replaced.output
