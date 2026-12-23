"""Commands for working with the Argus static data database."""

from pathlib import Path
from typing import Annotated

import typer
from pfmsoft.eve_sd.cli.output import (
    DEFAULT_INDENT,
    IndentOption,
    report_errors,
    show_download_progress,
    write_json,
)
from pfmsoft.eve_sd.cli.storage import SourceOption, release_source

from pfmsoft.eve_argus.application.static import (
    create_static,
    initialize_static,
    list_static_releases,
    reset_static,
    rollback_static,
    sync_static,
)
from pfmsoft.eve_argus.cli.helpers import get_eve_argus_settings_from_context

app = typer.Typer(
    no_args_is_help=True,
    help="Commands for working with static data sets.",
)


def _require_source(*, download: bool, source: Path | None) -> None:
    if download == (source is not None):
        raise ValueError("Choose exactly one source: --download or --from PATH.")


@app.command()
def init(
    ctx: typer.Context,
    tenant: Annotated[
        str | None,
        typer.Option("--tenant", help="Tenant; defaults to eve-sd settings."),
    ] = None,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Create an empty Argus static database without replacing an existing file."""
    if tenant is None:
        tenant = get_eve_argus_settings_from_context(
            ctx
        ).eve_link_settings.eve_sd_settings.default_tenant
    with report_errors():
        result = initialize_static(
            get_eve_argus_settings_from_context(ctx), tenant=tenant
        )
        write_json(result, indent=indent)


@app.command()
def releases(ctx: typer.Context, indent: IndentOption = DEFAULT_INDENT) -> None:
    """List retained local releases, newest first."""
    with report_errors():
        result = list_static_releases(get_eve_argus_settings_from_context(ctx))
        write_json(result, indent=indent)


@app.command()
def create(
    ctx: typer.Context,
    tenant: Annotated[
        str | None,
        typer.Option("--tenant", help="Tenant; defaults to eve-sd settings."),
    ] = None,
    download: Annotated[
        bool, typer.Option("--download", help="Download the latest release.")
    ] = False,
    source: SourceOption = None,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Create and seed the Argus static database."""
    if tenant is None:
        tenant = get_eve_argus_settings_from_context(
            ctx
        ).eve_link_settings.eve_sd_settings.default_tenant
    with report_errors():
        _require_source(download=download, source=source)
        result = create_static(
            get_eve_argus_settings_from_context(ctx),
            tenant=tenant,
            source=lambda current_tenant: release_source(
                current_tenant, directory=source
            ),
            progress=show_download_progress,
        )
        write_json(result, indent=indent)


@app.command()
def sync(
    ctx: typer.Context,
    source: SourceOption = None,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Synchronize remote latest or a complete local release."""
    with report_errors():
        result = sync_static(
            get_eve_argus_settings_from_context(ctx),
            source=lambda tenant: release_source(tenant, directory=source),
            progress=show_download_progress,
        )
        write_json(result, indent=indent)


@app.command()
def rollback(
    ctx: typer.Context,
    release: Annotated[
        str, typer.Option("--release", help="Earlier retained release to activate.")
    ],
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Activate an earlier retained release without deleting history."""
    with report_errors():
        result = rollback_static(
            get_eve_argus_settings_from_context(ctx), release=release
        )
        write_json(result, indent=indent)


@app.command()
def reset(
    ctx: typer.Context,
    download: Annotated[
        bool, typer.Option("--download", help="Download the latest release.")
    ] = False,
    source: SourceOption = None,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Replace the Argus static database from a complete release."""
    with report_errors():
        _require_source(download=download, source=source)
        result = reset_static(
            get_eve_argus_settings_from_context(ctx),
            source=lambda tenant: release_source(tenant, directory=source),
            progress=show_download_progress,
        )
        write_json(result, indent=indent)
