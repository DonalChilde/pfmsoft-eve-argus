"""Persistent import reports and explicitly requested offline release switches."""

import fcntl
import os
import sqlite3
import stat
from collections import Counter
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.database import create_database, open_database
from pfmsoft.eve_argus.static.models import (
    TranslationFallback,
    TranslationFallbackCount,
)
from pfmsoft.eve_argus.static.settings import StaticSettings, validate_tenant
from pfmsoft.eve_argus.static.validation import (
    _validate_supported_schemas,
    validate_generation,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportReport:
    """Stored outcome, row counts and localization diagnostics for one attempt."""

    import_id: str
    status: str
    generation_id: str | None
    source_release_id: str | None
    dataset_counts: dict[str, int]
    fallbacks: tuple[TranslationFallback, ...]
    error_message: str | None
    retired_generation_id: str | None = None
    fallback_counts: tuple[TranslationFallbackCount, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportReportSummary:
    """Stored attempt and grouped diagnostics without individual fallback rows."""

    import_id: str
    status: str
    generation_id: str | None
    source_release_id: str | None
    dataset_counts: dict[str, int]
    fallback_counts: tuple[TranslationFallbackCount, ...]
    error_message: str | None
    retired_generation_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportedRelease:
    """A completed immutable database generation."""

    generation_id: str
    import_id: str
    source_release_id: str
    source_hash: str
    database: Path


@dataclass(frozen=True, slots=True, kw_only=True)
class RetainedGeneration:
    """Catalog identity and location of one retained Argus release database."""

    generation_id: str
    release_id: str
    build_number: int
    tenant: str
    database: Path
    source_content_hash: str
    imported_at: str
    is_active: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class RecoveryReport:
    """Interrupted attempts and retained filesystem entries needing inspection."""

    interrupted_import_ids: tuple[str, ...]
    staging_entries: tuple[Path, ...]
    unregistered_entries: tuple[Path, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class PrunedGeneration:
    """The identity of a removed inactive release file."""

    generation_id: str
    release_id: str


def list_generations(settings: EveArgusSettings) -> tuple[RetainedGeneration, ...]:
    """Read retained generations, newest first, without initializing storage."""
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog) as catalog:
        return tuple(
            RetainedGeneration(
                generation_id=row["generation_id"],
                release_id=row["release_id"],
                build_number=row["build_number"],
                tenant=row["tenant"],
                database=paths.releases / row["database_path"],
                source_content_hash=row["source_content_hash"],
                imported_at=row["imported_at"],
                is_active=bool(row["is_active"]),
            )
            for row in catalog.execute(
                "SELECT r.*, a.generation_id IS NOT NULL AS is_active FROM releases r "
                "LEFT JOIN active_release a USING (generation_id) "
                "ORDER BY r.imported_at DESC, r.generation_id"
            )
        )


def active_generation(settings: EveArgusSettings) -> RetainedGeneration:
    """Inspect the active catalog entry, or raise LookupError when none is selected."""
    for generation in list_generations(settings):
        if generation.is_active:
            return generation
    raise LookupError("No active Argus static generation")


@contextmanager
def maintenance(
    settings: EveArgusSettings,
    *,
    initialize_catalog: bool = True,
    require_new_catalog: bool = False,
) -> Generator[StaticSettings]:
    """Serialize user-requested offline maintenance, without waiting or recovery."""
    paths = StaticSettings.from_application(settings)
    if not initialize_catalog and not paths.catalog.is_file():
        raise LookupError(f"Static catalog does not exist: {paths.catalog}")
    paths.root.mkdir(parents=True, exist_ok=True)
    with (paths.root / "maintenance.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Static maintenance is already running") from error
        try:
            if require_new_catalog:
                create_database(paths.catalog, kind="catalog")
            elif not paths.catalog.exists():
                if not initialize_catalog:
                    raise LookupError(f"Static catalog does not exist: {paths.catalog}")
                create_database(paths.catalog, kind="catalog")
            yield paths
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def initialize_storage(settings: EveArgusSettings) -> Path:
    """Create an empty catalog offline without replacing existing storage.

    Stop database users first and restart them afterwards. The catalog has no
    active generation until a source is imported.
    """
    with maintenance(settings, require_new_catalog=True) as paths:
        return paths.catalog


def import_report(settings: EveArgusSettings, *, import_id: str) -> ImportReport:
    """Read a persisted attempt, including every translation fallback."""
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog) as connection:
        row = connection.execute(
            "SELECT * FROM import_reports WHERE import_id = ?", (import_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"Unknown static import: {import_id}")
        counts = {
            entry["dataset"]: entry["record_count"]
            for entry in connection.execute(
                "SELECT * FROM import_dataset_reports WHERE import_id = ?", (import_id,)
            )
        }
        fallbacks = tuple(
            TranslationFallback(
                dataset=entry["dataset"],
                record_key=entry["record_key"],
                field_path=entry["field_path"],
                requested_language=entry["requested_language"],
                outcome=entry["outcome"],
            )
            for entry in connection.execute(
                "SELECT * FROM import_fallbacks WHERE import_id = ? "
                "ORDER BY dataset, record_key, field_path, requested_language",
                (import_id,),
            )
        )
        totals = Counter(
            (item.dataset, item.requested_language, item.outcome) for item in fallbacks
        )
        return ImportReport(
            import_id=import_id,
            status=row["status"],
            generation_id=row["generation_id"],
            source_release_id=row["source_release_id"],
            dataset_counts=counts,
            fallbacks=fallbacks,
            fallback_counts=tuple(
                TranslationFallbackCount(
                    dataset=dataset,
                    requested_language=language,
                    outcome=outcome,
                    count=count,
                )
                for (dataset, language, outcome), count in sorted(totals.items())
            ),
            error_message=row["error_message"],
            retired_generation_id=(
                row["retired_generation_id"]
                if "retired_generation_id" in row.keys()
                else None
            ),
        )


def _report_summary(
    connection: sqlite3.Connection, *, row: sqlite3.Row
) -> ImportReportSummary:
    import_id = row["import_id"]
    counts = {
        entry["dataset"]: entry["record_count"]
        for entry in connection.execute(
            "SELECT dataset, record_count FROM import_dataset_reports "
            "WHERE import_id=? ORDER BY dataset",
            (import_id,),
        )
    }
    fallback_counts = tuple(
        TranslationFallbackCount(
            dataset=entry["dataset"],
            requested_language=entry["requested_language"],
            outcome=entry["outcome"],
            count=entry["total"],
        )
        for entry in connection.execute(
            "SELECT dataset, requested_language, outcome, COUNT(*) AS total "
            "FROM import_fallbacks WHERE import_id=? "
            "GROUP BY dataset, requested_language, outcome "
            "ORDER BY dataset, requested_language, outcome",
            (import_id,),
        )
    )
    return ImportReportSummary(
        import_id=import_id,
        status=row["status"],
        generation_id=row["generation_id"],
        source_release_id=row["source_release_id"],
        dataset_counts=counts,
        fallback_counts=fallback_counts,
        error_message=row["error_message"],
        retired_generation_id=(
            row["retired_generation_id"]
            if "retired_generation_id" in row.keys()
            else None
        ),
    )


def import_report_summary(
    settings: EveArgusSettings, *, import_id: str
) -> ImportReportSummary:
    """Read grouped counts for one attempt without loading its fallback rows."""
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog) as connection:
        row = connection.execute(
            "SELECT * FROM import_reports WHERE import_id=?", (import_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"Unknown static import: {import_id}")
        return _report_summary(connection, row=row)


def list_import_report_summaries(
    settings: EveArgusSettings,
) -> tuple[ImportReportSummary, ...]:
    """Read grouped counts for stored attempts in start-time order."""
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog) as connection:
        return tuple(
            _report_summary(connection, row=row)
            for row in connection.execute(
                "SELECT * FROM import_reports ORDER BY started_at, import_id"
            )
        )


def list_import_reports(settings: EveArgusSettings) -> tuple[ImportReport, ...]:
    """Return stored attempts in start-time order."""
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog) as connection:
        identifiers = tuple(
            row[0]
            for row in connection.execute(
                "SELECT import_id FROM import_reports ORDER BY started_at, import_id"
            )
        )
    return tuple(import_report(settings, import_id=value) for value in identifiers)


def select_release(settings: EveArgusSettings, *, generation_id: str) -> None:
    """Switch offline to a verified generation matching the supported schemas."""
    with maintenance(settings, initialize_catalog=False) as paths:
        validation = validate_generation(settings, generation_id=generation_id)
        with open_database(paths.catalog, read_only=False) as catalog:
            row = catalog.execute(
                "SELECT database_path FROM releases WHERE generation_id=?",
                (generation_id,),
            ).fetchone()
            if row is None:
                raise LookupError(f"Unknown static generation: {generation_id}")
            with open_database(paths.releases / row["database_path"]) as connection:
                _validate_supported_schemas(
                    connection, version=validation.model_version
                )
            catalog.execute(
                "INSERT INTO active_release VALUES (1, ?) "
                "ON CONFLICT(singleton) DO UPDATE SET "
                "generation_id=excluded.generation_id",
                (generation_id,),
            )


def rollback_release(settings: EveArgusSettings, *, generation_id: str) -> None:
    """Explicitly restore a retained generation; never infer a rollback target."""
    select_release(settings, generation_id=generation_id)


def recover_imports(settings: EveArgusSettings) -> RecoveryReport:
    """Mark interrupted imports failed and list retained artifacts during downtime.

    No files are removed, registered, or activated. Stop applications using the
    databases before this operation and restart them afterwards.
    """
    paths = StaticSettings.from_application(settings)
    if not paths.catalog.is_file():
        raise LookupError(f"Static catalog does not exist: {paths.catalog}")
    with maintenance(settings, initialize_catalog=False) as paths:
        with open_database(paths.catalog, read_only=False) as catalog:
            interrupted = tuple(
                row["import_id"]
                for row in catalog.execute(
                    "SELECT import_id FROM import_reports WHERE status='in_progress' "
                    "ORDER BY started_at, import_id"
                )
            )
            registered = {
                row["database_path"]
                for row in catalog.execute("SELECT database_path FROM releases")
            }
            staging = (
                tuple(sorted(paths.staging.iterdir())) if paths.staging.exists() else ()
            )
            unregistered = (
                tuple(
                    sorted(
                        path
                        for path in paths.releases.iterdir()
                        if path.name not in registered
                    )
                )
                if paths.releases.exists()
                else ()
            )
            catalog.execute(
                "UPDATE import_reports SET status='failed', finished_at=?, error_message=? "
                "WHERE status='in_progress'",
                (
                    timestamp(),
                    "Import interrupted before completion; inspect retained static files.",
                ),
            )
        return RecoveryReport(
            interrupted_import_ids=interrupted,
            staging_entries=staging,
            unregistered_entries=unregistered,
        )


def prune_generation(
    settings: EveArgusSettings, *, generation_id: str
) -> PrunedGeneration:
    """Remove one inactive generation offline while retaining its import reports.

    The catalog is updated before the file is removed. If removal fails, the
    unregistered file remains visible to ``recover_imports`` and an error is
    raised. Stop database users first and restart them afterwards.
    """
    paths = StaticSettings.from_application(settings)
    if not paths.catalog.is_file():
        raise LookupError(f"Static catalog does not exist: {paths.catalog}")
    with maintenance(settings, initialize_catalog=False) as paths, ExitStack() as stack:
        with open_database(paths.catalog, read_only=False) as catalog:
            catalog.execute("BEGIN IMMEDIATE")
            row = catalog.execute(
                "SELECT r.*, a.generation_id IS NOT NULL AS is_active "
                "FROM releases r LEFT JOIN active_release a USING (generation_id) "
                "WHERE r.generation_id=?",
                (generation_id,),
            ).fetchone()
            if row is None:
                raise LookupError(f"Unknown static generation: {generation_id}")
            if row["is_active"]:
                raise ValueError(
                    f"Cannot prune active static generation: {generation_id}"
                )
            validate_tenant(settings, tenant=row["tenant"])
            name = row["database_path"]
            if name != f"{generation_id}.sqlite" or Path(name).name != name:
                raise ValueError(f"Unsafe static generation path: {name!r}")
            directory = os.open(
                paths.releases, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            )
            stack.callback(os.close, directory)
            if not stat.S_ISREG(
                os.stat(name, dir_fd=directory, follow_symlinks=False).st_mode
            ):
                raise ValueError(f"Unsafe static generation path: {name!r}")
            version = catalog.execute("PRAGMA user_version").fetchone()[0]
            if version == 1:
                catalog.execute(
                    "ALTER TABLE import_reports ADD COLUMN retired_generation_id TEXT"
                )
                catalog.execute("PRAGMA user_version=2")
            catalog.execute(
                "UPDATE import_reports SET retired_generation_id=generation_id, generation_id=NULL "
                "WHERE generation_id=?",
                (generation_id,),
            )
            catalog.execute(
                "DELETE FROM releases WHERE generation_id=?", (generation_id,)
            )
            release_id = row["release_id"]
        try:
            os.unlink(name, dir_fd=directory)
        except OSError as error:
            raise OSError(
                f"Generation {generation_id} was unregistered but its file could not "
                f"be removed; run static recover. {error}"
            ) from error
        return PrunedGeneration(generation_id=generation_id, release_id=release_id)


def timestamp() -> str:
    """Return an unambiguous UTC timestamp for persistent report metadata."""
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


def save_report(
    paths: StaticSettings,
    *,
    import_id: str,
    status: Literal["completed", "failed"],
    counts: dict[str, int],
    fallbacks: list[TranslationFallback],
    error: str | None = None,
) -> None:
    """Persist the final attempt outcome and its complete diagnostics."""
    with open_database(paths.catalog, read_only=False) as connection:
        write_report(
            connection,
            import_id=import_id,
            status=status,
            counts=counts,
            fallbacks=fallbacks,
            error=error,
        )


def write_report(
    connection: sqlite3.Connection,
    *,
    import_id: str,
    status: Literal["completed", "failed"],
    counts: dict[str, int],
    fallbacks: list[TranslationFallback],
    error: str | None = None,
) -> None:
    """Write diagnostics within the caller's publication or failure transaction."""
    connection.execute(
        "UPDATE import_reports SET status=?, finished_at=?, "
        "error_message=? WHERE import_id=?",
        (status, timestamp(), error, import_id),
    )
    for dataset, count in counts.items():
        diagnostics = [item for item in fallbacks if item.dataset == dataset]
        connection.execute(
            "INSERT INTO import_dataset_reports VALUES (?, ?, ?, ?, ?)",
            (
                import_id,
                dataset,
                count,
                sum(item.outcome == "english" for item in diagnostics),
                sum(item.outcome == "undefined" for item in diagnostics),
            ),
        )
    connection.executemany(
        "INSERT INTO import_fallbacks VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                import_id,
                item.dataset,
                item.record_key,
                item.field_path,
                item.requested_language,
                item.outcome,
            )
            for item in fallbacks
        ],
    )
