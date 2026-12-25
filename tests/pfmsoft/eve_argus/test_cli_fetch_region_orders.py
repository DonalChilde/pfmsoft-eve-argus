"""Tests for regional and hub selection in the market-orders command."""

import asyncio
import json
from collections.abc import Callable, Generator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call

import pytest
from typer.testing import CliRunner

from pfmsoft.eve_argus.application import market_orders as operation
from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.cli.fetch import region_orders as command
from pfmsoft.eve_argus.dynamic.models import MarketOrdersResponse
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.fetch_esi.update import UpdateResult, UpdateStatus
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings


def test_market_orders_api_stops_on_failure_and_preserves_results() -> None:
    """Direct callers receive ordered events and the failure without CLI output."""
    from pfmsoft.eve_argus.application.market_orders import (
        MarketOrdersResult,
        MarketOrdersStarted,
        fetch_market_orders,
    )

    resources = Mock()
    events = []
    with pytest.MonkeyPatch.context() as monkeypatch:
        updater = AsyncMock(
            return_value=UpdateResult(
                status=UpdateStatus.FAILED,
                previous_state=None,
                failure_message="ESI unavailable",
            )
        )
        monkeypatch.setattr(
            "pfmsoft.eve_argus.application.market_orders.update_market_orders",
            updater,
        )
        results = asyncio.run(
            fetch_market_orders(
                resources,
                region_ids=(42, 42, 43),
                compatibility_date="2026-01-01",
                language="de",
                on_event=events.append,
            )
        )

    assert len(results) == 1
    assert results[0].region_id == 42
    assert results[0].update.failure_message == "ESI unavailable"
    assert results[0].order_count is None
    assert isinstance(events[0], MarketOrdersStarted)
    assert isinstance(events[1], MarketOrdersResult)
    assert events[1] == results[0]
    updater.assert_awaited_once_with(
        resources.esi_link,
        resources.argus_dynamic_db_connection,
        region_id=42,
        compatibility_date="2026-01-01",
        language="de",
    )


def test_market_orders_api_deduplicates_and_returns_order_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct callers receive each unique region's stored response and count."""
    resources = Mock()
    response = MarketOrdersResponse(
        response_metadata_id=7,
        received_at="2026-10-25T00:00:00Z",
        expires_at=None,
        argus_expires_at=None,
        region_id=42,
    )
    updater = AsyncMock(
        return_value=UpdateResult(status=UpdateStatus.SKIPPED, previous_state=response)
    )
    counter = Mock(return_value=4)
    monkeypatch.setattr(operation, "update_market_orders", updater)
    monkeypatch.setattr(operation.read, "market_order_count", counter)

    results = asyncio.run(operation.fetch_market_orders(resources, region_ids=(42, 42)))

    assert len(results) == 1
    assert results[0].region_id == 42
    assert results[0].update.status is UpdateStatus.SKIPPED
    assert results[0].order_count == 4
    updater.assert_awaited_once()
    counter.assert_called_once_with(
        resources.argus_dynamic_db_connection, response_metadata_id=7
    )


def test_market_orders_api_stops_on_missing_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not fetch later regions or count orders when a response is missing."""
    resources = Mock()
    updater = AsyncMock(
        return_value=UpdateResult(status=UpdateStatus.UPDATED, previous_state=None)
    )
    counter = Mock()
    monkeypatch.setattr(operation, "update_market_orders", updater)
    monkeypatch.setattr(operation.read, "market_order_count", counter)

    results = asyncio.run(operation.fetch_market_orders(resources, region_ids=(42, 43)))

    assert len(results) == 1
    assert results[0].order_count is None
    updater.assert_awaited_once()
    counter.assert_not_called()


def test_market_orders_api_requires_regions() -> None:
    """Reject an empty direct request before accessing any resources."""
    resources = Mock()
    with pytest.raises(ValueError, match="at least one region"):
        asyncio.run(operation.fetch_market_orders(resources, region_ids=()))
    assert resources.mock_calls == []


@dataclass(slots=True, kw_only=True)
class CommandEnvironment:
    """Mocked command dependencies without database or network access."""

    settings: EveArgusSettings
    resources: Mock
    factory: Mock
    manager: Mock
    updater: AsyncMock
    order_counter: Mock


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch) -> CommandEnvironment:
    """Replace resource acquisition and the market-order updater."""
    resources = Mock()
    manager = Mock()
    manager.__aenter__ = AsyncMock(return_value=resources)
    manager.__aexit__ = AsyncMock(return_value=False)
    factory = Mock(return_value=manager)
    monkeypatch.setattr(command, "EveArgusResources", factory)
    response = MarketOrdersResponse(
        response_metadata_id=1,
        received_at="2026-10-25T00:00:00Z",
        expires_at=None,
        argus_expires_at=None,
        region_id=10000002,
    )
    updater = AsyncMock(
        return_value=UpdateResult(
            status=UpdateStatus.UPDATED, previous_state=None, new_state=response
        )
    )
    monkeypatch.setattr(operation, "update_market_orders", updater)
    order_counter = Mock(return_value=12345)
    monkeypatch.setattr(operation.read, "market_order_count", order_counter)
    return CommandEnvironment(
        settings=Mock(spec=EveArgusSettings, language="de"),
        resources=resources,
        factory=factory,
        manager=manager,
        updater=updater,
        order_counter=order_counter,
    )


@pytest.mark.parametrize(
    ("arguments", "region_ids"),
    [
        (["--region-id", "42"], [42]),
        (["--region-id", "42", "--region-id", "43", "--region-id", "42"], [42, 43]),
        (["--hubs"], list(dict.fromkeys(hub.region_id for hub in MARKET_HUBS))),
        (
            [
                "--region-id",
                "42",
                "--region-id",
                str(MARKET_HUBS[0].region_id),
                "--hubs",
            ],
            list(dict.fromkeys([42, *(hub.region_id for hub in MARKET_HUBS)])),
        ),
    ],
)
def test_fetch_selected_regions(
    environment: CommandEnvironment, arguments: list[str], region_ids: list[int]
) -> None:
    """Fetch each selected region once, in explicit-then-hub order."""
    result = CliRunner().invoke(
        app,
        [
            "fetch",
            "market-orders",
            *(
                []
                if "--argus-static" in arguments or "--legacy-static" in arguments
                else ["--legacy-static"]
            ),
            *arguments,
        ],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 0, result.output
    assert environment.updater.await_args_list == [
        call(
            environment.resources.esi_link,
            environment.resources.argus_dynamic_db_connection,
            region_id=region_id,
            compatibility_date=environment.settings.compatibility_date,
            language="de",
        )
        for region_id in region_ids
    ]
    environment.factory.assert_called_once()
    environment.manager.__aexit__.assert_awaited_once()
    assert environment.resources.argus_dynamic_db_connection.mock_calls == []
    assert "Fetched and stored market orders" in result.output
    assert result.output.count("Stored orders: 12,345") == len(region_ids)
    assert environment.order_counter.call_count == len(region_ids)


@pytest.mark.parametrize("quiet", [False, True])
def test_fetch_cached_orders(environment: CommandEnvironment, *, quiet: bool) -> None:
    """Cached responses are reported without reading orders or writing summaries."""
    response = environment.updater.return_value.new_state
    environment.updater.return_value = UpdateResult(
        status=UpdateStatus.SKIPPED, previous_state=response
    )
    result = CliRunner().invoke(
        app,
        [
            "fetch",
            "market-orders",
            "--legacy-static",
            "--region-id",
            "42",
            *(["--quiet"] if quiet else []),
        ],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 0, result.output
    assert environment.resources.argus_dynamic_db_connection.mock_calls == []
    if quiet:
        assert result.output == ""
    else:
        assert "Using cached market orders for region 42" in result.output
        assert "Stored orders: 12,345" in result.output
    environment.order_counter.assert_called_once_with(
        environment.resources.argus_dynamic_db_connection,
        response_metadata_id=response.response_metadata_id,
    )


def test_fetch_requires_selection(environment: CommandEnvironment) -> None:
    """Missing selection fails before acquiring resources."""
    result = CliRunner().invoke(
        app,
        ["fetch", "market-orders", "--legacy-static"],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 2
    assert "use --from, or use --hubs." in " ".join(
        result.output.replace("│", " ").split()
    )
    environment.factory.assert_not_called()
    environment.updater.assert_not_awaited()


def test_legacy_hub_orders_command_is_removed() -> None:
    """Advertise the unified command and reject the removed legacy command."""
    runner = CliRunner()
    help_result = runner.invoke(app, ["fetch", "--help"])
    assert help_result.exit_code == 0
    assert "market-orders" in help_result.output
    assert "hub-orders" not in help_result.output

    result = runner.invoke(app, ["fetch", "hub-orders"])
    assert result.exit_code == 2
    assert "No such command" in result.output


@pytest.mark.parametrize("quiet", [False, True])
def test_fetch_failure_stops_regions(
    environment: CommandEnvironment, *, quiet: bool
) -> None:
    """A failed fetch exits nonzero, reports errors even when quiet, and closes resources."""
    environment.updater.return_value = UpdateResult(
        status=UpdateStatus.FAILED,
        previous_state=None,
        failure_message="ESI unavailable",
    )
    result = CliRunner().invoke(
        app,
        [
            "fetch",
            "market-orders",
            "--legacy-static",
            "--region-id",
            "42",
            "--region-id",
            "43",
            *(["--quiet"] if quiet else []),
        ],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 1
    assert "ESI unavailable" in result.output
    environment.updater.assert_awaited_once()
    environment.manager.__aexit__.assert_awaited_once()
    environment.order_counter.assert_not_called()


@pytest.mark.parametrize("status", [UpdateStatus.UPDATED, UpdateStatus.SKIPPED])
def test_fetch_missing_response_reports_error_when_quiet(
    environment: CommandEnvironment, *, status: UpdateStatus
) -> None:
    """An invalid update result must not produce a silent or successful exit."""
    environment.updater.return_value = UpdateResult(status=status, previous_state=None)
    result = CliRunner().invoke(
        app,
        ["fetch", "market-orders", "--legacy-static", "--region-id", "42", "--quiet"],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 1
    assert "No market orders for region 42 response is available" in result.output
    environment.manager.__aexit__.assert_awaited_once()


def _selection_file(tmp_path: Path, content: object) -> Path:
    path = tmp_path / "selection.json"
    path.write_text(json.dumps(content))
    return path


def test_native_region_selection_without_legacy_imports(
    tmp_path: Path, run_without_legacy_static: Callable[..., None]
) -> None:
    """Validate Argus regions without importing the legacy static adapter."""
    path = _selection_file(tmp_path, {"region_ids": [42]})
    run_without_legacy_static(
        """
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.cli.fetch import region_orders
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings

snapshot = Mock()
snapshot.regions.return_value = {42: object()}
region_orders.open_static_snapshot = Mock(return_value=nullcontext(snapshot))
region_orders._fetch_region_orders = AsyncMock()
result = CliRunner().invoke(
    app,
    ["fetch", "market-orders", "--region-id", "43", "--from", sys.argv[1],
     "--argus-static", "--quiet"],
    obj={SETTINGS_KEY: get_settings(Path(sys.argv[1]).parent)},
)
assert result.exit_code == 0, (result.output, result.exception)
snapshot.regions.assert_called_once()
assert region_orders._fetch_region_orders.await_args.kwargs["region_ids"] == [43, 42]
""",
        str(path),
    )


def test_legacy_region_ids_are_read_under_the_snapshot_lock(
    environment: CommandEnvironment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep legacy reads pinned and release the snapshot before returning IDs."""
    from pfmsoft.eve_argus.application._legacy_regions import load_legacy_region_ids

    snapshot = Mock()
    locked = False

    def records(*args: object, **kwargs: object) -> list[tuple[int, Mock]]:
        assert locked
        return [(1, Mock(regionID=42)), (2, Mock(regionID=43))]

    snapshot.records.side_effect = records

    @contextmanager
    def open_legacy(_settings: EveArgusSettings) -> Generator[Mock]:
        nonlocal locked
        locked = True
        try:
            yield snapshot
        finally:
            locked = False

    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", open_legacy)
    assert load_legacy_region_ids(environment.settings) == {42, 43}
    assert not locked
    snapshot.records.assert_called_once_with(
        "mapRegions", converter=converters.mapRegions
    )


def test_from_file_regions_follow_explicit_and_precede_hubs(
    environment: CommandEnvironment,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """File regions are validated and fetched between explicit and hub regions."""
    hub_ids = [hub.region_id for hub in MARKET_HUBS]
    snapshot = Mock()
    snapshot.records.return_value = [
        (region_id, Mock(regionID=region_id)) for region_id in [42, 43, 44, *hub_ids]
    ]
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot",
        Mock(return_value=nullcontext(snapshot)),
    )
    path = _selection_file(tmp_path, {"region_ids": [44, 42, 43]})
    result = CliRunner().invoke(
        app,
        [
            "fetch",
            "market-orders",
            "--legacy-static",
            "--region-id",
            "42",
            "--from",
            str(path),
            "--hubs",
        ],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 0, result.output
    assert [
        item.kwargs["region_id"] for item in environment.updater.await_args_list
    ] == list(dict.fromkeys([42, 44, 43, *hub_ids]))
    snapshot.records.assert_called_once_with(
        "mapRegions", converter=converters.mapRegions
    )


def test_from_file_alone(
    environment: CommandEnvironment,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A selection file satisfies the region requirement; type_ids are ignored."""
    snapshot = Mock()
    snapshot.records.return_value = [(42, Mock(regionID=42))]
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot",
        Mock(return_value=nullcontext(snapshot)),
    )
    path = _selection_file(tmp_path, {"region_ids": [42], "type_ids": [1]})
    result = CliRunner().invoke(
        app,
        ["fetch", "market-orders", "--legacy-static", "--from", str(path)],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 0, result.output
    assert [
        item.kwargs["region_id"] for item in environment.updater.await_args_list
    ] == [42]


def test_from_file_unknown_regions_fail_before_fetching(
    environment: CommandEnvironment,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """File regions missing from the static database stop the command."""
    snapshot = Mock()
    snapshot.records.return_value = [(42, Mock(regionID=42))]
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot",
        Mock(return_value=nullcontext(snapshot)),
    )
    path = _selection_file(tmp_path, {"region_ids": [42, 7]})
    result = CliRunner().invoke(
        app,
        ["fetch", "market-orders", "--legacy-static", "--from", str(path)],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 2, result.output
    assert "Unknown region IDs" in result.output
    assert "[7]" in result.output
    environment.factory.assert_not_called()
    environment.updater.assert_not_awaited()


@pytest.mark.parametrize(
    ("selected_id", "expected_exit"),
    [(42, 0), (43, 2)],
)
def test_from_file_argus_regions_use_active_generation(
    environment: CommandEnvironment,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    selected_id: int,
    expected_exit: int,
) -> None:
    """Validate regions against Argus before starting network work."""
    from pfmsoft.eve_argus.settings import get_settings
    from pfmsoft.eve_argus.static import import_release
    from pfmsoft.eve_argus.static.metadata import supported_schemas
    from pfmsoft.eve_argus.static.source import SdeReleaseSource

    environment.settings = get_settings(tmp_path)
    source = Mock(spec=SdeReleaseSource)
    source.release_id = "argus-release"
    source.build_number = 1
    source.tenant = "tranquility"
    source.schema.side_effect = supported_schemas().__getitem__
    source.records.side_effect = {
        "categories": [],
        "groups": [],
        "metaGroups": [],
        "marketGroups": [],
        "types": [],
        "mapRegions": [
            {
                "regionID": 42,
                "name": {"en": "Example"},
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
    import_release(environment.settings, source=source)
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    path = _selection_file(tmp_path, {"region_ids": [selected_id]})
    result = CliRunner().invoke(
        app,
        ["fetch", "market-orders", "--from", str(path), "--argus-static", "--quiet"],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == expected_exit, (result.output, result.exception)
    if expected_exit == 0:
        environment.updater.assert_awaited_once()
    else:
        assert "Unknown region IDs" in result.output
        environment.factory.assert_not_called()
    legacy.assert_not_called()


def test_from_file_missing_argus_never_falls_back(
    environment: CommandEnvironment, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A missing Argus catalog fails visibly before accessing fetch resources."""
    from pfmsoft.eve_argus.settings import get_settings

    environment.settings = get_settings(tmp_path)
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    path = _selection_file(tmp_path, {"region_ids": [42]})
    result = CliRunner().invoke(
        app,
        ["fetch", "market-orders", "--from", str(path), "--quiet"],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert result.exit_code == 1
    assert "Static catalog" in result.output
    environment.factory.assert_not_called()
    legacy.assert_not_called()


def test_from_file_old_argus_generation_reports_missing_regions(
    environment: CommandEnvironment, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A retained generation without map data must not start fetching."""
    snapshot = Mock()
    snapshot.regions.side_effect = LookupError("mapRegions requires a new import")
    monkeypatch.setattr(
        command, "open_static_snapshot", Mock(return_value=nullcontext(snapshot))
    )
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    path = _selection_file(tmp_path, {"region_ids": [42]})
    result = CliRunner().invoke(
        app,
        ["fetch", "market-orders", "--from", str(path), "--argus-static", "--quiet"],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert result.exit_code == 1
    assert "mapRegions requires a new import" in result.output
    environment.factory.assert_not_called()
    legacy.assert_not_called()


def test_from_file_incompatible_static_data_is_reported(
    environment: CommandEnvironment, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Static conversion failures remain visible even with quiet enabled."""
    snapshot = Mock()
    snapshot.records.side_effect = ValueError(
        "Cannot validate mapRegions for release broken. Roll back."
    )
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot",
        Mock(return_value=nullcontext(snapshot)),
    )
    path = _selection_file(tmp_path, {"region_ids": [42]})
    result = CliRunner().invoke(
        app,
        ["fetch", "market-orders", "--legacy-static", "--from", str(path), "--quiet"],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 1
    assert "mapRegions" in result.stderr
    assert "broken" in result.stderr
    environment.factory.assert_not_called()
    environment.updater.assert_not_awaited()


@pytest.mark.parametrize("content", ["{bad", {"region_ids": ["42"]}, {}])
def test_from_file_malformed_fails_before_resources(
    environment: CommandEnvironment, tmp_path: Path, content: object
) -> None:
    """Malformed selection files are usage errors raised before opening resources."""
    path = tmp_path / "selection.json"
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    result = CliRunner().invoke(
        app,
        ["fetch", "market-orders", "--legacy-static", "--from", str(path)],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 2, result.output
    environment.factory.assert_not_called()
    environment.updater.assert_not_awaited()


def test_from_missing_file_fails(
    environment: CommandEnvironment, tmp_path: Path
) -> None:
    """A missing selection file is a usage error."""
    result = CliRunner().invoke(
        app,
        [
            "fetch",
            "market-orders",
            "--legacy-static",
            "--from",
            str(tmp_path / "missing.json"),
        ],
        obj={SETTINGS_KEY: environment.settings},
    )

    assert result.exit_code == 2, result.output
    environment.factory.assert_not_called()
