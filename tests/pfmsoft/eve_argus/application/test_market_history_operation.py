"""Tests for reusable regional market-history fetching."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from pfmsoft.eve_argus.fetch_esi import market_history_bulk
from pfmsoft.eve_argus.fetch_esi.update import UpdateResult, UpdateStatus


def test_fetch_processes_regions_in_order_with_independent_failure_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A regional abort retains its result and does not stop the next region."""
    from pfmsoft.eve_argus.application.market_history import (
        MarketHistoryEvent,
        MarketHistoryPairCompleted,
        MarketHistoryRegionFinished,
        MarketHistoryRegionStarted,
        fetch_market_history,
    )

    resources = Mock()
    updater = AsyncMock(
        side_effect=[
            UpdateResult(
                status=UpdateStatus.FAILED,
                previous_state=None,
                failure_message="ESI unavailable",
            ),
            UpdateResult(status=UpdateStatus.SKIPPED, previous_state=None),
            UpdateResult(status=UpdateStatus.UPDATED, previous_state=None),
        ]
    )
    monkeypatch.setattr(market_history_bulk, "update_market_history", updater)
    events: list[MarketHistoryEvent] = []

    result = asyncio.run(
        fetch_market_history(
            resources,
            region_ids=(200, 200, 100),
            type_ids={10, 12},
            worker_count=1,
            failure_limit=1,
            stale_after_days=3,
            compatibility_date="2026-01-01",
            on_event=events.append,
        )
    )

    assert [region.region_id for region in result.regions] == [200, 100]
    assert result.regions[0].summary.aborted
    assert result.regions[0].summary.not_started == 1
    assert result.regions[1].summary.completed == 2
    assert (result.totals.failed, result.totals.skipped, result.totals.updated) == (
        1,
        1,
        1,
    )
    assert [type(event) for event in events] == [
        MarketHistoryRegionStarted,
        MarketHistoryPairCompleted,
        MarketHistoryRegionFinished,
        MarketHistoryRegionStarted,
        MarketHistoryPairCompleted,
        MarketHistoryPairCompleted,
        MarketHistoryRegionFinished,
    ]
    assert [call.kwargs["region_id"] for call in updater.await_args_list] == [
        200,
        100,
        100,
    ]
    assert all(
        call.kwargs["stale_after_days"] == 3
        and call.kwargs["compatibility_date"] == "2026-01-01"
        for call in updater.await_args_list
    )


@pytest.mark.parametrize(
    ("regions", "workers", "limit", "stale"),
    [((), 1, 1, 0), ((100,), 0, 1, 0), ((100,), 1, 0, 0), ((100,), 1, 1, -1)],
)
def test_fetch_rejects_invalid_options_before_processing(
    regions: tuple[int, ...], workers: int, limit: int, stale: int
) -> None:
    """Invalid options fail even when there are no selected types."""
    from pfmsoft.eve_argus.application.market_history import fetch_market_history

    resources = Mock()
    with pytest.raises(ValueError):
        asyncio.run(
            fetch_market_history(
                resources,
                region_ids=regions,
                type_ids=set(),
                worker_count=workers,
                failure_limit=limit,
                stale_after_days=stale,
            )
        )
    assert resources.mock_calls == []


def test_empty_selection_returns_zero_counts_without_fetching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty type selection succeeds without accessing ESI or the database."""
    from pfmsoft.eve_argus.application.market_history import fetch_market_history

    resources = Mock()
    updater = AsyncMock()
    monkeypatch.setattr(market_history_bulk, "update_market_history", updater)
    result = asyncio.run(
        fetch_market_history(resources, region_ids=(100,), type_ids=set())
    )
    assert result.regions[0].summary.total == 0
    assert result.totals.completed == 0
    updater.assert_not_awaited()
    assert resources.mock_calls == []


def test_external_cancellation_waits_for_worker_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancellation cleans active work and never starts the following region."""
    from pfmsoft.eve_argus.application.market_history import (
        MarketHistoryEvent,
        MarketHistoryRegionFinished,
        MarketHistoryRegionStarted,
        fetch_market_history,
    )

    events: list[MarketHistoryEvent] = []
    cleaned = False

    async def exercise() -> None:
        nonlocal cleaned
        started = asyncio.Event()

        async def update(*_args: object, **_kwargs: object) -> UpdateResult[object]:
            nonlocal cleaned
            try:
                started.set()
                await asyncio.Event().wait()
                raise AssertionError("Pending update should be cancelled.")
            finally:
                await asyncio.sleep(0)
                cleaned = True

        monkeypatch.setattr(market_history_bulk, "update_market_history", update)
        task = asyncio.create_task(
            fetch_market_history(
                Mock(), region_ids=(100, 200), type_ids={10}, on_event=events.append
            )
        )
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(exercise())

    assert cleaned
    assert [
        event.region_id
        for event in events
        if isinstance(event, MarketHistoryRegionStarted)
    ] == [100]
    assert not any(isinstance(event, MarketHistoryRegionFinished) for event in events)
