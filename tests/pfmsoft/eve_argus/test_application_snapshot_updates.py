"""Verify reusable fetch operations over caller-owned resources."""

import asyncio
import importlib
from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app as cli_app
from pfmsoft.eve_argus.fetch_esi.update import UpdateResult, UpdateStatus
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings


@pytest.mark.parametrize(
    ("module_name", "update_name", "fetch_name", "identity"),
    [
        ("markets_prices", "update_markets_prices", "markets_prices", {}),
        (
            "system_cost_indices",
            "update_system_cost_indices",
            "system_cost_indices",
            {},
        ),
        (
            "corporation_blueprints",
            "update_corporation_blueprints",
            "corporation_blueprints",
            {"corporation_id": 7, "character_id": 8, "credential_name": "test"},
        ),
        (
            "corporation_industry_jobs",
            "update_corporation_industry_jobs",
            "corporation_industry_jobs",
            {"corporation_id": 7, "character_id": 8, "credential_name": "test"},
        ),
    ],
)
def test_snapshot_updaters_forward_language(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    update_name: str,
    fetch_name: str,
    identity: dict[str, int | str],
) -> None:
    """Forward the requested language to the ESI boundary."""
    module = importlib.import_module(f"pfmsoft.eve_argus.fetch_esi.{module_name}")
    fetch = AsyncMock()
    monkeypatch.setattr(module.EsiFetch, fetch_name, fetch)

    async def invoke_fetch(
        *, read_current: object, fetch: Callable[[], Awaitable[object]], store: object
    ) -> None:
        await fetch()

    monkeypatch.setattr(module, "update_if_expired", invoke_fetch)
    asyncio.run(getattr(module, update_name)(Mock(), Mock(), language="de", **identity))
    assert fetch.await_args is not None
    assert fetch.await_args.kwargs["language"] == "de"


@pytest.mark.parametrize(
    ("operation_name", "updater_name", "reader_name", "identity"),
    [
        ("fetch_markets_prices", "update_markets_prices", "markets_prices", {}),
        (
            "fetch_industry_systems",
            "update_system_cost_indices",
            "system_cost_indices",
            {},
        ),
        (
            "fetch_corporation_blueprints",
            "update_corporation_blueprints",
            "corporation_blueprints",
            {"corporation_id": 7, "character_id": 8, "credential_name": "test"},
        ),
        (
            "fetch_corporation_jobs",
            "update_corporation_industry_jobs",
            "corporation_industry_jobs",
            {"corporation_id": 7, "character_id": 8, "credential_name": "test"},
        ),
    ],
)
@pytest.mark.parametrize("status", list(UpdateStatus))
def test_snapshot_fetch_outcomes_and_progress(
    monkeypatch: pytest.MonkeyPatch,
    operation_name: str,
    updater_name: str,
    reader_name: str,
    identity: dict[str, int | str],
    status: UpdateStatus,
) -> None:
    """Return each update outcome and count only newly stored datasets."""
    from pfmsoft.eve_argus.application import snapshot_updates as app

    response = Mock(response_metadata_id=42)
    update = UpdateResult(
        status=status,
        previous_state=response if status is UpdateStatus.SKIPPED else None,
        new_state=response if status is UpdateStatus.UPDATED else None,
        failure_message="failure" if status is UpdateStatus.FAILED else None,
    )
    updater = AsyncMock(return_value=update)
    reader = Mock(return_value=Mock(records=(1, 2, 3)))
    monkeypatch.setattr(app, updater_name, updater)
    monkeypatch.setattr(app.read, reader_name, reader)
    resources = Mock()
    events: list[UpdateResult[object]] = []
    outcome = asyncio.run(
        getattr(app, operation_name)(
            resources,
            compatibility_date="2026-01-01",
            language="de",
            on_update=events.append,
            **identity,
        )
    )
    assert outcome.update is update
    assert outcome.record_count == (3 if status is UpdateStatus.UPDATED else None)
    assert events == [update]
    updater.assert_awaited_once_with(
        resources.esi_link,
        resources.argus_dynamic_db_connection,
        compatibility_date="2026-01-01",
        language="de",
        **identity,
    )
    if status is UpdateStatus.UPDATED:
        reader.assert_called_once_with(
            resources.argus_dynamic_db_connection, response_metadata_id=42
        )
    else:
        reader.assert_not_called()


def test_snapshot_fetch_callback_failure_prevents_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A callback error propagates before newly stored records are read."""
    from pfmsoft.eve_argus.application import snapshot_updates as app

    update = UpdateResult(
        status=UpdateStatus.UPDATED, previous_state=None, new_state=Mock()
    )
    monkeypatch.setattr(app, "update_markets_prices", AsyncMock(return_value=update))
    reader = Mock()
    monkeypatch.setattr(app.read, "markets_prices", reader)
    callback = Mock(side_effect=RuntimeError("stop"))
    with pytest.raises(RuntimeError, match="stop"):
        asyncio.run(app.fetch_markets_prices(Mock(), on_update=callback))
    reader.assert_not_called()


def test_snapshot_fetch_missing_response_is_returned_without_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expose an update without a response for the caller to handle."""
    from pfmsoft.eve_argus.application import snapshot_updates as application

    update = UpdateResult(status=UpdateStatus.UPDATED, previous_state=None)
    monkeypatch.setattr(
        application, "update_markets_prices", AsyncMock(return_value=update)
    )
    reader = Mock()
    monkeypatch.setattr(application.read, "markets_prices", reader)
    result = asyncio.run(application.fetch_markets_prices(Mock()))
    assert result.update is update
    assert result.update.new_state is None
    assert result.record_count is None
    reader.assert_not_called()


@pytest.mark.parametrize(
    ("module_name", "command", "updater_name", "reader_name"),
    [
        ("markets_prices", "markets-prices", "update_markets_prices", "markets_prices"),
        (
            "industry_systems",
            "industry-systems",
            "update_system_cost_indices",
            "system_cost_indices",
        ),
        (
            "corporation_blueprints",
            "corporation-blueprints",
            "update_corporation_blueprints",
            "corporation_blueprints",
        ),
        (
            "corporation_jobs",
            "corporation-jobs",
            "update_corporation_industry_jobs",
            "corporation_industry_jobs",
        ),
    ],
)
def test_snapshot_fetch_cli_reports_updated_count(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    command: str,
    updater_name: str,
    reader_name: str,
) -> None:
    """Each CLI delegates the update and reports the stored count."""
    from pfmsoft.eve_argus.application import snapshot_updates as application

    cli_module = importlib.import_module(f"pfmsoft.eve_argus.cli.fetch.{module_name}")
    response = Mock(response_metadata_id=42, argus_expires_at=None, expires_at=None)
    update = UpdateResult(
        status=UpdateStatus.UPDATED, previous_state=None, new_state=response
    )
    updater = AsyncMock(return_value=update)
    monkeypatch.setattr(application, updater_name, updater)
    monkeypatch.setattr(
        application.read, reader_name, Mock(return_value=Mock(records=(1, 2)))
    )
    resources = Mock()
    manager = Mock()
    manager.__aenter__ = AsyncMock(return_value=resources)
    manager.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(cli_module, "EveArgusResources", Mock(return_value=manager))
    settings = Mock(spec=EveArgusSettings, language="de")
    settings.corporation_id = 7
    settings.character_id = 8
    settings.credential_name = "test"
    settings.compatibility_date = None
    result = CliRunner().invoke(
        cli_app, ["fetch", command], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert updater.await_args is not None
    assert updater.await_args.kwargs["language"] == "de"
    assert "Fetched and stored" in result.output
    assert "Read 2" in result.output
