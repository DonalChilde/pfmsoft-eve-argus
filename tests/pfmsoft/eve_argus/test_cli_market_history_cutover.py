"""CLI cutover tests with isolated storage and no network access."""

from contextlib import nullcontext
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
from pfmsoft.eve_argus.static import TypeRecord
from tests.pfmsoft.eve_argus.market_history_new.test_market_history import (
    Source,
    failure,
    response,
    success,
)

type Cutover = tuple[EveArgusSettings, AsyncMock, Source]


@pytest.fixture
def cutover(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Cutover:
    """Provide a native snapshot, mock ESI source, and independent settings."""
    from pfmsoft.eve_argus.cli.fetch import market_history as command

    settings = get_settings(tmp_path)
    snapshot = Mock()
    region = Mock()
    region.name = "Region"
    snapshot.regions.return_value = {1: region}
    snapshot.types.return_value = {
        34: TypeRecord(
            type_id=34, group_id=1, published=True, market_group_id=2, name="Tritanium"
        )
    }
    snapshot.market_type_ids.return_value = {34}
    snapshot.release_id = "release"
    monkeypatch.setattr(
        command, "open_static_snapshot", Mock(return_value=nullcontext(snapshot))
    )
    link = Mock()
    link.__aenter__ = AsyncMock(return_value=link)
    link.__aexit__ = AsyncMock(return_value=False)
    factory = AsyncMock(return_value=link)
    monkeypatch.setattr(command, "create_eve_link", factory)
    source = Source([success(response())])
    monkeypatch.setattr(command, "EsiSource", Mock(return_value=source))
    return settings, factory, source


def test_cutover_writes_new_database_only(cutover: Cutover) -> None:
    """Successful empty responses initialize only the new history database."""
    settings, factory, source = cutover
    settings.market_history_database.write_bytes(b"legacy stays unchanged")
    result = CliRunner().invoke(
        app,
        ["fetch", "market-history", "--region-id", "1", "--type-id", "34", "--quiet"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    assert result.output == ""
    assert source.requests == [{34}]
    assert settings.market_history_new_database.is_file()
    assert settings.market_history_database.read_bytes() == b"legacy stays unchanged"
    factory.assert_awaited_once()


@pytest.mark.parametrize("quiet", [True, False])
def test_update_failure_is_visible(cutover: Cutover, *, quiet: bool) -> None:
    """ESI failures remain visible, including in quiet mode."""
    settings, _factory, source = cutover
    source.outcomes = [failure()]
    result = CliRunner().invoke(
        app,
        [
            "fetch",
            "market-history",
            "--region-id",
            "1",
            "--type-id",
            "34",
            *(["--quiet"] if quiet else []),
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1, result.output
    assert "Type not found" in " ".join(result.output.split())
    assert "Error: \n" not in result.output


@pytest.mark.parametrize("region,type_id", [("99", "34"), ("1", "99")])
def test_invalid_ids_fail_before_network(
    cutover: Cutover, region: str, type_id: str
) -> None:
    """Invalid user IDs are parameter errors without acquiring Eve Link."""
    settings, factory, _source = cutover
    result = CliRunner().invoke(
        app,
        ["fetch", "market-history", "--region-id", region, "--type-id", type_id],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 2, result.output
    factory.assert_not_awaited()
    assert not settings.market_history_new_database.exists()


@pytest.mark.parametrize(
    "option", ["--legacy-static", "--workers", "--failure-limit", "-s"]
)
def test_removed_options_are_rejected(option: str) -> None:
    """Removed acquisition controls do not silently retain their old meaning."""
    result = CliRunner().invoke(
        app, ["fetch", "market-history", "--region-id", "1", "--type-id", "34", option]
    )
    assert result.exit_code == 2
    assert "No such option" in result.output


@pytest.mark.parametrize("kind", ["plain", "grouped", "observer-group"])
def test_secondary_reporting_errors_are_visible(
    cutover: Cutover,
    monkeypatch: pytest.MonkeyPatch,
    *,
    kind: str,
) -> None:
    """Operation errors retain observer diagnostics and grouped child errors."""
    from pfmsoft.eve_argus.cli.fetch import market_history as command
    from pfmsoft.eve_argus.esi_source.errors import EsiSourceError, ObserverError

    error = EsiSourceError("source unavailable")
    error.add_note("observer also failed")
    failure_error: Exception = error
    if kind != "plain":
        group = ExceptionGroup("job failed", [error])
        failure_error = group
        if kind == "observer-group":
            failure_error = ObserverError(group)
            failure_error.__cause__ = group
    monkeypatch.setattr(
        command, "_fetch_market_history", AsyncMock(side_effect=failure_error)
    )
    settings, _factory, _source = cutover
    result = CliRunner().invoke(
        app,
        ["fetch", "market-history", "--region-id", "1", "--type-id", "34", "--quiet"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "source unavailable" in result.output
    assert "observer also failed" in result.output
