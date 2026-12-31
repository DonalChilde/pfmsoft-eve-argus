"""Fresh-start CLI bootstrap and native static-data operations."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import main_typer
from pfmsoft.eve_argus.settings import get_settings


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    """Keep logging changes out of the test process."""
    for name in ("init_deferred_handler", "setup_logging", "flush_deferred_handler"):
        monkeypatch.setattr(main_typer, name, Mock())
    return CliRunner()


@pytest.mark.parametrize("arguments", [["--help"], ["--version"], ["version"]])
def test_information_does_not_initialize(
    tmp_path: Path, runner: CliRunner, arguments: list[str]
) -> None:
    """Help and version bypass invalid config and do not create app directories."""
    directory = tmp_path / "argus"
    result = runner.invoke(
        main_typer.app, ["--application-directory", str(directory), *arguments]
    )
    assert result.exit_code == 0, result.output
    assert not directory.exists()


def test_native_static_catalog_uses_application_directory(
    tmp_path: Path, runner: CliRunner
) -> None:
    """Bootstrap creates the native catalog, not a legacy or dynamic database."""
    result = runner.invoke(
        main_typer.app,
        ["--application-directory", str(tmp_path), "static", "init", "--offline"],
    )
    assert result.exit_code == 0, result.output
    settings = get_settings(tmp_path)
    assert json.loads(result.stdout)["catalog"] == str(
        tmp_path / "static" / "catalog.sqlite"
    )
    assert not (tmp_path / "eve-static-db.sqlite").exists()
    assert not settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()
    assert not settings.argus_dynamic_database.exists()


def test_removed_static_utility_is_not_exposed(
    tmp_path: Path, runner: CliRunner
) -> None:
    """The retired direct Eve-SD utility cannot create a legacy database."""
    result = runner.invoke(
        main_typer.app,
        ["--application-directory", str(tmp_path), "util", "eve-sd", "db", "init"],
    )
    assert result.exit_code == 2
    assert "No such command" in result.output
    assert not get_settings(
        tmp_path
    ).eve_link_settings.eve_sd_settings.sde_database_file.exists()


def test_invalid_config_is_reported_without_initializing(
    tmp_path: Path, runner: CliRunner
) -> None:
    """Reject an invalid existing config rather than creating child resources."""
    (tmp_path / "config.toml").write_text('log_level = "INVALID"\n')
    result = runner.invoke(
        main_typer.app,
        ["--application-directory", str(tmp_path), "static", "init", "--offline"],
    )
    assert result.exit_code == 1
    assert "Error:" in result.stderr
    assert not (tmp_path / "eve_link").exists()
