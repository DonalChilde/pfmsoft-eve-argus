"""Tests for application settings."""

from pathlib import Path

import msgspec
import pytest

from pfmsoft.eve_argus.settings import (
    APPLICATION_DIRECTORY_ENV,
    CONFIG_FILENAME,
    get_settings,
    initialize_settings,
)


def test_settings_resolution_has_no_filesystem_side_effects(tmp_path: Path) -> None:
    """Resolve parent and child settings without initializing their directories."""
    directory = tmp_path / "argus"
    settings = get_settings(directory)
    assert not directory.exists()
    assert settings.eve_link_settings.application_directory == directory / "eve_link"
    assert settings.eve_link_settings.eve_sd_settings.sde_database_file == (
        directory / "eve_link" / "eve_sd" / "sde_db.sqlite"
    )


@pytest.mark.parametrize(
    "source", ["argument", "environment", "dev", "dotenv", "default"]
)
def test_application_directory_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    """Explicit values override process, dev dotenv, dotenv, and platform values."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(APPLICATION_DIRECTORY_ENV, raising=False)
    monkeypatch.setattr(
        "pfmsoft.eve_argus.settings.get_app_dir", lambda _: str(tmp_path / "default")
    )
    if source in {"argument", "environment", "dev", "dotenv"}:
        (tmp_path / ".env").write_text(
            f"{APPLICATION_DIRECTORY_ENV}={tmp_path / 'dotenv'}\n"
        )
    if source in {"argument", "environment", "dev"}:
        (tmp_path / ".env.dev").write_text(
            f"{APPLICATION_DIRECTORY_ENV}={tmp_path / 'dev'}\n"
        )
    if source in {"argument", "environment"}:
        monkeypatch.setenv(APPLICATION_DIRECTORY_ENV, str(tmp_path / "environment"))
    settings = get_settings(tmp_path / "argument" if source == "argument" else None)
    assert settings.application_directory == tmp_path / source


@pytest.mark.parametrize(
    "content",
    [
        'log_level = "INVALID"\n',
        "unknown = 1\n",
        "[default_ids]\ncharacter_id = true\n",
    ],
)
def test_invalid_configuration_is_not_replaced(tmp_path: Path, content: str) -> None:
    """Reject unknown keys and invalid types without altering user configuration."""
    config = tmp_path / CONFIG_FILENAME
    config.write_text(content)
    with pytest.raises(msgspec.ValidationError):
        get_settings(tmp_path)
    assert config.read_text() == content


def test_initialize_preserves_config_and_initializes_children(tmp_path: Path) -> None:
    """Initialize configuration and logs but leave data databases unopened."""
    content = 'log_level = "WARNING"\n[default_ids]\ncredential_name = "industry"\n'
    (tmp_path / CONFIG_FILENAME).write_text(content)
    settings = initialize_settings(get_settings(tmp_path))
    assert (tmp_path / CONFIG_FILENAME).read_text() == content
    assert settings.log_level == "WARNING"
    assert settings.credential_name == "industry"
    for directory in (
        tmp_path,
        settings.eve_link_settings.application_directory,
        settings.eve_link_settings.eve_sd_settings.application_directory,
        settings.eve_link_settings.eve_auth_settings.application_directory,
    ):
        assert (directory / CONFIG_FILENAME).is_file()
        assert (directory / "logs").is_dir()
    assert not settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()
    assert not settings.argus_dynamic_database.exists()


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_environment_directory_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """Empty explicit bootstrap values do not silently select another directory."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(APPLICATION_DIRECTORY_ENV, value)
    with pytest.raises(ValueError, match="empty"):
        get_settings()
