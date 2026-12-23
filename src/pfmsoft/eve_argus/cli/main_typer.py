"""Standalone Argus CLI initialization and embedded application settings."""

import logging
from pathlib import Path
from typing import Annotated

import typer
from pfmsoft.eve_auth_manager.settings import SETTINGS_KEY as AUTH_MANAGER_SETTINGS_KEY
from pfmsoft.eve_link.settings import SETTINGS_KEY as EVE_LINK_SETTINGS_KEY
from pfmsoft.eve_sd.settings import SETTINGS_KEY as EVE_SD_SETTINGS_KEY
from rich.console import Console

from pfmsoft.eve_argus import __app_name__, __version__
from pfmsoft.eve_argus.cli import app as main_app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings, initialize_settings
from pfmsoft.eve_argus.snippets.log_config import (
    flush_deferred_handler,
    init_deferred_handler,
    setup_logging,
)

logger = logging.getLogger(__name__)


def _show_version(value: bool) -> None:
    """Print the installed version before configuration or resource initialization."""
    if value:
        typer.echo(f"{__app_name__} v{__version__}")
        raise typer.Exit()


def default_options(
    ctx: typer.Context,
    application_directory: Annotated[
        Path | None,
        typer.Option(
            "--application-directory",
            file_okay=False,
            help="Application data and configuration directory.",
        ),
    ] = None,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            help="Show the application version and exit",
            is_eager=True,
            callback=_show_version,
        ),
    ] = False,
) -> None:
    """Initialize settings and logging for standalone CLI execution.

    The host supplies one coherent Argus, eve-link, eve-sd, and eve-auth
    settings tree to reusable command apps.
    """
    if ctx.invoked_subcommand == "version":
        return
    init_deferred_handler()
    try:
        settings = initialize_settings(get_settings(application_directory))
    except (OSError, ValueError) as error:
        logger.error("Failed to load settings: %s", error)
        Console(stderr=True).print(f"Error: {error}", markup=False)
        raise typer.Exit(code=1) from error

    setup_logging(log_dir=settings.logging_directory, log_level=settings.log_level)
    flush_deferred_handler()
    ctx.obj = {
        SETTINGS_KEY: settings,
        EVE_LINK_SETTINGS_KEY: settings.eve_link_settings,
        EVE_SD_SETTINGS_KEY: settings.eve_link_settings.eve_sd_settings,
        AUTH_MANAGER_SETTINGS_KEY: settings.eve_link_settings.eve_auth_settings,
    }
    logger.info("Starting %s v%s", __app_name__, __version__)


app = typer.Typer(
    name="eve-argus",
    help="Collate EVE data using the pfmsoft family of apps.",
    callback=default_options,
    no_args_is_help=True,
)


@app.command()
def version() -> None:
    """Display the application version and exit."""
    typer.echo(f"{__app_name__} v{__version__}")


app.add_typer(main_app)
