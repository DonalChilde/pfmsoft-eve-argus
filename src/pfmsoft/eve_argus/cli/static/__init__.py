"""Commands for working with the Argus static data database."""

import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

import typer
from pfmsoft.eve_sd import SdeDatabase
from pfmsoft.eve_sd.cli.output import (
    DEFAULT_INDENT,
    IndentOption,
    report_errors,
    show_download_progress,
    write_json,
)
from pfmsoft.eve_sd.cli.storage import SourceOption, release_source
from pfmsoft.eve_sd.errors import SdeError

from pfmsoft.eve_argus.cli.helpers import get_eve_argus_settings_from_context
from pfmsoft.eve_argus.static.derived_market_groups import rebuild_market_groups
from pfmsoft.eve_argus.static.snapshot import locked_dynamic_database

app = typer.Typer(
    no_args_is_help=True,
    help="Commands for working with static data sets.",
)


def _database_path(ctx: typer.Context) -> Path:
    settings = get_eve_argus_settings_from_context(ctx)
    return settings.eve_link_settings.eve_sd_settings.sde_database_file


@dataclass(slots=True)
class _Change:
    connection: sqlite3.Connection
    published_release: str | None = None


@contextmanager
def _change(ctx: typer.Context, *, operation: str) -> Generator[_Change]:
    """Serialize release changes using the dynamic database write lock."""
    settings = get_eve_argus_settings_from_context(ctx)
    state: _Change | None = None
    try:
        with locked_dynamic_database(settings, initialize=True) as connection:
            state = _Change(connection=connection)
            yield state
    except (OSError, sqlite3.Error, SdeError, ValueError, RuntimeError) as error:
        if state is not None and state.published_release is not None:
            raise ValueError(
                f"{operation}: static database is now at release "
                f"{state.published_release}, but the operation did not complete: "
                f"{error}. Update to the latest SDE release and rebuild derived data."
            ) from error
        if isinstance(error, (sqlite3.Error, RuntimeError)):
            raise ValueError(f"{operation} failed: {error}") from error
        raise


def _require_source(*, download: bool, source: Path | None) -> None:
    if download == (source is not None):
        raise ValueError("Choose exactly one source: --download or --from PATH.")


def _check_sidecars(path: Path) -> None:
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists():
            raise ValueError(
                f"Cannot reset while database sidecar {sidecar} exists. "
                "Close all database users and try again."
            )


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
        with _change(ctx, operation="init"):
            with SdeDatabase.init(_database_path(ctx), tenant=tenant) as database:
                result = {"database": str(database.path), "tenant": database.tenant}
        write_json(result, indent=indent)


@app.command()
def releases(ctx: typer.Context, indent: IndentOption = DEFAULT_INDENT) -> None:
    """List retained local releases, newest first."""
    with report_errors():
        with _change(ctx, operation="releases"):
            with SdeDatabase.open(_database_path(ctx)) as database:
                result = database.list_releases()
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
        with _change(ctx, operation="create") as change:
            with release_source(tenant, directory=source) as selected:
                with SdeDatabase.create(
                    _database_path(ctx),
                    tenant=tenant,
                    source=selected,
                    progress=show_download_progress,
                ) as database:
                    release_id = database.get_release().release_id
                    change.published_release = release_id
                    rebuild_market_groups(database, change.connection)
                    result = {
                        "database": str(database.path),
                        "tenant": database.tenant,
                        "release_id": release_id,
                    }
        write_json(result, indent=indent)


@app.command()
def sync(
    ctx: typer.Context,
    source: SourceOption = None,
    indent: IndentOption = DEFAULT_INDENT,
) -> None:
    """Synchronize remote latest or a complete local release."""
    with report_errors():
        with _change(ctx, operation="sync") as change:
            with SdeDatabase.open(_database_path(ctx)) as database:
                with release_source(database.tenant, directory=source) as selected:
                    result = database.sync(selected, progress=show_download_progress)
                change.published_release = result.release_id
                rebuild_market_groups(database, change.connection)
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
        with _change(ctx, operation="rollback") as change:
            with SdeDatabase.open(_database_path(ctx)) as database:
                result = database.rollback(release=release)
                change.published_release = result.current_release_id
                rebuild_market_groups(database, change.connection)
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
        path = _database_path(ctx)
        with _change(ctx, operation="reset") as change:
            if path.is_symlink():
                raise ValueError(f"Cannot reset a symbolic-link database: {path}")
            _check_sidecars(path)
            with SdeDatabase.open(path) as old_database:
                tenant = old_database.tenant
            _check_sidecars(path)
            with TemporaryDirectory(prefix=f".{path.name}.", dir=path.parent) as tmp:
                staged = Path(tmp) / path.name
                with release_source(tenant, directory=source) as selected:
                    with SdeDatabase.create(
                        staged,
                        tenant=tenant,
                        source=selected,
                        progress=show_download_progress,
                    ) as database:
                        release_id = database.get_release().release_id
                        rebuild_market_groups(
                            database, change.connection, validate_unchanged=True
                        )
                _check_sidecars(staged)
                _check_sidecars(path)
                os.replace(staged, path)
                change.published_release = release_id
            result = {
                "database": str(path),
                "tenant": tenant,
                "release_id": release_id,
            }
        write_json(result, indent=indent)
