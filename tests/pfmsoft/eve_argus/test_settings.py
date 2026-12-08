"""Tests for application settings."""

from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import main_typer
from pfmsoft.eve_argus.settings import (
    TOML_SETTINGS_FILE,
    EveArgusTomlSettings,
    RateLimitSettings,
    get_settings,
)


def test_rate_limit_settings_accepts_positive_finite_values() -> None:
    """Positive finite rate-limit values should be accepted."""
    settings = RateLimitSettings(max_rate=1.5, time_period=2.0)

    assert settings.max_rate == 1.5
    assert settings.time_period == 2.0


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("max_rate", 0),
        ("max_rate", -1),
        ("max_rate", float("nan")),
        ("max_rate", float("inf")),
        ("time_period", 0),
        ("time_period", -1),
        ("time_period", float("nan")),
        ("time_period", float("inf")),
    ),
)
def test_rate_limit_settings_rejects_non_positive_or_non_finite_values(
    field: str, value: float
) -> None:
    """Non-positive and non-finite rate-limit values should be rejected."""
    with pytest.raises(ValidationError):
        RateLimitSettings(**{field: value})


def test_rate_limit_settings_rejects_extra_fields() -> None:
    """Unknown rate-limit fields should be rejected rather than ignored."""
    with pytest.raises(ValidationError):
        RateLimitSettings(maxrate=7.0)


def test_toml_settings_rejects_extra_fields() -> None:
    """Unknown top-level TOML fields should be rejected rather than ignored."""
    with pytest.raises(ValidationError):
        EveArgusTomlSettings(rate_limit=RateLimitSettings(), retries=3)


def test_toml_settings_defaults_missing_rate_limit_table() -> None:
    """A missing rate-limit table should use its field defaults."""
    settings = EveArgusTomlSettings.model_validate({})

    assert settings.rate_limit == RateLimitSettings()


def test_toml_settings_defaults_missing_rate_limit_field() -> None:
    """A missing rate-limit field should use its field default."""
    settings = EveArgusTomlSettings.model_validate({"rate_limit": {"max_rate": 7.5}})

    assert settings.rate_limit.max_rate == 7.5
    assert settings.rate_limit.time_period == 1.0


def test_get_settings_rejects_toml_directory(tmp_path) -> None:
    """A directory at the TOML configuration path should raise an error."""
    (tmp_path / TOML_SETTINGS_FILE).mkdir()

    with pytest.raises(ValueError, match="is not a file"):
        get_settings(tmp_path)


def test_settings_does_not_create_legacy_static_store(tmp_path: Path) -> None:
    """Fresh installations use the release database, not a build-number store."""
    settings = get_settings(tmp_path)
    assert settings.application_directory == tmp_path
    assert not (tmp_path / "static-db-store").exists()
    assert "[data_sources]" not in (tmp_path / TOML_SETTINGS_FILE).read_text()


@pytest.mark.parametrize(
    "old_section", ["[data_sources]\n", "[data_sources]\nbuild_number = 1\n"]
)
def test_legacy_static_config_requires_explicit_removal(
    tmp_path: Path, *, old_section: str
) -> None:
    """Do not silently reinterpret old static build configuration."""
    config = tmp_path / TOML_SETTINGS_FILE
    config.write_text(old_section, encoding="utf-8")
    old_store = tmp_path / "static-db-store"
    old_store.mkdir()
    marker = old_store / "old.sqlite"
    marker.write_bytes(b"untouched")
    with pytest.raises(ValueError, match=r"Remove the obsolete \[data_sources\]"):
        get_settings(tmp_path)
    assert config.read_text(encoding="utf-8") == old_section
    assert marker.read_bytes() == b"untouched"


def test_cli_explains_legacy_static_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLI startup reports the required configuration change without a traceback."""
    (tmp_path / TOML_SETTINGS_FILE).write_text("[data_sources]\n", encoding="utf-8")
    monkeypatch.setattr(main_typer, "get_settings", lambda: get_settings(tmp_path))
    result = CliRunner().invoke(main_typer.app, ["version"])
    assert result.exit_code == 1
    assert "Remove the obsolete [data_sources]" in result.output
    assert "Traceback" not in result.output
