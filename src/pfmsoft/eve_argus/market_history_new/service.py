"""Validate, fetch, and persist regional market history."""

import json
import sqlite3
import threading
from collections.abc import Callable, Collection
from decimal import DecimalException

import msgspec
from pfmsoft.eve_link import EsiFailure, EsiResult, EsiSuccess, EveLinkError
from whenever import Instant

from pfmsoft.eve_argus.esi_source.errors import EsiSourceError, ObserverError
from pfmsoft.eve_argus.esi_source.models import (
    FetchFailure,
    FetchSuccess,
    MarketHistoryResponse,
    RequestIdentity,
)
from pfmsoft.eve_argus.esi_source.source import EsiSource, ProgressReporter
from pfmsoft.eve_argus.market_history_new.models import (
    BatchUpdateError,
    BatchUpdateReport,
    HistoryKey,
    UpdateInProgressError,
    UpdateResult,
)
from pfmsoft.eve_argus.market_history_new.store import HistoryStore
from pfmsoft.eve_argus.static.read_snapshot import ArgusSnapshot

_gates_lock = threading.Lock()
_gates: dict[tuple[int, int], threading.Lock] = {}
type UpdateReporter = Callable[[UpdateResult], None]


def _gate(store: HistoryStore) -> threading.Lock:
    stat = store.database.stat()
    identity = (stat.st_dev, stat.st_ino)
    with _gates_lock:
        return _gates.setdefault(identity, threading.Lock())


def _identity(identity: RequestIdentity | None) -> HistoryKey | None:
    if identity is None or identity.operation_id != "GetMarketsRegionIdHistory":
        return None
    region_id = identity.path_parameters.get("region_id")
    type_id = identity.query_parameters.get("type_id")
    if (
        type(region_id) is not int
        or type(type_id) is not int
        or region_id <= 0
        or type_id <= 0
    ):
        return None
    return HistoryKey(region_id=region_id, type_id=type_id)


def _status(result: EsiResult) -> int | None:
    match result.result:
        case EsiSuccess(http_status=status):
            return status
        case EsiFailure(error=error):
            return error.http_status if isinstance(error.http_status, int) else None
        case _:
            return None


def _error_message(failure: FetchFailure) -> str:
    if isinstance(failure.raw_result.result, EsiFailure):
        error = failure.raw_result.result.error
        message = error.message
        if error.server_error is not msgspec.UNSET and error.server_error is not None:
            message += ": " + json.dumps(error.server_error, ensure_ascii=True)
        return message
    return str(failure.error)


class HistoryService:
    """Update market history using caller-owned static and ESI sources."""

    def __init__(
        self,
        *,
        store: HistoryStore,
        static: ArgusSnapshot,
        esi: EsiSource,
        clock: Callable[[], Instant] = Instant.now,
    ) -> None:
        """Bind an open store and caller-owned sources."""
        self._store = store
        self._static = static
        self._esi = esi
        self._clock = clock

    async def update(
        self,
        *,
        key: HistoryKey,
        on_progress: ProgressReporter | None = None,
        on_result: UpdateReporter | None = None,
    ) -> UpdateResult:
        """Update one pair and optionally report transport and final outcomes."""
        report = await self.update_region(
            region_id=key.region_id,
            type_ids=[key.type_id],
            on_progress=on_progress,
            on_result=on_result,
        )
        return report.results[0]

    async def update_region(
        self,
        *,
        region_id: int,
        type_ids: Collection[int],
        on_progress: ProgressReporter | None = None,
        on_result: UpdateReporter | None = None,
    ) -> BatchUpdateReport:
        """Update distinct types in one region, rejecting overlapping updates.

        Result observers run after final outcome bookkeeping and accepted writes.
        Observer failures propagate without retrying or changing committed data.
        """
        self._store.ensure_open()
        gate = _gate(self._store)
        if not gate.acquire(blocking=False):
            raise UpdateInProgressError("A market history update is already running")
        try:
            return await self._update_region(
                region_id=region_id,
                type_ids=type_ids,
                on_progress=on_progress,
                on_result=on_result,
            )
        finally:
            gate.release()

    async def _update_region(
        self,
        *,
        region_id: int,
        type_ids: Collection[int],
        on_progress: ProgressReporter | None,
        on_result: UpdateReporter | None,
    ) -> BatchUpdateReport:
        regions = self._static.regions()
        market_ids = self._static.market_type_ids(published=True)
        completed: list[UpdateResult] = []
        pending: set[HistoryKey] = set()

        def report(result: UpdateResult) -> None:
            completed.append(result)
            pending.discard(result.key)
            if on_result is not None:
                try:
                    on_result(result)
                except ObserverError:
                    raise
                except Exception as error:
                    raise ObserverError(error) from error

        for type_id in set(type_ids):
            key = HistoryKey(region_id=region_id, type_id=type_id)
            if (
                type(region_id) is not int
                or type(type_id) is not int
                or region_id not in regions
                or type_id not in market_ids
            ):
                report(
                    UpdateResult(
                        key=key,
                        outcome="invalid",
                        reason="ID is not in static market data",
                    )
                )
                continue
            state = self._store.check(key=key)
            if (
                state is not None
                and state.latest_attempt.outcome == "success"
                and state.last_success is not None
                and state.last_success.expires_at is not None
                and Instant(state.last_success.expires_at) > self._clock()
            ):
                report(UpdateResult(key=key, outcome="fresh"))
            else:
                pending.add(key)
        if not pending:
            return BatchUpdateReport(results=tuple(completed))

        def batch_error(message: str) -> BatchUpdateError:
            return BatchUpdateError(
                message,
                completed=tuple(completed),
                unresolved=tuple(
                    sorted(pending, key=lambda key: (key.region_id, key.type_id))
                ),
            )

        try:
            stream = (
                self._esi.market_histories(
                    region_id=region_id,
                    type_ids={key.type_id for key in pending},
                    on_progress=on_progress,
                )
                if on_progress is not None
                else self._esi.market_histories(
                    region_id=region_id, type_ids={key.type_id for key in pending}
                )
            )
            async with stream as outcomes:
                async for outcome in outcomes:
                    key = _identity(outcome.request_identity)
                    if key is None or key not in pending:
                        raise batch_error(
                            "Unexpected, duplicate, or uncorrelated ESI result"
                        )
                    if isinstance(outcome, FetchSuccess) and (
                        outcome.value.region_id != key.region_id
                        or outcome.value.type_id != key.type_id
                    ):
                        raise batch_error(
                            "ESI response does not match its request identity"
                        )
                    report(self._process(key=key, outcome=outcome))
        except (EsiSourceError, EveLinkError) as error:
            failure = batch_error(f"Market history source failed: {error}")
            for note in getattr(error, "__notes__", ()):
                failure.add_note(note)
            raise failure from error
        if pending:
            raise batch_error("ESI result stream ended with missing pairs")
        return BatchUpdateReport(results=tuple(completed))

    def _process(
        self,
        *,
        key: HistoryKey,
        outcome: FetchSuccess[MarketHistoryResponse] | FetchFailure,
    ) -> UpdateResult:
        http_status = _status(outcome.raw_result)
        now = self._clock()
        if isinstance(outcome, FetchFailure):
            reason = _error_message(outcome)
        else:
            try:
                self._store.accept_response(
                    response=outcome.value, completed_at=now, http_status=http_status
                )
            except (
                ValueError,
                OverflowError,
                sqlite3.Error,
                DecimalException,
            ) as error:
                reason = str(error)
            else:
                return UpdateResult(key=key, outcome="updated")
        try:
            self._store.record_failure(
                key=key, completed_at=now, error_message=reason, http_status=http_status
            )
        except sqlite3.Error as error:
            reason = f"{reason}; failed to record attempt: {error}"
        return UpdateResult(
            key=key, outcome="failed", reason=reason, http_status=http_status
        )
