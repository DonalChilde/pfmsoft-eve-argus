"""Failure reporting and discovery isolation for native market-history fetches."""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pfmsoft.eve_link import EsiError, EsiFailure, EsiResult
from rich.console import Console
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.cli.fetch._helpers import report_market_history_failure
from pfmsoft.eve_argus.esi_source.errors import EsiRequestError
from pfmsoft.eve_argus.esi_source.models import (
    FetchFailure,
    FetchOutcome,
    FetchSuccess,
    MarketHistoryResponse,
    RequestIdentity,
    ResponseMetadata,
)
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings
from pfmsoft.eve_argus.static import TypeRecord


@pytest.mark.parametrize(
    ("published", "message"),
    [(True, "HTTP 404"), (False, None), (None, "HTTP 404")],
)
def test_failure_message_format(
    published: bool | None,
    message: str | None,
) -> None:
    """Failure names use static data and only state publication when known."""
    record = (
        None
        if published is None
        else TypeRecord(
            type_id=34,
            group_id=1,
            name="Tritanium",
            published=published,
            market_group_id=2,
        )
    )
    output = StringIO()
    report_market_history_failure(
        messenger=Console(file=output, width=240),
        region_label="The Forge (1)",
        type_id=34,
        type_record=record,
        failure_message=message,
    )
    text = output.getvalue()
    assert "The Forge (1)" in text
    assert "Tritanium (34)" in text or "Unknown type" in text
    assert ("Not Published" in text) is (published is False)


class Source:
    """Return history failures and controlled active discovery outcomes."""

    def __init__(self) -> None:
        """Initialize source behavior."""
        self.fail_history = True
        self.active_failure = False

    @asynccontextmanager
    async def market_histories(
        self,
        *,
        region_id: int,
        type_ids: set[int],
        on_progress: object = None,
    ) -> AsyncGenerator[AsyncIterator[FetchOutcome[MarketHistoryResponse]]]:
        """Yield one failure or success for each requested pair."""

        async def values() -> AsyncIterator[FetchOutcome[MarketHistoryResponse]]:
            for type_id in sorted(type_ids):
                if self.fail_history:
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
                    yield FetchFailure(
                        raw_result=raw,
                        error=EsiRequestError(raw),
                        request_identity=RequestIdentity(
                            operation_id="GetMarketsRegionIdHistory",
                            path_parameters={"region_id": region_id},
                            query_parameters={"type_id": type_id},
                            request_body=None,
                        ),
                    )
                else:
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
        """Return active IDs or raise a source-shaped discovery error."""
        if self.active_failure:
            raise RuntimeError("active discovery unavailable")
        return SimpleNamespace(type_ids={34})


@pytest.fixture
def environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[object, Source]:
    """Provide native static and source dependencies."""
    from pfmsoft.eve_argus.cli.fetch import market_history as command

    settings = get_settings(tmp_path)
    snapshot = Mock()
    snapshot.release_id = "release"
    snapshot.regions.return_value = {
        1: SimpleNamespace(name="The Forge"),
        2: SimpleNamespace(name="Region 2"),
    }
    snapshot.types.return_value = {
        34: TypeRecord(
            type_id=34,
            group_id=1,
            name="Tritanium",
            published=True,
            market_group_id=2,
        ),
        35: TypeRecord(
            type_id=35,
            group_id=1,
            name="Pyerite",
            published=False,
            market_group_id=2,
        ),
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
    monkeypatch.setattr(command, "create_eve_link", AsyncMock(return_value=link))
    source = Source()
    monkeypatch.setattr(command, "EsiSource", Mock(return_value=source))
    return settings, source


@pytest.mark.parametrize("selection", ["--type-id", "--active"])
@pytest.mark.parametrize("quiet", [False, True])
def test_type_failure_names_are_visible(
    environment: tuple[object, Source],
    selection: str,
    quiet: bool,
) -> None:
    """Explicit and active failures retain region/type context in quiet mode."""
    settings, _source = environment
    arguments = ["--region-id", "1", selection]
    if selection == "--type-id":
        arguments.append("34")
    if quiet:
        arguments.append("--quiet")
    result = CliRunner().invoke(
        app,
        ["fetch", "market-history", *arguments],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Failed: The Forge (1), Tritanium (34)" in " ".join(result.output.split())


def test_unpublished_type_is_preflight_failure(
    environment: tuple[object, Source],
) -> None:
    """Published static validation prevents an explicit unpublished request."""
    settings, source = environment
    result = CliRunner().invoke(
        app,
        ["fetch", "market-history", "--region-id", "1", "--type-id", "35"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 2
