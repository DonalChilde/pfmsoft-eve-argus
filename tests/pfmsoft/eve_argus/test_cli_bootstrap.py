"""Fresh-start CLI bootstrap and embedded static-data operations."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from pfmsoft.eve_sd import SdeDatabase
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


def test_embedded_static_database_uses_child_settings(
    tmp_path: Path, runner: CliRunner
) -> None:
    """The embedded CLI creates only the database selected by eve-link's child."""
    result = runner.invoke(
        main_typer.app,
        ["--application-directory", str(tmp_path), "util", "eve-sd", "db", "init"],
    )
    assert result.exit_code == 0, result.output
    settings = get_settings(tmp_path)
    path = settings.eve_link_settings.eve_sd_settings.sde_database_file
    assert json.loads(result.stdout)["database"] == str(path)
    assert not (tmp_path / "eve-static-db.sqlite").exists()
    with SdeDatabase.open(path) as database:
        assert database.tenant == "tranquility"


def test_embedded_model_export_from_stored_schema(
    tmp_path: Path, runner: CliRunner
) -> None:
    """Import a controlled release and export usable msgspec source via Argus."""
    release = "20260101T000000Z"
    source = tmp_path / release
    (source / "data").mkdir(parents=True)
    (source / "schemas").mkdir()
    record = {"typeID": 34, "published": True}
    (source / "data" / "types.jsonl").write_text(json.dumps(record) + "\n")
    (source / "schemas" / "types.schema.json").write_text(
        json.dumps(
            {
                "type": "object",
                "x-sde-key": "typeID",
                "properties": {
                    "typeID": {"type": "integer"},
                    "published": {"type": "boolean"},
                },
                "required": ["typeID", "published"],
                "additionalProperties": False,
            }
        )
    )
    (source / f"{release}-manifest.json").write_text(
        json.dumps(
            {
                "release": release,
                "buildNumber": 1,
                "releaseDate": "2026-01-01T00:00:00Z",
                "tables": {
                    "types": {
                        "version": release,
                        "jsonl": {
                            "url": "https://example.invalid/types.jsonl",
                            "recordSchemaUrl": "https://example.invalid/types.schema.json",
                        },
                    }
                },
            }
        )
    )
    directory = tmp_path / "argus"
    prefix = ["--application-directory", str(directory), "util", "eve-sd", "db"]
    created = runner.invoke(main_typer.app, [*prefix, "create", "--from", str(source)])
    assert created.exit_code == 0, created.output
    output = tmp_path / "generated"
    exported = runner.invoke(
        main_typer.app,
        [*prefix, "models", "--to", str(output), "--format", "msgspec", "--exercise"],
    )
    assert exported.exit_code == 0, exported.output
    assert (output / "eve_sde_msgspec" / "models.py").is_file()
    report = json.loads((output / "model-exercise.json").read_text())
    assert report["release_id"] == release


def test_invalid_config_is_reported_without_initializing(
    tmp_path: Path, runner: CliRunner
) -> None:
    """Reject an invalid existing config rather than creating child resources."""
    (tmp_path / "config.toml").write_text('log_level = "INVALID"\n')
    result = runner.invoke(
        main_typer.app,
        ["--application-directory", str(tmp_path), "util", "eve-sd", "db", "init"],
    )
    assert result.exit_code == 1
    assert "Error:" in result.stderr
    assert not (tmp_path / "eve_link").exists()
