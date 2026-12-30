"""Own the independent market-history SQLite database."""

import math
import sqlite3
from collections.abc import Generator
from contextlib import ExitStack, closing, contextmanager
from datetime import date
from decimal import Decimal
from importlib.resources import files
from pathlib import Path
from types import TracebackType
from typing import Self

from whenever import Instant

from pfmsoft.eve_argus.esi_source.models import MarketHistoryResponse
from pfmsoft.eve_argus.market_history_new.models import (
    Attempt,
    CheckState,
    HistoryDay,
    HistoryKey,
    HistorySummary,
)
from pfmsoft.eve_argus.market_history_new.summary import rolling_window, summarize

_APPLICATION_ID = 0x45564148
_SCHEMA_VERSION = 1


def _timestamp(value: str | Instant) -> str:
    return (value if isinstance(value, Instant) else Instant(value)).format_iso(
        unit="nanosecond"
    )


def _validate_response(response: MarketHistoryResponse) -> None:
    if response.metadata.expires_at is None:
        raise ValueError("Market history response has no expiry")
    _timestamp(response.metadata.received_at)
    _timestamp(response.metadata.expires_at)
    seen: set[date] = set()
    for row in response.history:
        if row.date in seen:
            raise ValueError(f"Duplicate market history date: {row.date}")
        seen.add(row.date)
        if any(
            not math.isfinite(value) or value < 0
            for value in (row.average, row.highest, row.lowest)
        ):
            raise ValueError(f"Invalid market history price on {row.date}")
        if row.volume < 0 or row.order_count < 0:
            raise ValueError(f"Invalid market history count on {row.date}")


def _inspect_database(path: Path) -> bool:
    """Return whether an existing database is initialized without changing it."""
    try:
        with closing(
            sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        ) as db:
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            objects = db.execute(
                "SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            ).fetchall()
    except sqlite3.DatabaseError as error:
        raise ValueError(f"Cannot inspect market history database: {path}") from error
    if app_id == 0 and version == 0 and not objects:
        return False
    if app_id != _APPLICATION_ID or version != _SCHEMA_VERSION:
        raise ValueError(
            f"Unrecognized or incompatible market history database: {path}"
        )
    expected = {"history_attempt", "history_check", "history_day", "history_summary"}
    if not expected.issubset({row[0] for row in objects}):
        raise ValueError(f"Incomplete market history database: {path}")
    return True


class HistoryStore:
    """Open and own an independent market-history database."""

    def __init__(self, *, database: Path) -> None:
        """Set the database path without opening it."""
        self.database = database.resolve()
        self._db: sqlite3.Connection | None = None

    def __enter__(self) -> Self:
        """Open or initialize the database."""
        if self._db is not None:
            raise RuntimeError("Market history store is already open")
        exists = self.database.exists()
        initialized = _inspect_database(self.database) if exists else False
        if not exists:
            self.database.parent.mkdir(parents=True, exist_ok=True)
            with self.database.open("xb"):
                pass
        with ExitStack() as stack:
            db = stack.enter_context(closing(sqlite3.connect(self.database)))
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if not initialized:
                schema = (
                    files("pfmsoft.eve_argus.market_history_new")
                    .joinpath("schema.sql")
                    .read_text(encoding="utf-8")
                )
                db.executescript(
                    f"BEGIN IMMEDIATE;\n{schema}\n"
                    f"PRAGMA application_id={_APPLICATION_ID};\n"
                    f"PRAGMA user_version={_SCHEMA_VERSION};\nCOMMIT;"
                )
            self._db = db
            stack.pop_all()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the store."""
        if self._db is not None:
            self._db.close()
            self._db = None

    @property
    def _connection(self) -> sqlite3.Connection:
        if self._db is None:
            raise RuntimeError("Market history store is closed")
        return self._db

    def ensure_open(self) -> None:
        """Raise if the store has been closed."""
        _ = self._connection

    @contextmanager
    def _snapshot(self) -> Generator[None]:
        db = self._connection
        if db.in_transaction:
            yield
        else:
            with db:
                db.execute("BEGIN")
                yield

    def _attempt(self, row: sqlite3.Row) -> Attempt:
        return Attempt(
            attempt_id=row["attempt_id"],
            key=HistoryKey(region_id=row["region_id"], type_id=row["type_id"]),
            completed_at=row["completed_at"],
            outcome=row["outcome"],
            http_status=row["http_status"],
            error_message=row["error_message"],
            received_at=row["received_at"],
            expires_at=row["expires_at"],
            record_count=row["record_count"],
        )

    def check(self, *, key: HistoryKey) -> CheckState | None:
        """Read the latest attempt and last successful response."""
        with self._snapshot():
            return self._check(key=key)

    def _check(self, *, key: HistoryKey) -> CheckState | None:
        row = self._connection.execute(
            "SELECT * FROM history_check WHERE region_id=? AND type_id=?",
            (key.region_id, key.type_id),
        ).fetchone()
        if row is None:
            return None
        latest = self._connection.execute(
            "SELECT * FROM history_attempt WHERE attempt_id=? AND region_id=? AND type_id=?",
            (row["latest_attempt_id"], key.region_id, key.type_id),
        ).fetchone()
        success = (
            self._connection.execute(
                "SELECT * FROM history_attempt WHERE attempt_id=? AND region_id=? AND type_id=?",
                (row["last_success_id"], key.region_id, key.type_id),
            ).fetchone()
            if row["last_success_id"] is not None
            else None
        )
        if latest is None or (row["last_success_id"] is not None and success is None):
            raise ValueError("Invalid market history attempt reference")
        if success is not None and success["outcome"] != "success":
            raise ValueError("Last successful attempt is not successful")
        return CheckState(
            key=key,
            latest_attempt=self._attempt(latest),
            last_success=self._attempt(success) if success is not None else None,
            data_revision=row["data_revision"],
        )

    def attempts(self, *, key: HistoryKey) -> tuple[Attempt, ...]:
        """Read retained attempts in newest-first order."""
        return tuple(
            self._attempt(row)
            for row in self._connection.execute(
                "SELECT * FROM history_attempt WHERE region_id=? AND type_id=? "
                "ORDER BY completed_at DESC, attempt_id DESC",
                (key.region_id, key.type_id),
            )
        )

    def history(
        self, *, key: HistoryKey, oldest: date, newest: date
    ) -> tuple[HistoryDay, ...]:
        """Read effective daily rows in ascending date order."""
        if oldest > newest:
            raise ValueError("oldest must not be later than newest")
        rows: list[HistoryDay] = []
        for row in self._connection.execute(
            "SELECT d.*, a.outcome AS source_outcome FROM history_day d "
            "LEFT JOIN history_attempt a ON a.attempt_id=d.source_attempt_id "
            "AND a.region_id=d.region_id AND a.type_id=d.type_id "
            "WHERE d.region_id=? AND d.type_id=? "
            "AND d.day BETWEEN ? AND ? ORDER BY d.day",
            (key.region_id, key.type_id, oldest.isoformat(), newest.isoformat()),
        ):
            if row["source_outcome"] != "success":
                raise ValueError("Invalid daily history provenance")
            rows.append(
                HistoryDay(
                    key=key,
                    date=date.fromisoformat(row["day"]),
                    average=row["average"],
                    highest=row["highest"],
                    lowest=row["lowest"],
                    volume=row["volume"],
                    order_count=row["order_count"],
                    source_attempt_id=row["source_attempt_id"],
                )
            )
        return tuple(rows)

    def rolling_summary(self, *, key: HistoryKey) -> HistorySummary | None:
        """Read the stored rolling summary without changing it."""
        row = self._connection.execute(
            "SELECT s.*, a.received_at, a.expires_at, a.outcome AS source_outcome "
            "FROM history_summary s LEFT JOIN history_attempt a "
            "ON a.attempt_id=s.source_attempt_id AND a.region_id=s.region_id "
            "AND a.type_id=s.type_id "
            "WHERE s.region_id=? AND s.type_id=?",
            (key.region_id, key.type_id),
        ).fetchone()
        if row is None:
            return None
        if (
            row["source_outcome"] != "success"
            or row["received_at"] is None
            or row["expires_at"] is None
        ):
            raise ValueError("Invalid summary provenance")
        start = date.fromisoformat(row["start_date"])
        end = date.fromisoformat(row["end_date"])
        if (start - end).days != 9:
            raise ValueError("Invalid rolling summary window")
        return HistorySummary(
            key=key,
            start=start,
            end=end,
            missing=row["missing"],
            highest=Decimal(row["highest"]),
            average=Decimal(row["average"]),
            lowest=Decimal(row["lowest"]),
            order_count=row["order_count"],
            volume=Decimal(row["volume"]),
            source_attempt_id=row["source_attempt_id"],
            received_at=row["received_at"],
            expires_at=row["expires_at"],
            data_revision=row["data_revision"],
            algorithm_version=row["algorithm_version"],
        )

    def calculate_summary(
        self, *, key: HistoryKey, oldest: date, newest: date
    ) -> HistorySummary | None:
        """Calculate an on-demand summary from effective rows."""
        if oldest > newest:
            raise ValueError("oldest must not be later than newest")
        with self._snapshot():
            state = self.check(key=key)
            if state is None or state.last_success is None:
                return None
            source = state.last_success
            if source.received_at is None or source.expires_at is None:
                raise ValueError("Successful response is missing timestamps")
            return summarize(
                key=key,
                rows=self.history(key=key, oldest=oldest, newest=newest),
                oldest=oldest,
                newest=newest,
                source_attempt_id=source.attempt_id,
                received_at=source.received_at,
                expires_at=source.expires_at,
                data_revision=state.data_revision,
            )

    def prune_attempts(self, *, now: Instant) -> int:
        """Delete attempts older than 30 days when no retained data references them."""
        cutoff = _timestamp(now.subtract(hours=30 * 24))
        with self._connection:
            cursor = self._connection.execute(
                "DELETE FROM history_attempt WHERE completed_at < ? "
                "AND NOT EXISTS (SELECT 1 FROM history_check c WHERE "
                "c.latest_attempt_id=history_attempt.attempt_id OR "
                "c.last_success_id=history_attempt.attempt_id) "
                "AND NOT EXISTS (SELECT 1 FROM history_day d WHERE "
                "d.source_attempt_id=history_attempt.attempt_id) "
                "AND NOT EXISTS (SELECT 1 FROM history_summary s WHERE "
                "s.source_attempt_id=history_attempt.attempt_id)",
                (cutoff,),
            )
            return cursor.rowcount

    def record_failure(
        self,
        *,
        key: HistoryKey,
        completed_at: Instant,
        error_message: str,
        http_status: int | None,
    ) -> None:
        """Record a correlated failed attempt without changing successful data."""
        with self._connection as db:
            cursor = db.execute(
                "INSERT INTO history_attempt (region_id,type_id,completed_at,outcome,http_status,error_message) "
                "VALUES (?,?,?,'failure',?,?)",
                (
                    key.region_id,
                    key.type_id,
                    _timestamp(completed_at),
                    http_status,
                    error_message,
                ),
            )
            db.execute(
                "INSERT INTO history_check (region_id,type_id,latest_attempt_id) VALUES (?,?,?) "
                "ON CONFLICT(region_id,type_id) DO UPDATE SET latest_attempt_id=excluded.latest_attempt_id",
                (key.region_id, key.type_id, cursor.lastrowid),
            )

    def accept_response(
        self,
        *,
        response: MarketHistoryResponse,
        completed_at: Instant,
        http_status: int | None,
    ) -> None:
        """Validate and atomically store one response and its rolling summary."""
        _validate_response(response)
        key = HistoryKey(region_id=response.region_id, type_id=response.type_id)
        received_at = _timestamp(response.metadata.received_at)
        expiry = response.metadata.expires_at
        if expiry is None:
            raise ValueError("Market history response has no expiry")
        expires_at = _timestamp(expiry)
        with self._connection as db:
            cursor = db.execute(
                "INSERT INTO history_attempt (region_id,type_id,completed_at,outcome,http_status,"
                "received_at,expires_at,record_count) VALUES (?,?,?,'success',?,?,?,?)",
                (
                    key.region_id,
                    key.type_id,
                    _timestamp(completed_at),
                    http_status,
                    received_at,
                    expires_at,
                    len(response.history),
                ),
            )
            attempt_id = cursor.lastrowid
            if attempt_id is None:
                raise RuntimeError("Failed to create history attempt")
            db.execute(
                "INSERT INTO history_check (region_id,type_id,latest_attempt_id,last_success_id) "
                "VALUES (?,?,?,?) ON CONFLICT(region_id,type_id) DO UPDATE SET "
                "latest_attempt_id=excluded.latest_attempt_id,last_success_id=excluded.last_success_id",
                (key.region_id, key.type_id, attempt_id, attempt_id),
            )
            changed = False
            for item in response.history:
                values = (
                    item.average,
                    item.highest,
                    item.lowest,
                    item.volume,
                    item.order_count,
                )
                previous = db.execute(
                    "SELECT average,highest,lowest,volume,order_count FROM history_day "
                    "WHERE region_id=? AND type_id=? AND day=?",
                    (key.region_id, key.type_id, item.date.isoformat()),
                ).fetchone()
                changed |= previous is None or tuple(previous) != values
                db.execute(
                    "INSERT INTO history_day VALUES (?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(region_id,type_id,day) DO UPDATE SET "
                    "average=excluded.average,highest=excluded.highest,lowest=excluded.lowest,"
                    "volume=excluded.volume,order_count=excluded.order_count,"
                    "source_attempt_id=excluded.source_attempt_id",
                    (
                        key.region_id,
                        key.type_id,
                        item.date.isoformat(),
                        *values,
                        attempt_id,
                    ),
                )
            if changed:
                db.execute(
                    "UPDATE history_check SET data_revision=data_revision+1 WHERE region_id=? AND type_id=?",
                    (key.region_id, key.type_id),
                )
            oldest, newest = rolling_window(received_at=received_at)
            summary = self.calculate_summary(key=key, oldest=oldest, newest=newest)
            if summary is None:
                raise RuntimeError("Accepted response has no summary")
            db.execute(
                "INSERT INTO history_summary VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(region_id,type_id) DO UPDATE SET "
                "source_attempt_id=excluded.source_attempt_id,data_revision=excluded.data_revision,"
                "algorithm_version=excluded.algorithm_version,start_date=excluded.start_date,"
                "end_date=excluded.end_date,missing=excluded.missing,highest=excluded.highest,"
                "average=excluded.average,lowest=excluded.lowest,order_count=excluded.order_count,volume=excluded.volume",
                (
                    key.region_id,
                    key.type_id,
                    attempt_id,
                    summary.data_revision,
                    summary.algorithm_version,
                    summary.start.isoformat(),
                    summary.end.isoformat(),
                    summary.missing,
                    str(summary.highest),
                    str(summary.average),
                    str(summary.lowest),
                    summary.order_count,
                    str(summary.volume),
                ),
            )
