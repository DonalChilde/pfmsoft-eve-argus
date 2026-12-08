"""Coordinated access to one current static-data release."""

import sqlite3
from collections.abc import Callable, Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass

import msgspec
from pfmsoft.eve_sd import SdeDatabase

from pfmsoft.eve_argus.dynamic.util import load_table_definitions
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.derived_market_groups import (
    DerivedMarketGroup,
    load_market_groups,
)


@contextmanager
def locked_dynamic_database(
    settings: EveArgusSettings, *, initialize: bool = False
) -> Generator[sqlite3.Connection]:
    """Lock the dynamic database against concurrent static lifecycle operations.

    Readers that also write dynamic data must use the yielded connection so
    they do not conflict with their own lock. They must not commit or roll
    back that connection; the context completes its transaction on exit.
    """
    path = settings.argus_dynamic_database
    if not initialize and not path.is_file():
        raise FileNotFoundError(
            f"Argus dynamic database does not exist: {path}. "
            "Initialize and populate the static database first."
        )
    target = str(path) if initialize else f"{path.resolve().as_uri()}?mode=rw"
    with closing(sqlite3.connect(target, uri=not initialize)) as connection:
        if initialize:
            connection.executescript(load_table_definitions())
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection


@dataclass(frozen=True, slots=True, kw_only=True)
class StaticSnapshot:
    """Validated SDE reads pinned to one release while its lock is held."""

    release_id: str
    dynamic_connection: sqlite3.Connection
    _database: SdeDatabase

    def records[T](
        self,
        dataset: str,
        *,
        converter: Callable[[dict[str, object]], T],
        published: bool | None = None,
    ) -> list[tuple[int | str, T]]:
        """Return validated records from the pinned release."""
        try:
            return self._database.get_records(
                dataset,
                release=self.release_id,
                published=published,
                converter=converter,
            )
        except msgspec.ValidationError as error:
            raise ValueError(
                f"Cannot validate {dataset} for release {self.release_id}: {error}. "
                "Update Argus or roll back to a compatible retained release."
            ) from error

    def market_groups(self) -> dict[int, DerivedMarketGroup]:
        """Return derived groups only if they match this snapshot's release."""
        try:
            return load_market_groups(
                self.dynamic_connection, release_id=self.release_id
            )
        except ValueError as error:
            raise ValueError(
                f"{error}. Fix the derived data or use 'eve-argus static rollback' "
                "to select a compatible retained release."
            ) from error


@contextmanager
def open_snapshot(settings: EveArgusSettings) -> Generator[StaticSnapshot]:
    """Open the current release under the shared Argus lifecycle lock."""
    path = settings.application_directory / "eve-static-db.sqlite"
    with locked_dynamic_database(settings) as connection:
        with SdeDatabase.open(path) as database:
            yield StaticSnapshot(
                release_id=database.get_release().release_id,
                dynamic_connection=connection,
                _database=database,
            )
