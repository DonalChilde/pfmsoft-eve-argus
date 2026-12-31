"""Native-only static lifecycle commands and source selection."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings


@pytest.mark.parametrize("command", ["create", "sync", "releases", "rollback", "reset"])
def test_legacy_lifecycle_commands_are_removed(command: str) -> None:
    """Legacy Eve-SD database commands have no compatibility redirects."""
    result = CliRunner().invoke(app, ["static", command])
    assert result.exit_code == 2
    assert "No such command" in result.output


@pytest.mark.parametrize("command", ["init", "import", "check-schema"])
def test_native_lifecycle_help_has_no_legacy_source_options(command: str) -> None:
    """Native maintenance never advertises a legacy database source."""
    result = CliRunner().invoke(app, ["static", command, "--help"])
    assert result.exit_code == 0
    assert "--legacy-static" not in result.output
    assert "--argus-static" not in result.output
    assert "--from" not in result.output
    assert "--release" not in result.output


@pytest.mark.parametrize("command", ["import", "check-schema"])
def test_remote_source_requires_explicit_download(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    """Missing download consent never falls back to a legacy file or network."""
    from pfmsoft.eve_argus.cli import static

    download = Mock(side_effect=AssertionError("network used"))
    monkeypatch.setattr(static, "download_release_source", download)
    settings = get_settings(tmp_path)
    result = CliRunner().invoke(
        app,
        ["static", command, *(["--offline"] if command == "import" else [])],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "--download" in result.output
    download.assert_not_called()
    assert not (tmp_path / "static").exists()
