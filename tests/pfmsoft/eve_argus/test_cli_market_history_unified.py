"""Selection, input, filtering, and regional behavior tests for market history."""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from json import dumps
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner, Result

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.esi_source.models import (
    FetchOutcome,
    FetchSuccess,
    MarketHistoryResponse,
    RequestIdentity,
    ResponseMetadata,
)
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings
from pfmsoft.eve_argus.static import (
    TypeMaterials_Material,
    TypeMaterialsRecord,
    TypeRecord,
)
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup


class Source:
    """A native source with controlled active IDs and history outcomes."""

    def __init__(self) -> None:
        """Initialize request recording."""
        self.history_requests: list[tuple[int, set[int]]] = []
        self.active_requests: list[int] = []
        self.active_ids = {34, 35, 99}

    @asynccontextmanager
    async def market_histories(
        self,
        *,
        region_id: int,
        type_ids: set[int],
        on_progress: object = None,
    ) -> AsyncGenerator[AsyncIterator[FetchOutcome[MarketHistoryResponse]]]:
        """Yield successful empty outcomes for every requested pair."""
        self.history_requests.append((region_id, set(type_ids)))

        async def values() -> AsyncIterator[FetchOutcome[MarketHistoryResponse]]:
            for type_id in sorted(type_ids):
                yield FetchSuccess(
                    value=MarketHistoryResponse(
                        region_id=region_id,
                        type_id=type_id,
                        metadata=ResponseMetadata(
                            received_at="2026-12-30T14:00:00Z",
                            expires_at="2026-12-31T11:05:00Z",
                        ),
                        history=[],
                    ),
                    request_identity=RequestIdentity(
                        operation_id="GetMarketsRegionIdHistory",
                        path_parameters={"region_id": region_id},
                        query_parameters={"type_id": type_id},
                        request_body=None,
                    ),
                    raw_result=Mock(),
                )

        yield values()

    async def market_types(
        self,
        *,
        region_id: int,
        language: object = None,
        on_progress: object = None,
    ) -> SimpleNamespace:
        """Return controlled active IDs."""
        self.active_requests.append(region_id)
        return SimpleNamespace(type_ids=set(self.active_ids))


@pytest.fixture
def environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[object, AsyncMock, Source]:
    """Provide native snapshot and source dependencies."""
    from pfmsoft.eve_argus.cli.fetch import market_history as command

    settings = get_settings(tmp_path)
    snapshot = Mock()
    snapshot.release_id = "release"
    regions = {
        1: SimpleNamespace(name="Region 1"),
        2: SimpleNamespace(name="Region 2"),
    }
    regions.update(
        {
            hub.region_id: SimpleNamespace(name=f"Region {hub.region_id}")
            for hub in MARKET_HUBS
        }
    )
    snapshot.regions.return_value = regions
    snapshot.types.return_value = {
        34: TypeRecord(
            type_id=34, group_id=1, name="Tritanium", published=True, market_group_id=2
        ),
        35: TypeRecord(
            type_id=35, group_id=1, name="Pyerite", published=True, market_group_id=2
        ),
        36: TypeRecord(
            type_id=36,
            group_id=1,
            name="Unpublished",
            published=False,
            market_group_id=2,
        ),
        37: TypeRecord(type_id=37, group_id=1, name="Nonmarket", published=True),
    }
    snapshot.market_group_paths.return_value = {
        1: DerivedMarketGroup(path_ids=(1,), path_names=("Root",), type_ids=()),
        2: DerivedMarketGroup(
            path_ids=(1, 2), path_names=("Root", "Minerals"), type_ids=(34, 35)
        ),
    }
    snapshot.market_type_ids.return_value = {34, 35}
    snapshot.blueprints.return_value = {}
    snapshot.type_materials.return_value = {
        34: TypeMaterialsRecord(
            type_id=34,
            materials=(TypeMaterials_Material(material_type_id=35, quantity=1),),
            randomized_materials=(),
        )
    }
    monkeypatch.setattr(
        command, "open_static_snapshot", Mock(return_value=nullcontext(snapshot))
    )
    link = Mock()
    link.__aenter__ = AsyncMock(return_value=link)
    link.__aexit__ = AsyncMock(return_value=False)
    factory = AsyncMock(return_value=link)
    monkeypatch.setattr(command, "create_eve_link", factory)
    source = Source()
    monkeypatch.setattr(command, "EsiSource", Mock(return_value=source))
    return settings, factory, source


def invoke(settings: object, *arguments: str) -> Result:
    """Invoke the market-history command."""
    return CliRunner().invoke(
        app,
        ["fetch", "market-history", *arguments],
        obj={SETTINGS_KEY: settings},
    )


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("--active", {34, 35}),
        ("--market-types", {34, 35}),
        ("--scrapmetal", {34, 35}),
    ],
)
def test_selection_modes(
    environment: tuple[object, AsyncMock, Source],
    mode: str,
    expected: set[int],
) -> None:
    """Active, market, and scrapmetal modes derive native selections."""
    settings, _factory, source = environment
    result = invoke(settings, "--region-id", "1", mode)
    assert result.exit_code == 0, result.output
    if expected:
        assert source.history_requests == [(1, expected)]
    else:
        assert source.history_requests == []


def test_market_filters_use_native_market_paths(
    environment: tuple[object, AsyncMock, Source],
) -> None:
    """Include and exclude operate on native market-group paths."""
    settings, _factory, source = environment
    result = invoke(
        settings,
        "--region-id",
        "1",
        "--market-types",
        "--include",
        "2",
        "--exclude",
        "2",
    )
    assert result.exit_code == 0, result.output
    assert source.history_requests == []


def test_explicit_ids_are_deduplicated(
    environment: tuple[object, AsyncMock, Source],
) -> None:
    """Repeated explicit IDs remain a distinct pair set."""
    settings, _factory, source = environment
    result = invoke(
        settings,
        "--region-id",
        "1",
        "--region-id",
        "1",
        "--type-id",
        "34",
        "--type-id",
        "34",
    )
    assert result.exit_code == 0, result.output
    assert source.history_requests == [(1, {34})]


def test_hubs_append_in_region_order(
    environment: tuple[object, AsyncMock, Source],
) -> None:
    """Hubs follow explicit regions and regions remain unique."""
    settings, _factory, source = environment
    result = invoke(settings, "--region-id", "2", "--type-id", "34", "--hubs")
    assert result.exit_code == 0, result.output
    region_order = [region_id for region_id, _types in source.history_requests]
    assert region_order[:1] == [2]
    assert region_order[1:] == [hub.region_id for hub in MARKET_HUBS]
    assert len(region_order) == len(set(region_order))


def test_multiple_regions_are_processed_in_order(
    environment: tuple[object, AsyncMock, Source],
) -> None:
    """Repeated regions preserve first-seen processing order."""
    settings, _factory, source = environment
    result = invoke(
        settings,
        "--region-id",
        "2",
        "--region-id",
        "1",
        "--region-id",
        "2",
        "--type-id",
        "34",
    )
    assert result.exit_code == 0, result.output
    assert [region for region, _types in source.history_requests] == [2, 1]


def test_from_file_combines_region_and_type_input(
    environment: tuple[object, AsyncMock, Source],
    tmp_path: Path,
) -> None:
    """A selection file supplies regions and validated type IDs."""
    settings, _factory, source = environment
    path = tmp_path / "selection.json"
    path.write_text(dumps({"region_ids": [1, 2], "type_ids": [34, 35]}))
    result = invoke(settings, "--from", str(path))
    assert result.exit_code == 0, result.output
    assert source.history_requests == [(1, {34, 35}), (2, {34, 35})]


@pytest.mark.parametrize(
    "content",
    [
        {"region_ids": [1]},
        {"region_ids": [1], "type_ids": []},
        {"region_ids": [99], "type_ids": [34]},
        {"region_ids": [1], "type_ids": [99]},
        "{bad",
    ],
)
def test_selection_file_errors_precede_link(
    environment: tuple[object, AsyncMock, Source],
    tmp_path: Path,
    content: object,
) -> None:
    """Malformed or unknown file selections fail before external resources."""
    settings, factory, source = environment
    path = tmp_path / "selection.json"
    path.write_text(content if isinstance(content, str) else dumps(content))
    result = invoke(settings, "--from", str(path))
    assert result.exit_code == 2
    factory.assert_not_awaited()
    assert source.history_requests == []


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (("--type-id", "34", "--active"), "exactly one"),
        (("--include", "2", "--type-id", "34"), "cannot be used"),
        (("--market-types", "--industry-types"), "exactly one"),
    ],
)
def test_selection_conflicts_fail_before_resources(
    environment: tuple[object, AsyncMock, Source],
    extra: tuple[str, ...],
    message: str,
) -> None:
    """Conflicting selection modes return a parameter error."""
    settings, factory, source = environment
    result = invoke(settings, "--region-id", "1", *extra)
    assert result.exit_code == 2
    assert message in " ".join(result.output.lower().split())
    factory.assert_not_awaited()
    assert source.history_requests == []


@pytest.mark.parametrize("quiet", [False, True])
def test_quiet_suppresses_progress_but_keeps_totals(
    environment: tuple[object, AsyncMock, Source],
    quiet: bool,
) -> None:
    """Quiet mode suppresses normal output; totals remain in normal mode."""
    settings, _factory, source = environment
    arguments = ["--region-id", "1", "--type-id", "34"]
    if quiet:
        arguments.append("--quiet")
    result = invoke(settings, *arguments)
    assert result.exit_code == 0, result.output
    if quiet:
        assert result.output == ""
    else:
        assert "Market history for Region 1" in result.output
        assert "Market history total" in result.output
