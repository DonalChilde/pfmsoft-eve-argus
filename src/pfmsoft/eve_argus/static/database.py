"""SQLite connection ownership and initialization for static generations."""

import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from importlib.resources import files
from pathlib import Path
from typing import Literal

CATALOG_SCHEMA_VERSIONS = (1, 2)
RELEASE_SCHEMA_VERSIONS = (1, 2, 3, 4, 5, 6)


def validate_release_identity(
    connection: sqlite3.Connection, *, catalog_row: sqlite3.Row, path: Path
) -> tuple[sqlite3.Row, int]:
    """Verify that a release file matches its catalog identity and model version."""
    metadata = connection.execute("SELECT * FROM release_metadata").fetchone()
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if (
        metadata is None
        or metadata["release_id"] != catalog_row["release_id"]
        or metadata["build_number"] != catalog_row["build_number"]
        or metadata["tenant"] != catalog_row["tenant"]
        or metadata["source_content_hash"] != catalog_row["source_content_hash"]
        or metadata["model_version"] != version
        or metadata["derivation_version"] != 1
    ):
        raise ValueError(f"Static generation metadata mismatch: {path}")
    return metadata, version


def create_database(path: Path, *, kind: Literal["release", "catalog"]) -> None:
    """Create a new typed database without replacing an existing file."""
    schema = (
        files("pfmsoft.eve_argus.static")
        .joinpath("schemas", f"{kind}.sql")
        .read_text(encoding="utf-8")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(schema)


@contextmanager
def open_database(
    path: Path, *, read_only: bool = True
) -> Generator[sqlite3.Connection]:
    """Open an existing database and own its transaction and connection."""
    mode = "ro" if read_only else "rw"
    with closing(
        sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True)
    ) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        is_release = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='release_metadata'"
        ).fetchone()
        supported = RELEASE_SCHEMA_VERSIONS if is_release else CATALOG_SCHEMA_VERSIONS
        if version not in supported:
            raise ValueError(
                f"Unsupported static database schema {version} at {path}; "
                f"expected one of {supported}."
            )
        with connection:
            yield connection
