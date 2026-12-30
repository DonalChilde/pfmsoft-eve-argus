"""Tests for the native market-history fetch command."""

from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pfmsoft.eve_link import EsiError, EsiFailure, EsiResult
from typer.testing import CliRunner, Result

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.esi_source.errors import EsiRequestError
from pfmsoft.eve_argus.esi_source.models import (
    FetchFailure,
    FetchOutcome,
    FetchSuccess,
    MarketHistoryResponse,
    RequestIdentity,
    ResponseMetadata,
)
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
from pfmsoft.eve_argus.static import TypeRecord


def identity(*, region_id: int, type_id: int) -> RequestIdentity:
    """Create a correlated source request identity."""
    return RequestIdentity(
        operation_id="GetMarketsRegionIdHistory",
        path_parameters={"region_id": region_id},
        query_parameters={"type_id": type_id},
        request_body=None,
    )


def success(
    *, region_id: int = 1, type_id: int = 34
) -> FetchSuccess[MarketHistoryResponse]:
    """Create a successful empty market-history response."""
    return FetchSuccess(
        value=MarketHistoryResponse(
            region_id=region_id,
            type_id=type_id,
            metadata=ResponseMetadata(
                received_at="2026-12-30T14:00:00Z",
                expires_at="2026-12-31T11:05:00Z",
            ),
            history=[],
        ),
        request_identity=identity(region_id=region_id, type_id=type_id),
        raw_result=EsiResult(input_index=0, request=None, result=Mock()),
    )


def failure(*, region_id: int = 1, type_id: int = 34) -> FetchFailure:
    """Create a deterministic source failure."""
    raw = EsiResult(
        input_index=0,
        request=None,
        result=EsiFailure(
            error=EsiError(
                code="http_error",
                message="HTTP error",
                http_status=404,
                server_error={"error": "Type not found"},
            )
        ),
    )
    return FetchFailure(
        raw_result=raw,
        error=EsiRequestError(raw),
        request_identity=identity(region_id=region_id, type_id=type_id),
    )


class Source:
    """Return controlled native-source outcomes."""

    def __init__(self, outcomes: Sequence[FetchOutcome[MarketHistoryResponse]]) -> None:
        """Initialize source outcomes."""
        self.outcomes = list(outcomes)
        self.requests: list[set[int]] = []

    @asynccontextmanager
    async def market_histories(
        self,
        *,
        region_id: int,
        type_ids: set[int],
        on_progress: object = None,
    ) -> AsyncGenerator[AsyncIterator[FetchOutcome[MarketHistoryResponse]]]:
        """Yield controlled history outcomes."""
        self.requests.append(type_ids)

        async def values() -> AsyncIterator[FetchOutcome[MarketHistoryResponse]]:
            for outcome in self.outcomes:
                yield outcome

        yield values()

    async def market_types(
        self,
        *,
        region_id: int,
        language: object = None,
        on_progress: object = None,
    ) -> SimpleNamespace:
        """Return controlled active type IDs."""
        return SimpleNamespace(type_ids={34})


@pytest.fixture
def environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[EveArgusSettings, AsyncMock, Source]:
    """Install native snapshot, Eve Link, and ESI source seams."""
    from pfmsoft.eve_argus.cli.fetch import market_history as command

    settings = get_settings(tmp_path)
    snapshot = Mock()
    snapshot.release_id = "release"
    snapshot.regions.return_value = {1: SimpleNamespace(name="The Forge")}
    snapshot.types.return_value = {
        34: TypeRecord(
            type_id=34,
            group_id=1,
            name="Tritanium",
            published=True,
            market_group_id=2,
        )
    }
    snapshot.market_group_paths.return_value = {}
    snapshot.market_type_ids.return_value = {34}
    snapshot.blueprints.return_value = {}
    snapshot.type_materials.return_value = {}
    monkeypatch.setattr(
        command, "open_static_snapshot", Mock(return_value=nullcontext(snapshot))
    )

    link = Mock()
    link.__aenter__ = AsyncMock(return_value=link)
    link.__aexit__ = AsyncMock(return_value=False)
    factory = AsyncMock(return_value=link)
    monkeypatch.setattr(command, "create_eve_link", factory)
    source = Source([success()])
    monkeypatch.setattr(command, "EsiSource", Mock(return_value=source))
    return settings, factory, source


def invoke(settings: EveArgusSettings, arguments: list[str]) -> Result:
    """Invoke one fetch command with independent settings."""
    return CliRunner().invoke(
        app,
        ["fetch", "market-history", *arguments],
        obj={SETTINGS_KEY: settings},
    )


@pytest.mark.parametrize("quiet", [False, True])
def test_explicit_pair_reports_native_result(
    environment: tuple[EveArgusSettings, AsyncMock, Source],
    quiet: bool,
) -> None:
    """An explicit pair uses the native store and source, in quiet or normal mode."""
    settings, factory, source = environment
    arguments = ["--region-id", "1", "--type-id", "34"]
    if quiet:
        arguments.append("--quiet")
    result = invoke(settings, arguments)
    assert result.exit_code == 0, result.output
    assert source.requests == [{34}]
    assert settings.market_history_new_database.is_file()
    assert factory.await_count == 1
    if quiet:
        assert result.output == ""
    else:
        assert "Fetched and stored market history" in result.output
        assert "selected=1, updated=1" in result.output


def test_native_failure_is_visible_and_quiet_does_not_hide_errors(
    environment: tuple[EveArgusSettings, AsyncMock, Source],
) -> None:
    """Source failures leave a visible error and a nonzero status in quiet mode."""
    settings, factory, source = environment
    source.outcomes = [failure()]
    result = invoke(settings, ["--region-id", "1", "--type-id", "34", "--quiet"])
    assert result.exit_code == 1
    assert "Tritanium (34)" in result.output
    assert "HTTP" in result.output
    factory.assert_awaited_once()


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--region-id", "1"],
        ["--type-id", "34"],
        ["--region-id", "invalid", "--type-id", "34"],
        ["--region-id", "99", "--type-id", "34"],
        ["--region-id", "1", "--type-id", "99"],
    ],
)
def test_argument_or_static_errors_precede_link(
    environment: tuple[EveArgusSettings, AsyncMock, Source],
    arguments: list[str],
) -> None:
    """Missing, malformed, or unknown IDs fail before Eve Link is acquired."""
    settings, factory, source = environment
    result = invoke(settings, arguments)
    assert result.exit_code == 2
    factory.assert_not_awaited()
    assert source.requests == []


@pytest.mark.parametrize(
    "option", ["--legacy-static", "--workers", "--failure-limit", "-s"]
)
def test_removed_acquisition_options_are_rejected(option: str) -> None:
    """Breaking stale options are not silently accepted."""
    result = invoke(Mock(), ["--region-id", "1", "--type-id", "34", option])
    assert result.exit_code == 2
    assert "No such option" in result.output


def test_help_lists_native_controls(
    environment: tuple[EveArgusSettings, AsyncMock, Source],
) -> None:
    """Help documents native selection and progress controls."""
    settings, _factory, _source = environment
    result = invoke(settings, ["--help"])
    assert result.exit_code == 0
    assert "--region-id" in result.output
    assert "--active" in result.output
    assert "--market-types" in result.output
    assert "--industry-types" in result.output
    assert "--scrapmetal" in result.output
    assert "--progress" in result.output
    assert "--quiet" in result.output
