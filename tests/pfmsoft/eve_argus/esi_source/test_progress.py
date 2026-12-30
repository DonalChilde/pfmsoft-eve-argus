"""Progress observation at the ESI source boundary."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import cast

import pytest
from pfmsoft.eve_link import EsiResult, EveLink, ProgressSnapshot

from pfmsoft.eve_argus.esi_source import EsiSource, ObserverError, requests
from pfmsoft.eve_argus.esi_source.errors import EsiInputError
from tests.pfmsoft.eve_argus.esi_source.conftest import successful_result


class ProgressJob:
    """Provide one delayed result and observable cleanup."""

    def __init__(self) -> None:
        """Set up a controllable job and its result."""
        self.ready = asyncio.Event()
        self.release = asyncio.Event()
        self.closed = False
        self.consumers = 0
        self.terminal_error: Exception | None = None
        self.request = requests.market_history(region_id=1, type_id=2)

    @property
    def progress(self) -> ProgressSnapshot:
        """Return a snapshot reflecting job state."""
        return ProgressSnapshot(
            state="cancelled" if self.closed else "running",
            total=None,
            cache_hits=1 if self.release.is_set() else 0,
            pages_completed=2 if self.release.is_set() else 0,
        )

    async def __aenter__(self) -> ProgressJob:
        """Enter the job context."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Record completed cleanup."""
        self.closed = True

    async def results(self) -> AsyncIterator[EsiResult]:
        """Yield one result when released."""
        self.consumers += 1
        self.ready.set()
        await self.release.wait()
        if self.terminal_error is not None:
            raise self.terminal_error
        yield successful_result(self.request, [])


class ProgressLink:
    """Return the same controlled job for source calls."""

    def __init__(self, job: ProgressJob) -> None:
        """Store the controlled job."""
        self.job = job

    def run(self, requests: object) -> ProgressJob:
        """Return the controlled job."""
        return self.job


def test_progress_initial_periodic_terminal_and_single_consumer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report unknown totals and job counters without consuming results twice."""
    job = ProgressJob()
    source = EsiSource(cast(EveLink, ProgressLink(job)))
    snapshots: list[ProgressSnapshot] = []
    intervals: list[float] = []
    waiting = asyncio.Event()
    tick = asyncio.Event()

    async def controlled_sleep(delay: float) -> None:
        intervals.append(delay)
        waiting.set()
        await tick.wait()
        tick.clear()

    monkeypatch.setattr(
        "pfmsoft.eve_argus.esi_source.source.asyncio.sleep", controlled_sleep
    )

    async def run() -> None:
        async def consume() -> None:
            async with source.fetch_many((), on_progress=snapshots.append) as stream:
                assert len([result async for result in stream]) == 1

        task = asyncio.create_task(consume())
        await job.ready.wait()
        await waiting.wait()
        waiting.clear()
        tick.set()
        await waiting.wait()
        job.release.set()
        await task

    asyncio.run(run())
    assert len(snapshots) >= 3
    assert snapshots[0].state == "running" and snapshots[0].total is None
    assert snapshots[-1].state == "cancelled"
    assert snapshots[-1].cache_hits == 1 and snapshots[-1].pages_completed == 2
    assert intervals == [0.25, 0.25]
    assert job.consumers == 1 and job.closed


@pytest.mark.parametrize("endpoint", ["raw", "histories", "types"])
def test_progress_is_forwarded_to_supported_endpoints(endpoint: str) -> None:
    """Forward callbacks through all three higher-level entry points."""
    job = ProgressJob()
    job.release.set()
    if endpoint == "types":
        job.request = requests.market_types(region_id=1)
    source = EsiSource(cast(EveLink, ProgressLink(job)))
    snapshots: list[ProgressSnapshot] = []

    async def run() -> None:
        if endpoint == "raw":
            await source.fetch_raw(
                requests.market_history(region_id=1, type_id=2),
                on_progress=snapshots.append,
            )
        elif endpoint == "histories":
            async with source.market_histories(
                region_id=1, type_ids={2}, on_progress=snapshots.append
            ) as outcomes:
                _ = [outcome async for outcome in outcomes]
        else:
            result = await source.market_types(
                region_id=1, on_progress=snapshots.append
            )
            assert result.type_ids == []

    asyncio.run(run())
    assert [snapshot.state for snapshot in snapshots] == ["running", "cancelled"]


def test_monitor_failure_interrupts_consumer_and_is_not_reinvoked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stop promptly and retain the original callback error as the cause."""
    monkeypatch.setattr("pfmsoft.eve_argus.esi_source.source._PROGRESS_INTERVAL", 0.01)
    job = ProgressJob()
    source = EsiSource(cast(EveLink, ProgressLink(job)))
    calls = 0
    failure = EsiInputError("observer failed")

    def report(snapshot: ProgressSnapshot) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise failure

    async def run() -> None:
        async with source.fetch_many((), on_progress=report) as stream:
            await anext(stream)

    with pytest.raises(ObserverError) as exc_info:
        asyncio.run(asyncio.wait_for(run(), 1))
    assert exc_info.value.__cause__ is failure
    assert calls == 2 and job.closed and job.consumers == 1


@pytest.mark.parametrize("fail_at", [1, 2])
def test_initial_and_terminal_observer_failure(fail_at: int) -> None:
    """Wrap observer errors once, close the job, and retain the original cause."""
    job = ProgressJob()
    job.release.set()
    source = EsiSource(cast(EveLink, ProgressLink(job)))
    failure = ValueError("observer failed")
    calls = 0

    def report(snapshot: ProgressSnapshot) -> None:
        nonlocal calls
        calls += 1
        if calls == fail_at:
            raise failure

    async def run() -> None:
        async with source.fetch_many((), on_progress=report) as stream:
            _ = [result async for result in stream]

    with pytest.raises(ObserverError, match="observer failed") as exc_info:
        asyncio.run(run())
    assert exc_info.value.__cause__ is failure
    assert calls == fail_at and job.closed


def test_absent_observer_does_not_read_progress() -> None:
    """Leave observation entirely disabled when no callback was supplied."""

    class NoProgressJob(ProgressJob):
        @property
        def progress(self) -> ProgressSnapshot:
            raise AssertionError("progress should not be read")

    job = NoProgressJob()
    job.release.set()
    source = EsiSource(cast(EveLink, ProgressLink(job)))

    async def run() -> None:
        async with source.fetch_many(()) as stream:
            _ = [result async for result in stream]

    asyncio.run(run())
    assert job.closed and job.consumers == 1


def test_monitor_failure_interrupts_caller_between_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stalled consumer is interrupted, not just a pending result read."""
    monkeypatch.setattr("pfmsoft.eve_argus.esi_source.source._PROGRESS_INTERVAL", 0.01)
    job = ProgressJob()
    source = EsiSource(cast(EveLink, ProgressLink(job)))
    calls = 0

    def report(snapshot: ProgressSnapshot) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("observer failed")

    async def run() -> None:
        async with source.fetch_many((), on_progress=report):
            await asyncio.Event().wait()

    with pytest.raises(ObserverError, match="observer failed"):
        asyncio.run(asyncio.wait_for(run(), 1))
    assert job.closed and calls == 2


def test_terminal_observer_failure_preserves_acquisition_failure() -> None:
    """Keep the original job failure and expose the observer failure diagnostic."""
    job = ProgressJob()
    job.release.set()
    job.terminal_error = RuntimeError("acquisition failed")
    source = EsiSource(cast(EveLink, ProgressLink(job)))

    def report(snapshot: ProgressSnapshot) -> None:
        if job.closed:
            raise ValueError("terminal observer failed")

    async def run() -> None:
        async with source.fetch_many((), on_progress=report) as stream:
            _ = [result async for result in stream]

    with pytest.raises(RuntimeError, match="acquisition failed") as exc_info:
        asyncio.run(run())
    assert "terminal observer failed" in "\n".join(exc_info.value.__notes__)
    assert job.closed


def test_monitor_and_cleanup_failures_preserve_both(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep cleanup failure primary even when a monitor failure interrupts it."""
    monkeypatch.setattr("pfmsoft.eve_argus.esi_source.source._PROGRESS_INTERVAL", 0.01)

    class FailingCleanupJob(ProgressJob):
        async def __aexit__(self, *args: object) -> None:
            await super().__aexit__(*args)
            raise RuntimeError("cleanup failed")

    job = FailingCleanupJob()
    source = EsiSource(cast(EveLink, ProgressLink(job)))
    calls = 0

    def report(snapshot: ProgressSnapshot) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ValueError("observer failed")

    async def run() -> None:
        async with source.fetch_many((), on_progress=report) as stream:
            await anext(stream)

    with pytest.raises(RuntimeError, match="cleanup failed") as exc_info:
        asyncio.run(asyncio.wait_for(run(), 1))
    assert "observer failed" in "\n".join(exc_info.value.__notes__)
    assert calls == 2 and job.closed


def test_cancellation_reports_after_cleanup_and_leaves_no_monitor() -> None:
    """Cancel acquisition and await monitor cleanup before returning."""
    job = ProgressJob()
    source = EsiSource(cast(EveLink, ProgressLink(job)))
    snapshots: list[ProgressSnapshot] = []

    async def run() -> None:
        async def consume() -> None:
            async with source.fetch_many((), on_progress=snapshots.append) as stream:
                await anext(stream)

        before = set(asyncio.all_tasks())
        task = asyncio.create_task(consume())
        await job.ready.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert set(asyncio.all_tasks()) == before

    asyncio.run(run())
    assert snapshots[-1].state == "cancelled" and job.closed


def test_cancellation_waits_for_job_cleanup_before_terminal_snapshot() -> None:
    """Do not capture terminal progress while job cleanup is still pending."""
    cleanup_started = asyncio.Event()
    finish_cleanup = asyncio.Event()

    class SlowCleanupJob(ProgressJob):
        async def __aexit__(self, *args: object) -> None:
            cleanup_started.set()
            await finish_cleanup.wait()
            await super().__aexit__(*args)

    job = SlowCleanupJob()
    source = EsiSource(cast(EveLink, ProgressLink(job)))
    snapshots: list[ProgressSnapshot] = []

    async def consume() -> None:
        async with source.fetch_many((), on_progress=snapshots.append) as stream:
            await anext(stream)

    async def run() -> None:
        task = asyncio.create_task(consume())
        await job.ready.wait()
        task.cancel()
        await cleanup_started.wait()
        assert not job.closed and snapshots[-1].state == "running"
        finish_cleanup.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert job.closed and snapshots[-1].state == "cancelled"
