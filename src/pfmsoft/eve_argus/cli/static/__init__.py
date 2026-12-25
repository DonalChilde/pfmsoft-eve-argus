"""Commands for working with the Argus static data database."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import msgspec
import typer
from pfmsoft.eve_sd import SdeClient
from pfmsoft.eve_sd.errors import SdeError
from pfmsoft.eve_sd.models import DownloadProgress

from pfmsoft.eve_argus.cli.helpers import get_eve_argus_settings_from_context
from pfmsoft.eve_argus.static import (
    SUPPORTED_DATASETS,
    SUPPORTED_SDE_BUILD_NUMBER,
    SUPPORTED_SDE_RELEASE_ID,
    ImportedRelease,
    active_generation,
    check_active_schema,
    check_source_schema,
    import_release,
    import_report,
    import_report_summary,
    initialize_storage,
    list_generations,
    list_import_report_summaries,
    list_import_reports,
    open_release_source,
    open_static_snapshot,
    prune_generation,
    recover_imports,
    select_release,
    temporary_release_source,
    validate_generation,
)

app = typer.Typer(
    no_args_is_help=True,
    help="Manage legacy Eve-SD data and Argus-owned static generations.",
)

IndentOption = Annotated[
    int,
    typer.Option(
        "--indent",
        help="JSON indentation; 0 for one line, negative for compact output.",
    ),
]
SourceOption = Annotated[
    Path | None,
    typer.Option(
        "--from", file_okay=False, help="Previously downloaded release directory."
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
SourceDatabaseOption = Annotated[
    Path | None,
    typer.Option(
        "--from",
        dir_okay=False,
        exists=True,
        help="Existing Eve-SD database; defaults to the embedded source database.",
    ),
]
SourceReleaseOption = Annotated[
    str | None,
    typer.Option("--release", help="Retained source release; defaults to current."),
]
_STATIC_ERRORS = (
    SdeError,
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


def show_download_progress(progress: DownloadProgress) -> None:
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


@contextmanager
def release_source(
    tenant: str, *, directory: Path | None
) -> Generator[Path | SdeClient]:
    """Provide a local release or an owned download client."""
    if directory is not None:
        typer.echo(
            "Warning: The download's tenant cannot be verified. "
            f"Ensure it matches the target tenant {tenant!r}.",
            err=True,
        )
        yield directory
    else:
        with SdeClient(tenant=tenant) as client:
            yield client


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
    argus_static: Annotated[
        bool,
        typer.Option("--argus-static", help="Initialize an empty Argus-owned catalog."),
    ] = False,
    offline: OfflineOption = False,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Initialize a legacy database or an Argus-owned catalog without replacement."""
    with report_errors():
        if argus_static:
            if tenant is not None:
                raise ValueError(
                    "--tenant applies only to legacy init; configure the application "
                    "tenant before importing an Argus generation."
                )
            _require_offline(offline)
            result = {
                "catalog": initialize_storage(get_eve_argus_settings_from_context(ctx))
            }
        else:
            if offline:
                raise ValueError("--offline requires --argus-static for init.")
            from pfmsoft.eve_argus.application.static import initialize_static

            settings = get_eve_argus_settings_from_context(ctx)
            if tenant is None:
                tenant = settings.eve_link_settings.eve_sd_settings.default_tenant
            result = initialize_static(settings, tenant=tenant)
        write_json(result, indent=indent)


@app.command()
def releases(ctx: typer.Context, indent: IndentOption = DEFAULT_INDENT) -> None:
    """List legacy Eve-SD releases, newest first.

    This opens legacy lifecycle coordination and can initialize dynamic data.
    For Argus-owned generations, use `static generations` instead.
    """
    with report_errors():
        from pfmsoft.eve_argus.application.static import list_static_releases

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
    """Create and seed the legacy Eve-SD database and rebuild its cache.

    To create an Argus-owned generation, use `static import` with an existing
    Eve-SD source database instead.
    """
    if tenant is None:
        tenant = get_eve_argus_settings_from_context(
            ctx
        ).eve_link_settings.eve_sd_settings.default_tenant
    with report_errors():
        _require_source(download=download, source=source)
        from pfmsoft.eve_argus.application.static import create_static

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
    """Synchronize the legacy Eve-SD database and rebuild its cache.

    This does not update Argus-owned generations. Use `static import` with an
    existing updated Eve-SD source to create a new generation.
    """
    with report_errors():
        from pfmsoft.eve_argus.application.static import sync_static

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
    """Activate a retained legacy Eve-SD release and rebuild its cache.

    This does not change Argus-owned generations. Use `static activate` for
    those generations instead.
    """
    with report_errors():
        from pfmsoft.eve_argus.application.static import rollback_static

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
    """Replace the legacy Eve-SD database from a complete release.

    This replaces the legacy database and rebuilds its cache; it does not
    replace Argus-owned generations. Use `static import` to add a generation.
    """
    with report_errors():
        _require_source(download=download, source=source)
        from pfmsoft.eve_argus.application.static import reset_static

        result = reset_static(
            get_eve_argus_settings_from_context(ctx),
            source=lambda tenant: release_source(tenant, directory=source),
            progress=show_download_progress,
        )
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
    source: SourceDatabaseOption = None,
    release: SourceReleaseOption = None,
    download: Annotated[
        bool,
        typer.Option(
            "--download",
            help="Download the latest release to a temporary source database.",
        ),
    ] = False,
    offline: OfflineOption = False,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Import and activate an Argus-owned generation offline; restart afterwards.

    Retain older generations and complete import reports. Supported report,
    export and fetch commands read this generation with --argus-static.
    Without that option, they still use the legacy source by default.
    --download uses the configured tenant and never changes the legacy source.
    """
    with report_errors():
        _require_offline(offline)
        if download and (source is not None or release is not None):
            raise ValueError("--download cannot be combined with --from or --release.")
        settings = get_eve_argus_settings_from_context(ctx)
        if download:
            tenant = settings.eve_link_settings.eve_sd_settings.default_tenant
            result: ImportedRelease | None = None
            import_error: Exception | None = None
            try:
                with (
                    release_source(tenant, directory=None) as downloaded,
                    temporary_release_source(
                        tenant=tenant,
                        source=downloaded,
                        progress=show_download_progress,
                    ) as selected,
                ):
                    try:
                        result = import_release(settings, source=selected)
                    except _STATIC_ERRORS as error:
                        import_error = error
                        raise
            except _STATIC_ERRORS as error:
                if result is not None:
                    raise RuntimeError(
                        f"Generation {result.generation_id} is active, but source "
                        f"cleanup failed: {error}"
                    ) from error
                if import_error is not None and error is not import_error:
                    raise RuntimeError(
                        f"Static import failed: {import_error}. "
                        f"Source cleanup also failed: {error}"
                    ) from error
                raise
            if result is None:
                if import_error is not None:
                    raise import_error
                raise RuntimeError("The source closed before importing a generation.")
        else:
            database = (
                settings.eve_link_settings.eve_sd_settings.sde_database_file
                if source is None
                else source
            )
            with open_release_source(database, release=release) as selected:
                result = import_release(settings, source=selected)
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
    source: SourceDatabaseOption = None,
    release: SourceReleaseOption = None,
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

    Scan the official changelog first. Compare all supported schemas when its
    coverage is missing or incomplete, or when the candidate is older.
    Output an advisory JSON report; exit nonzero for a confirmed difference.
    With --against-active, return baseline and active results in separate JSON
    objects. Active differences do not by themselves prevent import. Import
    still compares its actual source with the baseline before publication.
    """
    with report_errors():
        settings = get_eve_argus_settings_from_context(ctx)
        database = (
            settings.eve_link_settings.eve_sd_settings.sde_database_file
            if source is None
            else source
        )
        with open_release_source(database, release=release) as selected:
            report = check_source_schema(selected)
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
