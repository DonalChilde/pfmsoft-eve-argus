"""Commands for working with the Argus static data database."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import msgspec
import typer

from pfmsoft.eve_argus.cli.helpers import get_eve_argus_settings_from_context
from pfmsoft.eve_argus.static import (
    SUPPORTED_DATASETS,
    SUPPORTED_SDE_BUILD_NUMBER,
    SUPPORTED_SDE_RELEASE_ID,
    SourceProgress,
    active_generation,
    check_active_schema,
    check_source_schema,
    download_release_source,
    import_from_source,
    import_report,
    import_report_summary,
    initialize_storage,
    list_generations,
    list_import_report_summaries,
    list_import_reports,
    open_static_snapshot,
    prune_generation,
    recover_imports,
    select_release,
    validate_generation,
)

app = typer.Typer(
    no_args_is_help=True,
    help="Manage Argus-owned static generations.",
)

IndentOption = Annotated[
    int,
    typer.Option(
        "--indent",
        help="JSON indentation; 0 for one line, negative for compact output.",
    ),
]
DEFAULT_INDENT = 2
OfflineOption = Annotated[
    bool,
    typer.Option(
        "--offline",
        help="Confirm all database users are stopped; restart applications afterwards.",
    ),
]
_STATIC_ERRORS = (
    OSError,
    sqlite3.Error,
    ValueError,
    LookupError,
    RuntimeError,
    OverflowError,
)


@contextmanager
def report_errors() -> Generator[None]:
    """Report expected static lifecycle failures as CLI errors."""
    try:
        yield
    except _STATIC_ERRORS as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=1) from error


def show_download_progress(progress: SourceProgress) -> None:
    """Show the number of completed download assets on stderr."""
    typer.echo(
        f"[{progress.completed}/{progress.total}] {progress.dataset} ({progress.asset_type})",
        err=True,
    )


def write_json(value: object, *, indent: int) -> None:
    """Render a result as JSON on stdout."""
    encoded = msgspec.json.encode(value, enc_hook=_encode_path)
    if indent >= 0:
        encoded = msgspec.json.format(encoded, indent=indent)
    typer.echo(encoded.decode("utf-8"))


def _encode_path(value: object) -> str:
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"Unsupported static CLI output type: {type(value).__name__}")


def _require_download(download: bool) -> None:
    if not download:
        raise ValueError("Pass --download to use the official release manifest.")


@app.command()
def init(
    ctx: typer.Context,
    offline: OfflineOption = False,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Initialize an empty Argus catalog offline; restart applications afterwards."""
    with report_errors():
        _require_offline(offline)
        result = {
            "catalog": initialize_storage(get_eve_argus_settings_from_context(ctx))
        }
        write_json(result, indent=indent)


def _require_offline(offline: bool) -> None:
    if not offline:
        raise ValueError(
            "Stop all applications using these databases, then pass --offline. "
            "Restart applications after maintenance."
        )
    typer.echo(
        "Offline maintenance: database users must be stopped. Restart applications afterwards.",
        err=True,
    )


@app.command("import")
def import_static(
    ctx: typer.Context,
    download: Annotated[
        bool,
        typer.Option(
            "--download",
            help="Download required schemas and datasets from the latest release.",
        ),
    ] = False,
    offline: OfflineOption = False,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Import and activate an Argus-owned generation offline; restart afterwards.

    Retain older generations and complete import reports. Supported report,
    export and fetch commands read this generation by default.
    Requires --download. The configured tenant selects the official release
    manifest. Unsupported schemas leave the current generation usable.
    """
    with report_errors():
        _require_offline(offline)
        _require_download(download)
        settings = get_eve_argus_settings_from_context(ctx)
        tenant = settings.eve_link_settings.eve_sd_settings.default_tenant
        selected = download_release_source(
            tenant=tenant, progress=show_download_progress
        )
        result = import_from_source(settings, source=selected)
        write_json(result, indent=indent)


@app.command()
def generations(ctx: typer.Context, indent: IndentOption = DEFAULT_INDENT) -> None:
    """List retained Argus-owned generations without initializing a catalog."""
    with report_errors():
        write_json(
            list_generations(get_eve_argus_settings_from_context(ctx)), indent=indent
        )


@app.command()
def state(ctx: typer.Context, indent: IndentOption = DEFAULT_INDENT) -> None:
    """Inspect the active Argus-owned generation without changing storage."""
    with report_errors():
        write_json(
            active_generation(get_eve_argus_settings_from_context(ctx)), indent=indent
        )


@app.command("import-reports")
def import_reports(
    ctx: typer.Context,
    import_id: Annotated[
        str | None,
        typer.Option("--import-id", help="Inspect one attempt, including fallbacks."),
    ] = None,
    summary: Annotated[
        bool,
        typer.Option(
            "--summary", help="Show grouped counts without individual fallbacks."
        ),
    ] = False,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Inspect persisted Argus import attempts and their localization diagnostics."""
    with report_errors():
        settings = get_eve_argus_settings_from_context(ctx)
        if summary:
            result = (
                list_import_report_summaries(settings)
                if import_id is None
                else import_report_summary(settings, import_id=import_id)
            )
        else:
            result = (
                list_import_reports(settings)
                if import_id is None
                else import_report(settings, import_id=import_id)
            )
        write_json(result, indent=indent)


@app.command()
def activate(
    ctx: typer.Context,
    generation: Annotated[
        str,
        typer.Option(
            "--generation", help="Verified retained Argus generation to select."
        ),
    ],
    offline: OfflineOption = False,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Select or roll back an Argus-owned generation offline; restart afterwards."""
    with report_errors():
        _require_offline(offline)
        select_release(
            get_eve_argus_settings_from_context(ctx), generation_id=generation
        )
        write_json({"generation_id": generation}, indent=indent)


@app.command()
def recover(
    ctx: typer.Context,
    offline: OfflineOption = False,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Mark interrupted imports failed and list retained artifacts; remove nothing."""
    with report_errors():
        _require_offline(offline)
        write_json(
            recover_imports(get_eve_argus_settings_from_context(ctx)), indent=indent
        )


@app.command()
def prune(
    ctx: typer.Context,
    generation: Annotated[
        str, typer.Option("--generation", help="Inactive generation to remove.")
    ],
    offline: OfflineOption = False,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Remove one inactive Argus generation offline; preserve import reports."""
    with report_errors():
        _require_offline(offline)
        write_json(
            prune_generation(
                get_eve_argus_settings_from_context(ctx), generation_id=generation
            ),
            indent=indent,
        )


@app.command()
def validate(
    ctx: typer.Context,
    generation: Annotated[
        str, typer.Option("--generation", help="Retained Argus generation to validate.")
    ],
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Check a retained Argus generation without switching or changing it."""
    with report_errors():
        write_json(
            validate_generation(
                get_eve_argus_settings_from_context(ctx), generation_id=generation
            ),
            indent=indent,
        )


@app.command()
def supported(indent: IndentOption = DEFAULT_INDENT) -> None:
    """Show packaged release/build support without opening any database."""
    write_json(
        {
            "release_id": SUPPORTED_SDE_RELEASE_ID,
            "build_number": SUPPORTED_SDE_BUILD_NUMBER,
            "datasets": SUPPORTED_DATASETS,
        },
        indent=indent,
    )


@app.command("check-schema")
def check_schema(
    ctx: typer.Context,
    download: Annotated[
        bool,
        typer.Option(
            "--download",
            help="Check all required schemas from the latest remote release.",
        ),
    ] = False,
    against_active: Annotated[
        bool,
        typer.Option(
            "--against-active",
            help="Also compare all candidate schemas with the active generation.",
        ),
    ] = False,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Check a pinned source's schemas without importing or initializing Argus storage.

    Requires --download. Check all required schemas from the official release
    manifest without downloading datasets.
    Output an advisory JSON report; exit nonzero for a confirmed difference.
    With --against-active, return baseline and active results in separate JSON
    objects. Active differences do not by themselves prevent import. Import
    still compares its actual source with the baseline before publication.
    """
    with report_errors():
        _require_download(download)
        settings = get_eve_argus_settings_from_context(ctx)
        tenant = settings.eve_link_settings.eve_sd_settings.default_tenant
        source_context = download_release_source(tenant=tenant)
        with source_context as selected:
            report = check_source_schema(selected, use_changelog=False)
            if against_active:
                with open_static_snapshot(settings) as snapshot:
                    active_comparison = check_active_schema(selected, snapshot=snapshot)
                    result = {
                        "baseline": report,
                        "active": {
                            "generation_id": snapshot.generation_id,
                            "release_id": snapshot.release_id,
                            "comparison": active_comparison,
                        },
                    }
            else:
                active_comparison = None
                result = report
        write_json(result, indent=indent)
    if (
        not report.complete
        or not report.comparison.compatible
        or (active_comparison is not None and not active_comparison.compatible)
    ):
        raise typer.Exit(code=1)
