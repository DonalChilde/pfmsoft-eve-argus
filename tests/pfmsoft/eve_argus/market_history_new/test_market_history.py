"""Behavior tests for the isolated market-history package."""

import asyncio
import sqlite3
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterator, Sequence
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from importlib.resources import files
from pathlib import Path
from typing import cast

import pytest
from pfmsoft.eve_link import (
    EsiError,
    EsiFailure,
    EsiRequest,
    EsiResult,
    EsiSuccess,
    EveLink,
    EveLinkJobError,
    ProgressSnapshot,
)
from whenever import Instant

from pfmsoft.eve_argus.esi_source.errors import EsiRequestError, ObserverError
from pfmsoft.eve_argus.esi_source.models import (
    FetchFailure,
    FetchOutcome,
    FetchSuccess,
    MarketHistory_Day,
    MarketHistoryResponse,
    RequestIdentity,
    ResponseMetadata,
)
from pfmsoft.eve_argus.esi_source.source import EsiSource
from pfmsoft.eve_argus.market_history_new import (
    BatchUpdateError,
    HistoryKey,
    HistoryService,
    HistoryStore,
    UpdateInProgressError,
)
from pfmsoft.eve_argus.static.read_snapshot import ArgusSnapshot
from tests.pfmsoft.eve_argus.esi_source.conftest import (
    StubEveLink,
    request_record,
    successful_result,
)

KEY = HistoryKey(region_id=1, type_id=34)
NOW = Instant("2026-12-30T14:00:00Z")


def test_reports_committed_and_preflight_outcomes(store: HistoryStore) -> None:
    """Observers see stored writes and every distinct preflight outcome."""
    from pfmsoft.eve_argus.market_history_new.models import UpdateResult

    results: list[UpdateResult] = []

    def report(result: UpdateResult) -> None:
        if result.outcome == "updated":
            state = store.check(key=result.key)
            assert state is not None and state.last_success is not None
        results.append(result)

    updater = service(store, Source([success(response())]))
    batch = asyncio.run(
        updater.update_region(region_id=1, type_ids=[34, 34, 99], on_result=report)
    )
    assert tuple(results) == batch.results
    assert {item.outcome for item in results} == {"updated", "invalid"}
    results.clear()
    asyncio.run(updater.update(key=KEY, on_result=report))
    assert [item.outcome for item in results] == ["fresh"]


def test_reporting_failure_preserves_success_and_releases_gate(
    store: HistoryStore,
) -> None:
    """A callback failure neither changes successful state nor holds the gate."""

    def report(_result: object) -> None:
        raise ValueError("broken observer")

    updater = service(store, Source([success(response())]))
    with pytest.raises(ObserverError, match="broken observer"):
        asyncio.run(updater.update(key=KEY, on_result=report))
    state = store.check(key=KEY)
    assert state is not None and state.latest_attempt.outcome == "success"
    assert asyncio.run(updater.update(key=KEY)).outcome == "fresh"


def test_batch_failure_retains_secondary_observer_diagnostic(
    store: HistoryStore,
) -> None:
    """Source failure notes survive the service's batch-error boundary."""
    from pfmsoft.eve_argus.esi_source.errors import EsiSourceError

    class BrokenSource(Source):
        @asynccontextmanager
        async def market_histories(
            self,
            *,
            region_id: int,
            type_ids: set[int],
            on_progress: Callable[[ProgressSnapshot], None] | None = None,
        ) -> AsyncGenerator[AsyncIterator[FetchOutcome[MarketHistoryResponse]]]:
            """Fail on stream exit with a secondary reporting diagnostic."""
            async with super().market_histories(
                region_id=region_id, type_ids=type_ids, on_progress=on_progress
            ) as values:
                yield values
            error = EsiSourceError("source unavailable")
            error.add_note("observer also failed")
            raise error

    with pytest.raises(BatchUpdateError) as caught:
        asyncio.run(service(store, BrokenSource([])).update(key=KEY))
    assert caught.value.__notes__ == ["observer also failed"]
    assert caught.value.unresolved == (KEY,)


class Static:
    """Provide deterministic static validation."""

    def regions(self) -> dict[int, object]:
        """Return known regions."""
        return {1: object()}

    def market_type_ids(self, *, published: bool = True) -> set[int]:
        """Return known published market types."""
        assert published is True
        return {34, 35}


def day(
    value: str = "2026-12-29", *, average: float = 100.005, volume: int = 20
) -> MarketHistory_Day:
    """Create a daily source record."""
    return MarketHistory_Day(
        date=date.fromisoformat(value),
        average=average,
        highest=110.0,
        lowest=90.0,
        volume=volume,
        order_count=5,
    )


def response(
    *, type_id: int = 34, days: list[MarketHistory_Day] | None = None
) -> MarketHistoryResponse:
    """Create a source response."""
    return MarketHistoryResponse(
        region_id=1,
        type_id=type_id,
        metadata=ResponseMetadata(
            received_at="2026-12-30T14:00:00Z", expires_at="2026-12-31T11:05:00Z"
        ),
        history=[] if days is None else days,
    )


def identity(*, type_id: int = 34, region_id: int = 1) -> RequestIdentity:
    """Create a correlated request identity."""
    return RequestIdentity(
        operation_id="GetMarketsRegionIdHistory",
        path_parameters={"region_id": region_id},
        query_parameters={"type_id": type_id},
        request_body=None,
    )


def success(value: MarketHistoryResponse) -> FetchSuccess[MarketHistoryResponse]:
    """Wrap a source response."""
    return FetchSuccess(
        value=value,
        request_identity=identity(type_id=value.type_id, region_id=value.region_id),
        raw_result=EsiResult(
            input_index=0,
            request=None,
            result=EsiSuccess(
                data=[],
                http_status=200,
                received_at=None,
                expires_at=None,
                cache_status="miss",
            ),
        ),
    )


def failure(*, type_id: int = 34) -> FetchFailure:
    """Create a failure with sanitized server details."""
    raw = EsiResult(
        input_index=0,
        request=None,
        result=EsiFailure(
            error=EsiError(
                code="http_error",
                message="HTTP error",
                http_status=404,
                server_error={"error": "Type not found!"},
            )
        ),
    )
    return FetchFailure(
        raw_result=raw,
        error=EsiRequestError(raw),
        request_identity=identity(type_id=type_id),
    )


class Source:
    """Yield caller-controlled results without network access."""

    def __init__(self, outcomes: Sequence[FetchOutcome[MarketHistoryResponse]]) -> None:
        """Initialize the response sequence."""
        self.outcomes = list(outcomes)
        self.requests: list[set[int]] = []

    @asynccontextmanager
    async def market_histories(
        self,
        *,
        region_id: int,
        type_ids: set[int],
        on_progress: Callable[[ProgressSnapshot], None] | None = None,
    ) -> AsyncGenerator[AsyncIterator[FetchOutcome[MarketHistoryResponse]]]:
        """Yield predetermined outcomes."""
        self.requests.append(type_ids)
        if on_progress is not None:
            on_progress(ProgressSnapshot(total=len(type_ids)))

        async def values() -> AsyncIterator[FetchOutcome[MarketHistoryResponse]]:
            for outcome in self.outcomes:
                yield outcome
            if on_progress is not None:
                on_progress(
                    ProgressSnapshot(
                        state="completed",
                        total=len(type_ids),
                        completed=len(self.outcomes),
                    )
                )

        yield values()


@pytest.fixture
def store(tmp_path: Path) -> Iterator[HistoryStore]:
    """Open an independent test database."""
    with HistoryStore(database=tmp_path / "history.sqlite") as result:
        yield result


def service(store: HistoryStore, source: Source) -> HistoryService:
    """Construct a service with isolated dependencies."""
    return HistoryService(
        store=store,
        static=cast(ArgusSnapshot, Static()),
        esi=cast(EsiSource, source),
        clock=lambda: NOW,
    )


def test_unchecked_empty_and_summary(store: HistoryStore) -> None:
    """An empty response is distinguishable from no request."""
    assert store.check(key=KEY) is None
    assert store.rolling_summary(key=KEY) is None
    result = asyncio.run(service(store, Source([success(response())])).update(key=KEY))
    assert result.outcome == "updated"
    check = store.check(key=KEY)
    summary = store.rolling_summary(key=KEY)
    assert check is not None and check.last_success is not None
    assert check.last_success.record_count == 0
    assert summary is not None
    assert (summary.start, summary.end, summary.missing) == (
        date(2026, 12, 29),
        date(2026, 12, 20),
        10,
    )
    assert summary.average == Decimal("0.00")
    assert (
        store.history(key=KEY, oldest=date(2026, 1, 1), newest=date(2026, 12, 31)) == ()
    )


def test_merge_provenance_revision_and_retention(store: HistoryStore) -> None:
    """Repeated responses preserve omitted data and do not revise unchanged values."""
    source = Source([success(response(days=[day()]))])
    app = service(store, source)
    asyncio.run(app.update(key=KEY))
    first = store.check(key=KEY)
    assert first is not None and first.last_success is not None
    summary = store.rolling_summary(key=KEY)
    assert summary is not None and summary.average == Decimal("100.00")
    assert summary.volume == Decimal("2.00")

    # A recorded failure permits retry even while the preceding success is fresh.
    source.outcomes = [failure()]
    store.record_failure(
        key=KEY, completed_at=NOW, error_message="retry", http_status=404
    )
    source.outcomes = [success(response(days=[day()]))]
    asyncio.run(app.update(key=KEY))
    second = store.check(key=KEY)
    assert second is not None and second.last_success is not None
    assert second.data_revision == first.data_revision
    rows = store.history(key=KEY, oldest=date(2026, 12, 1), newest=date(2026, 12, 31))
    assert rows[0].average == 100.005
    assert rows[0].source_attempt_id == second.last_success.attempt_id

    store.record_failure(
        key=KEY, completed_at=NOW, error_message="retry", http_status=404
    )
    source.outcomes = [success(response())]
    asyncio.run(app.update(key=KEY))
    assert (
        store.history(key=KEY, oldest=date(2026, 12, 1), newest=date(2026, 12, 31))
        == rows
    )
    assert store.prune_attempts(now=Instant("2027-02-01T00:00:00Z")) >= 1
    assert (
        store.history(key=KEY, oldest=date(2026, 12, 1), newest=date(2026, 12, 31))
        == rows
    )
    assert store.rolling_summary(key=KEY) is not None


def test_failure_retains_history_and_exposes_server_error(store: HistoryStore) -> None:
    """A failed request keeps previous data and reports ESI's error detail."""
    source = Source([success(response(days=[day()]))])
    app = service(store, source)
    asyncio.run(app.update(key=KEY))
    before = store.rolling_summary(key=KEY)
    store.record_failure(
        key=KEY, completed_at=NOW, error_message="retry", http_status=404
    )
    source.outcomes = [failure()]
    result = asyncio.run(app.update(key=KEY))
    check = store.check(key=KEY)
    assert result.outcome == "failed"
    assert result.http_status == 404
    assert check is not None and check.latest_attempt.http_status == 404
    assert "Type not found" in (check.latest_attempt.error_message or "")
    assert store.rolling_summary(key=KEY) == before


@pytest.mark.parametrize(
    "days",
    [
        [day(average=float("inf"))],
        [day(average=float("nan"))],
        [day(average=-1.0)],
        [day(volume=-1)],
        [day(), day()],
    ],
)
def test_invalid_response_is_not_persisted(
    store: HistoryStore, days: list[MarketHistory_Day]
) -> None:
    """Reject invalid daily values and duplicate dates before changing history."""
    result = asyncio.run(
        service(store, Source([success(response(days=days))])).update(key=KEY)
    )
    assert result.outcome == "failed"
    check = store.check(key=KEY)
    assert check is not None and check.last_success is None
    assert store.rolling_summary(key=KEY) is None


@pytest.mark.parametrize("kind", ["missing", "duplicate", "unexpected"])
def test_batch_reconciles_source_results(store: HistoryStore, kind: str) -> None:
    """Never silently accept missing, repeated, or unexpected pair results."""
    if kind == "missing":
        results = [success(response(type_id=34))]
    elif kind == "duplicate":
        results = [success(response(type_id=34)), success(response(type_id=34))]
    else:
        results = [success(response(type_id=99))]
    with pytest.raises(BatchUpdateError) as caught:
        asyncio.run(
            service(store, Source(results)).update_region(
                region_id=1, type_ids=[34, 35]
            )
        )
    expected_completed = [] if kind == "unexpected" else [34]
    expected_unresolved = [34, 35] if kind == "unexpected" else [35]
    assert [item.key.type_id for item in caught.value.completed] == expected_completed
    assert [key.type_id for key in caught.value.unresolved] == expected_unresolved
    assert store.check(key=HistoryKey(region_id=1, type_id=99)) is None


def test_freshness_and_static_validation(store: HistoryStore) -> None:
    """Skip fresh pairs and invalid static IDs without making ESI requests."""
    source = Source([success(response())])
    app = service(store, source)
    asyncio.run(app.update(key=KEY))
    assert asyncio.run(app.update(key=KEY)).outcome == "fresh"
    assert (
        asyncio.run(app.update(key=HistoryKey(region_id=1, type_id=999))).outcome
        == "invalid"
    )
    assert len(source.requests) == 1


@pytest.mark.parametrize("legacy", [False, True])
def test_reject_foreign_database_without_modification(
    tmp_path: Path, legacy: bool
) -> None:
    """Never initialize the new schema in an unrelated existing database."""
    path = tmp_path / "foreign.sqlite"
    with sqlite3.connect(path) as con:
        if legacy:
            schema = (
                files("pfmsoft.eve_argus.market_history")
                .joinpath("table_definitions.sql")
                .read_text(encoding="utf-8")
            )
            con.executescript(schema)
        else:
            con.execute("CREATE TABLE unrelated (id INTEGER)")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="database"):
        with HistoryStore(database=path):
            pass
    assert path.read_bytes() == before


def test_overlapping_updates_are_rejected_and_gate_released(
    store: HistoryStore,
) -> None:
    """Do not queue a concurrent update, and release the gate on cancellation."""
    entered = asyncio.Event()
    release = asyncio.Event()

    class WaitingSource(Source):
        @asynccontextmanager
        async def market_histories(
            self, *, region_id: int, type_ids: set[int]
        ) -> AsyncGenerator[AsyncIterator[FetchOutcome[MarketHistoryResponse]]]:
            """Keep the request open until released."""

            async def values() -> AsyncIterator[FetchOutcome[MarketHistoryResponse]]:
                entered.set()
                await release.wait()
                yield success(response())

            yield values()

    app = service(store, WaitingSource([]))

    async def run() -> None:
        task = asyncio.create_task(app.update(key=KEY))
        await entered.wait()
        with pytest.raises(UpdateInProgressError):
            await app.update(key=KEY)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        assert (await app.update(key=KEY)).outcome == "updated"

    asyncio.run(run())


@pytest.mark.parametrize(
    ("received", "expected"),
    [
        ("2026-12-30T10:59:59Z", date(2026, 12, 28)),
        ("2026-12-30T11:00:00Z", date(2026, 12, 29)),
        ("2026-12-30T11:00:01Z", date(2026, 12, 29)),
    ],
)
def test_summary_downtime_boundary(
    store: HistoryStore, received: str, expected: date
) -> None:
    """Include the current downtime exactly at 11:00 UTC."""
    value = response()
    value.metadata.received_at = received
    asyncio.run(service(store, Source([success(value)])).update(key=KEY))
    result = store.rolling_summary(key=KEY)
    assert result is not None and result.start == expected


def test_missing_expiry_is_a_failed_attempt(store: HistoryStore) -> None:
    """A missing expiry cannot advance successful freshness."""
    value = response()
    value.metadata.expires_at = None
    result = asyncio.run(service(store, Source([success(value)])).update(key=KEY))
    assert result.outcome == "failed"
    assert "expiry" in (result.reason or "")
    state = store.check(key=KEY)
    assert state is not None and state.last_success is None
    assert store.rolling_summary(key=KEY) is None


def test_summary_failure_rolls_back_daily_changes(
    store: HistoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Do not publish rows or freshness when summary generation fails."""
    source = Source([success(response(days=[day()]))])
    app = service(store, source)
    asyncio.run(app.update(key=KEY))
    before = store.rolling_summary(key=KEY)
    state = store.check(key=KEY)
    assert state is not None and state.last_success is not None
    store.record_failure(
        key=KEY, completed_at=NOW, error_message="retry", http_status=404
    )
    source.outcomes = [success(response(days=[day(average=111.0)]))]

    def fail_summary(*args: object, **kwargs: object) -> None:
        raise ValueError("summary failed")

    monkeypatch.setattr(store, "calculate_summary", fail_summary)
    result = asyncio.run(app.update(key=KEY))
    after = store.check(key=KEY)
    assert result.outcome == "failed"
    assert after is not None and after.last_success == state.last_success
    assert after.data_revision == state.data_revision
    assert store.rolling_summary(key=KEY) == before
    assert (
        store.history(key=KEY, oldest=date(2026, 12, 29), newest=date(2026, 12, 29))[
            0
        ].average
        == 100.005
    )


def test_on_demand_summary_and_revision_for_correction(store: HistoryStore) -> None:
    """Calculate other windows without replacing the stored rolling summary."""
    source = Source([success(response(days=[day()]))])
    app = service(store, source)
    asyncio.run(app.update(key=KEY))
    before = store.rolling_summary(key=KEY)
    state = store.check(key=KEY)
    assert state is not None
    summary = store.calculate_summary(
        key=KEY, oldest=date(2026, 12, 28), newest=date(2026, 12, 29)
    )
    assert summary is not None and summary.missing == 1
    assert summary.volume == Decimal("10.00")
    assert store.rolling_summary(key=KEY) == before
    store.record_failure(
        key=KEY, completed_at=NOW, error_message="retry", http_status=404
    )
    source.outcomes = [success(response(days=[day(average=111.0)]))]
    asyncio.run(app.update(key=KEY))
    changed = store.check(key=KEY)
    assert changed is not None and changed.data_revision == state.data_revision + 1
    assert store.rolling_summary(key=KEY) != before
    with pytest.raises(ValueError, match="oldest"):
        store.calculate_summary(
            key=KEY, oldest=date(2026, 12, 30), newest=date(2026, 12, 29)
        )


def test_nonempty_response_keeps_omitted_dates_and_their_provenance(
    store: HistoryStore,
) -> None:
    """Update returned dates without deleting omitted dates or their provenance."""
    source = Source([success(response(days=[day("2026-12-28"), day()]))])
    app = service(store, source)
    asyncio.run(app.update(key=KEY))
    before = store.history(
        key=KEY, oldest=date(2026, 12, 28), newest=date(2026, 12, 29)
    )
    store.record_failure(
        key=KEY, completed_at=NOW, error_message="retry", http_status=404
    )
    source.outcomes = [success(response(days=[day(average=111.0)]))]
    asyncio.run(app.update(key=KEY))
    after = store.history(key=KEY, oldest=date(2026, 12, 28), newest=date(2026, 12, 29))
    assert after[0] == before[0]
    assert after[1].average == 111.0
    assert after[1].source_attempt_id != before[1].source_attempt_id


def test_zero_volume_day_has_no_weighted_price(store: HistoryStore) -> None:
    """Keep an observed zero-volume day distinct from a missing day."""
    app = service(store, Source([success(response(days=[day(volume=0)]))]))
    asyncio.run(app.update(key=KEY))
    result = store.rolling_summary(key=KEY)
    assert result is not None
    assert result.missing == 9
    assert result.average == Decimal("0.00")
    assert result.volume == Decimal("0.00")


def test_service_works_with_real_esi_source(store: HistoryStore) -> None:
    """Consume the ESI source's actual typed streaming interface."""
    link = StubEveLink(
        lambda request, index: successful_result(
            request,
            [
                {
                    "date": "2026-11-18",
                    "average": 5.0,
                    "highest": 6.0,
                    "lowest": 4.0,
                    "volume": 10,
                    "order_count": 1,
                }
            ],
            input_index=index,
        )
    )
    app = HistoryService(
        store=store,
        static=cast(ArgusSnapshot, Static()),
        esi=EsiSource(cast(EveLink, link)),
        clock=lambda: NOW,
    )
    assert asyncio.run(app.update(key=KEY)).outcome == "updated"
    summary = store.rolling_summary(key=KEY)
    assert summary is not None and summary.average == Decimal("5.00")
    assert link.job is not None and link.job.closed


def test_real_esi_source_failure_preserves_http_details(store: HistoryStore) -> None:
    """Extract status and sanitized server error from the real ESI source."""

    def result_for(request: EsiRequest, index: int) -> EsiResult:
        raw = failure().raw_result
        raw.request = request_record(request)
        raw.input_index = index
        return raw

    link = StubEveLink(result_for)
    app = HistoryService(
        store=store,
        static=cast(ArgusSnapshot, Static()),
        esi=EsiSource(cast(EveLink, link)),
        clock=lambda: NOW,
    )
    result = asyncio.run(app.update(key=KEY))
    assert result.outcome == "failed" and result.http_status == 404
    assert "Type not found" in (result.reason or "")


def test_batch_deduplicates_before_fetching(store: HistoryStore) -> None:
    """Submit each valid pair only once and report each distinct pair."""
    source = Source([success(response(type_id=34)), success(response(type_id=35))])
    report = asyncio.run(
        service(store, source).update_region(region_id=1, type_ids=[34, 34, 35, 999])
    )
    assert source.requests == [{34, 35}]
    assert {(item.key.type_id, item.outcome) for item in report.results} == {
        (34, "updated"),
        (35, "updated"),
        (999, "invalid"),
    }


def test_terminal_source_error_reports_committed_and_pending(
    store: HistoryStore,
) -> None:
    """Keep earlier pair commits and expose unresolved pairs on a terminal error."""

    class TerminalSource(Source):
        @asynccontextmanager
        async def market_histories(
            self, *, region_id: int, type_ids: set[int]
        ) -> AsyncGenerator[AsyncIterator[FetchOutcome[MarketHistoryResponse]]]:
            """Produce one result followed by a terminal error."""

            async def values() -> AsyncIterator[FetchOutcome[MarketHistoryResponse]]:
                yield success(response(type_id=34))
                raise EveLinkJobError(EsiError(code="job", message="job failed"))

            yield values()

    with pytest.raises(BatchUpdateError) as caught:
        asyncio.run(
            service(store, TerminalSource([])).update_region(
                region_id=1, type_ids=[34, 35]
            )
        )
    assert [item.key.type_id for item in caught.value.completed] == [34]
    assert caught.value.unresolved == (HistoryKey(region_id=1, type_id=35),)
    assert store.check(key=KEY) is not None
    assert store.check(key=HistoryKey(region_id=1, type_id=35)) is None


def test_expiry_boundary_is_stale(store: HistoryStore) -> None:
    """An update at the exact source expiry requests the pair again."""
    source = Source([success(response())])
    asyncio.run(service(store, source).update(key=KEY))
    app = HistoryService(
        store=store,
        static=cast(ArgusSnapshot, Static()),
        esi=cast(EsiSource, source),
        clock=lambda: Instant("2026-12-31T11:05:00Z"),
    )
    assert asyncio.run(app.update(key=KEY)).outcome == "updated"
    assert source.requests == [{34}, {34}]


def test_gate_is_shared_between_stores_for_the_same_file(tmp_path: Path) -> None:
    """Reject overlapping service instances that opened the same database."""
    path = tmp_path / "shared.sqlite"
    entered = asyncio.Event()
    release = asyncio.Event()

    class WaitingSource(Source):
        @asynccontextmanager
        async def market_histories(
            self, *, region_id: int, type_ids: set[int]
        ) -> AsyncGenerator[AsyncIterator[FetchOutcome[MarketHistoryResponse]]]:
            """Keep the request open."""

            async def values() -> AsyncIterator[FetchOutcome[MarketHistoryResponse]]:
                entered.set()
                await release.wait()
                yield success(response())

            yield values()

    with HistoryStore(database=path) as first, HistoryStore(database=path) as second:
        app1, app2 = service(first, WaitingSource([])), service(second, Source([]))

        async def run() -> None:
            task = asyncio.create_task(app1.update(key=KEY))
            await entered.wait()
            with pytest.raises(UpdateInProgressError):
                await app2.update(key=KEY)
            release.set()
            await task

        asyncio.run(run())


def test_closed_store_fails_explicitly(tmp_path: Path) -> None:
    """Closed stores reject reads and updates."""
    result = HistoryStore(database=tmp_path / "history.sqlite")
    with result:
        pass
    with pytest.raises(RuntimeError, match="closed"):
        result.check(key=KEY)
    with pytest.raises(RuntimeError, match="closed"):
        asyncio.run(service(result, Source([])).update(key=KEY))


def test_static_source_error_is_not_an_invalid_id(store: HistoryStore) -> None:
    """Propagate static-source errors without recording an ESI attempt."""

    class BrokenStatic(Static):
        def regions(self) -> dict[int, object]:
            raise ValueError("static data unavailable")

    source = Source([success(response())])
    app = HistoryService(
        store=store,
        static=cast(ArgusSnapshot, BrokenStatic()),
        esi=cast(EsiSource, source),
        clock=lambda: NOW,
    )
    with pytest.raises(ValueError, match="static data unavailable"):
        asyncio.run(app.update(key=KEY))
    assert store.check(key=KEY) is None
    assert not source.requests
    assert asyncio.run(service(store, source).update(key=KEY)).outcome == "updated"


def test_reject_incompatible_database_version_without_modification(
    tmp_path: Path,
) -> None:
    """Do not modify a database with an unsupported version."""
    path = tmp_path / "history.sqlite"
    with HistoryStore(database=path):
        pass
    with sqlite3.connect(path) as con:
        con.execute("PRAGMA user_version=2")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="incompatible"):
        with HistoryStore(database=path):
            pass
    assert path.read_bytes() == before


@pytest.mark.parametrize("table", ["history_day", "history_summary"])
def test_invalid_provenance_is_reported(store: HistoryStore, table: str) -> None:
    """Do not treat a failed attempt as a successful data source."""
    app = service(store, Source([success(response(days=[day()]))]))
    asyncio.run(app.update(key=KEY))
    store.record_failure(
        key=KEY, completed_at=NOW, error_message="failed", http_status=404
    )
    state = store.check(key=KEY)
    assert state is not None
    with store._connection:
        store._connection.execute(
            f"UPDATE {table} SET source_attempt_id=? WHERE region_id=? AND type_id=?",
            (state.latest_attempt.attempt_id, KEY.region_id, KEY.type_id),
        )
    with pytest.raises(ValueError, match="provenance"):
        if table == "history_day":
            store.history(key=KEY, oldest=date(2026, 12, 1), newest=date(2026, 12, 31))
        else:
            store.rolling_summary(key=KEY)


def test_on_demand_summary_uses_one_read_snapshot(
    store: HistoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Do not combine a previous revision with rows from a later commit."""
    app = service(store, Source([success(response(days=[day()]))]))
    asyncio.run(app.update(key=KEY))
    store._connection.execute("PRAGMA journal_mode=WAL")
    original = store.check
    with HistoryStore(database=store.database) as other:

        def check_then_update(*, key: HistoryKey) -> object:
            state = original(key=key)
            other.accept_response(
                response=response(days=[day(average=111.0)]),
                completed_at=NOW,
                http_status=200,
            )
            return state

        monkeypatch.setattr(store, "check", check_then_update)
        result = store.calculate_summary(
            key=KEY, oldest=date(2026, 12, 29), newest=date(2026, 12, 29)
        )
    assert result is not None
    assert result.data_revision == 1
    assert result.average == Decimal("100.00")
