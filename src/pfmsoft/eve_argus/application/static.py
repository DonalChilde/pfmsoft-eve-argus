"""Coordinated static release and derived market-group operations."""

import os
import sqlite3
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from pfmsoft.eve_sd import SdeClient, SdeDatabase
from pfmsoft.eve_sd.errors import SdeError
from pfmsoft.eve_sd.models import (
    ImportSummary,
    ReleaseSummary,
    RollbackResult,
)

from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.derived_market_groups import rebuild_market_groups
from pfmsoft.eve_argus.static.market_group_cache import (
    MarketGroupCache,
    open_market_group_cache,
)
from pfmsoft.eve_argus.static.release_source import SourceProgress
from pfmsoft.eve_argus.static.snapshot import locked_dynamic_database
from pfmsoft.eve_argus.static.source import _legacy_progress_callback

type SourceFactory = Callable[[str], AbstractContextManager[Path | SdeClient]]
type ProgressCallback = Callable[[SourceProgress], None]


@dataclass(slots=True, kw_only=True, frozen=True)
class StaticDatabaseInfo:
    """Initialized static database identity."""

    database: str
    tenant: str


@dataclass(slots=True, kw_only=True, frozen=True)
class StaticReleaseInfo(StaticDatabaseInfo):
    """Static database identity and the release activated by an operation."""

    release_id: str


@dataclass(slots=True)
class _Change:
    connection: sqlite3.Connection
    cache: MarketGroupCache
    published_release: str | None = None


def _database_path(settings: EveArgusSettings) -> Path:
    return settings.eve_link_settings.eve_sd_settings.sde_database_file


@contextmanager
def _change(settings: EveArgusSettings, *, operation: str) -> Generator[_Change]:
    state: _Change | None = None
    try:
        with (
            locked_dynamic_database(settings, initialize=True) as connection,
            open_market_group_cache(
                settings.argus_dynamic_database.parent / "cache"
            ) as cache,
        ):
            state = _Change(connection=connection, cache=cache)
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


def _check_sidecars(path: Path) -> None:
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists():
            raise ValueError(
                f"Cannot reset while database sidecar {sidecar} exists. "
                "Close all database users and try again."
            )


def initialize_static(settings: EveArgusSettings, *, tenant: str) -> StaticDatabaseInfo:
    """Create an empty static database without replacing an existing file."""
    with _change(settings, operation="init"):
        with SdeDatabase.init(_database_path(settings), tenant=tenant) as database:
            return StaticDatabaseInfo(
                database=str(database.path), tenant=database.tenant
            )


def list_static_releases(settings: EveArgusSettings) -> list[ReleaseSummary]:
    """List retained releases under the static lifecycle lock."""
    with _change(settings, operation="releases"):
        with SdeDatabase.open(_database_path(settings)) as database:
            return database.list_releases()


def create_static(
    settings: EveArgusSettings,
    *,
    tenant: str,
    source: SourceFactory,
    progress: ProgressCallback | None = None,
) -> StaticReleaseInfo:
    """Create and seed a static database, then rebuild its derived cache.

    The source factory receives the tenant and owns its returned context. Local
    source tenant identity cannot be verified. Release publication and cache
    rebuild are serialized; failures after publication identify the new release.
    """
    with _change(settings, operation="create") as change:
        with source(tenant) as selected:
            with SdeDatabase.create(
                _database_path(settings),
                tenant=tenant,
                source=selected,
                progress=_legacy_progress_callback(progress),
            ) as database:
                release_id = database.get_release().release_id
                change.published_release = release_id
                rebuild_market_groups(database, change.connection, cache=change.cache)
                return StaticReleaseInfo(
                    database=str(database.path),
                    tenant=database.tenant,
                    release_id=release_id,
                )


def sync_static(
    settings: EveArgusSettings,
    *,
    source: SourceFactory,
    progress: ProgressCallback | None = None,
) -> ImportSummary:
    """Synchronize a release and rebuild derived data under the lifecycle lock."""
    with _change(settings, operation="sync") as change:
        with SdeDatabase.open(_database_path(settings)) as database:
            with source(database.tenant) as selected:
                result = database.sync(
                    selected, progress=_legacy_progress_callback(progress)
                )
            change.published_release = result.release_id
            rebuild_market_groups(database, change.connection, cache=change.cache)
            return result


def rollback_static(settings: EveArgusSettings, *, release: str) -> RollbackResult:
    """Activate a retained release and rebuild its derived data."""
    with _change(settings, operation="rollback") as change:
        with SdeDatabase.open(_database_path(settings)) as database:
            result = database.rollback(release=release)
            change.published_release = result.current_release_id
            rebuild_market_groups(database, change.connection, cache=change.cache)
            return result


def reset_static(
    settings: EveArgusSettings,
    *,
    source: SourceFactory,
    progress: ProgressCallback | None = None,
) -> StaticReleaseInfo:
    """Stage a replacement release and atomically replace the static database.

    The source factory receives the existing tenant and owns its returned
    context. Symlink databases and active SQLite sidecars are rejected. Derived
    data is validated before replacement; failures after publication identify
    the active release.
    """
    path = _database_path(settings)
    with _change(settings, operation="reset") as change:
        if path.is_symlink():
            raise ValueError(f"Cannot reset a symbolic-link database: {path}")
        _check_sidecars(path)
        with SdeDatabase.open(path) as old_database:
            tenant = old_database.tenant
        _check_sidecars(path)
        with TemporaryDirectory(prefix=f".{path.name}.", dir=path.parent) as tmp:
            staged = Path(tmp) / path.name
            with source(tenant) as selected:
                with SdeDatabase.create(
                    staged,
                    tenant=tenant,
                    source=selected,
                    progress=_legacy_progress_callback(progress),
                ) as database:
                    release_id = database.get_release().release_id
                    rebuild_market_groups(
                        database,
                        change.connection,
                        cache=change.cache,
                        validate_unchanged=True,
                    )
            _check_sidecars(staged)
            _check_sidecars(path)
            os.replace(staged, path)
            change.published_release = release_id
        return StaticReleaseInfo(
            database=str(path), tenant=tenant, release_id=release_id
        )
