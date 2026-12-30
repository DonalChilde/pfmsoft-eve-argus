"""Resolve application configuration separately from resource initialization."""

import os
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal

import msgspec
import msgspec.toml
from dotenv import dotenv_values
from pfmsoft.eve_link import EveLinkSettings
from pfmsoft.eve_link import get_settings as get_eve_link_settings
from pfmsoft.eve_link import initialize_settings as initialize_eve_link_settings
from typer import get_app_dir

from pfmsoft.eve_argus import __app_name__, __url__, __version__
from pfmsoft.eve_argus.models.types import Language
from pfmsoft.eve_argus.snippets.toml_config import initialize_config, load_config
from pfmsoft.eve_argus.snippets.user_agent import HostIdentity, build_user_agent

ENV_PREFIX = __app_name__.replace(".", "_").replace("-", "_").upper() + "_"
SETTINGS_KEY = ENV_PREFIX + "SETTINGS"
APPLICATION_DIRECTORY_ENV = ENV_PREFIX + "APPLICATION_DIRECTORY"
CONFIG_FILENAME = "config.toml"
HOST_IDENTITY: HostIdentity = {
    "product_name": __app_name__,
    "version": __version__,
    "contact": __url__,
}
USER_AGENT = build_user_agent([HOST_IDENTITY])

type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
type PositiveId = Annotated[int, msgspec.Meta(gt=0)]
type CredentialName = Annotated[str, msgspec.Meta(min_length=1)]


class DefaultIdsConfig(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """Optional identity defaults for authenticated corporation operations."""

    character_id: PositiveId | None = None
    corporation_id: PositiveId | None = None
    credential_name: CredentialName | None = None


class ApplicationConfig(
    msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True
):
    """User-editable Argus configuration; eve-link owns its scheduler settings."""

    log_level: LogLevel = "INFO"
    language: Language = "en"
    compatibility_date: str | None = None
    default_ids: DefaultIdsConfig = msgspec.field(default_factory=DefaultIdsConfig)


@dataclass(slots=True, frozen=True, kw_only=True)
class EveArgusSettings:
    """Resolved Argus configuration and its owned eve-link settings snapshot."""

    application_directory: Path
    logging_directory: Path
    argus_dynamic_database: Path
    market_orders_database: Path
    market_history_database: Path
    market_history_new_database: Path
    eve_link_settings: EveLinkSettings
    log_level: LogLevel = "INFO"
    language: Language = "en"
    compatibility_date: str | None = None
    character_id: int | None = None
    corporation_id: int | None = None
    credential_name: str | None = None


def resolve_application_directory(
    application_directory: str | Path | None = None,
) -> Path:
    """Resolve explicit, environment, dotenv, or platform bootstrap without writes."""
    value: str | Path | None = application_directory
    if value is None:
        if APPLICATION_DIRECTORY_ENV in os.environ:
            value = os.environ[APPLICATION_DIRECTORY_ENV]
        else:
            for path in (Path(".env.dev"), Path(".env")):
                try:
                    with path.open(encoding="utf-8") as stream:
                        values = dotenv_values(stream=stream, interpolate=False)
                except FileNotFoundError:
                    continue
                if APPLICATION_DIRECTORY_ENV in values:
                    value = values[APPLICATION_DIRECTORY_ENV]
                    if value is None:
                        raise ValueError("Application directory must not be empty.")
                    break
            else:
                value = get_app_dir(__app_name__)
    if isinstance(value, str) and not value.strip():
        raise ValueError("Application directory must not be empty.")
    directory = Path(value).expanduser().resolve()
    if directory.exists() and not directory.is_dir():
        raise ValueError(f"Application directory is not a directory: {directory}")
    return directory


def get_settings(application_directory: str | Path | None = None) -> EveArgusSettings:
    """Resolve and validate Argus and child configuration without creating files."""
    directory = resolve_application_directory(application_directory)
    config_path = directory / CONFIG_FILENAME
    try:
        config = load_config(
            config_path,
            lambda raw: msgspec.convert(raw, type=ApplicationConfig, strict=True),
        )
    except FileNotFoundError:
        if config_path.is_symlink():
            raise
        config = msgspec.toml.decode(
            files("pfmsoft.eve_argus").joinpath("default_config.toml").read_bytes(),
            type=ApplicationConfig,
        )
    return EveArgusSettings(
        application_directory=directory,
        logging_directory=directory / "logs",
        argus_dynamic_database=directory / "argus-dynamic-db.sqlite",
        market_orders_database=directory / "market-orders-db.sqlite",
        market_history_database=directory / "market-history-db.sqlite",
        market_history_new_database=directory / "market-history-new-db.sqlite",
        eve_link_settings=get_eve_link_settings(directory / "eve_link"),
        log_level=config.log_level,
        language=config.language,
        compatibility_date=config.compatibility_date,
        character_id=config.default_ids.character_id,
        corporation_id=config.default_ids.corporation_id,
        credential_name=config.default_ids.credential_name,
    )


def initialize_settings(settings: EveArgusSettings) -> EveArgusSettings:
    """Create missing configuration and logs, initialize children, and reload.

    Existing config is preserved. This does not open Argus, auth, or static
    databases; callers own those resources separately.
    """
    content = (
        files("pfmsoft.eve_argus")
        .joinpath("default_config.toml")
        .read_text(encoding="utf-8")
    )
    msgspec.toml.decode(content, type=ApplicationConfig)
    settings.application_directory.mkdir(parents=True, exist_ok=True)
    initialize_config(settings.application_directory / CONFIG_FILENAME, content)
    resolved = get_settings(settings.application_directory)
    resolved.logging_directory.mkdir(parents=True, exist_ok=True)
    initialize_eve_link_settings(resolved.eve_link_settings)
    return get_settings(settings.application_directory)
