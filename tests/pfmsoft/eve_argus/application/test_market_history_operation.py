"""Tests for reusable regional market-history fetching."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from pfmsoft.eve_argus.fetch_esi import market_history_bulk
from pfmsoft.eve_argus.fetch_esi.update import UpdateResult, UpdateStatus


@pytest.mark.parametrize(
    "discovery_error",
    [ValueError("unavailable"), OSError("unavailable"), RuntimeError("unavailable")],
)
def test_selected_fetch_resolves_each_region_and_reports_discovery_failures(
    monkeypatch: pytest.MonkeyPatch, discovery_error: Exception
) -> None:
    """Discovery failures remain visible while later regions use their own IDs."""
    from pfmsoft.eve_argus.application import market_history as operation
    from pfmsoft.eve_argus.application.market_history_selection import (
        HistoryRegionSelection,
        HistorySelectionRequest,
        HistoryStaticSelection,
        SelectionMode,
    )

    static = HistoryStaticSelection(
        release_id="release",
        request=HistorySelectionRequest(
            region_ids=(200, 200, 100, 300), mode=SelectionMode.ACTIVE
        ),
        regions={},
        types={},
        selected_ids=set(),
        excluded_ids=set(),
        unpublished_ids=set(),
        market_ids=set(),
        industry_ids=set(),
        language="de",
    )
    order: list[tuple[str, int]] = []
    languages: list[object] = []

    async def resolve(
        _selection: HistoryStaticSelection, *, region_id: int, **_kwargs: object
    ) -> HistoryRegionSelection:
        order.append(("discover", region_id))
        if region_id == 200:
            raise discovery_error
        return HistoryRegionSelection(type_ids={10} if region_id == 100 else set())

    async def update(
        *_args: object, region_id: int, **_kwargs: object
    ) -> UpdateResult[object]:
        order.append(("update", region_id))
        languages.append(_kwargs.get("language"))
        return UpdateResult(status=UpdateStatus.SKIPPED, previous_state=None)

    monkeypatch.setattr(operation, "resolve_history_region", resolve)
    monkeypatch.setattr(market_history_bulk, "update_market_history", update)
    events: list[operation.SelectedMarketHistoryEvent] = []
    result = asyncio.run(
        operation.fetch_selected_market_history(
            Mock(), selection=static, worker_count=1, on_event=events.append
        )
    )

    assert order == [
        ("discover", 200),
        ("discover", 100),
        ("update", 100),
        ("discover", 300),
    ]
    assert [failure.region_id for failure in result.discovery_failures] == [200]
    assert str(result.discovery_failures[0].error) == "unavailable"
    assert [region.region_id for region in result.regions] == [100, 300]
    assert [region.selection.type_ids for region in result.regions] == [{10}, set()]
    assert [region.summary.skipped for region in result.regions] == [1, 0]
    assert result.totals.skipped == 1
    assert languages == ["de"]
    assert [
        type(event)
        for event in events
        if isinstance(
            event,
            (
                operation.MarketHistoryDiscoveryStarted,
                operation.MarketHistoryDiscoveryFailed,
                operation.MarketHistorySelectionResolved,
            ),
        )
    ] == [
        operation.MarketHistoryDiscoveryStarted,
        operation.MarketHistoryDiscoveryFailed,
        operation.MarketHistoryDiscoveryStarted,
        operation.MarketHistorySelectionResolved,
        operation.MarketHistoryDiscoveryStarted,
        operation.MarketHistorySelectionResolved,
    ]


@pytest.mark.parametrize(
    ("workers", "limit", "stale"), [(0, 1, 0), (1, 0, 0), (1, 1, -1)]
)
def test_selected_fetch_validates_execution_before_discovery(
    monkeypatch: pytest.MonkeyPatch, workers: int, limit: int, stale: int
) -> None:
    """Invalid options fail before active discovery or any updates."""
    from pfmsoft.eve_argus.application import market_history as operation
    from pfmsoft.eve_argus.application.market_history_selection import (
        HistorySelectionRequest,
        HistoryStaticSelection,
        SelectionMode,
    )

    static = HistoryStaticSelection(
        release_id="release",
        request=HistorySelectionRequest(region_ids=(100,), mode=SelectionMode.ACTIVE),
        regions={},
        types={},
        selected_ids=set(),
        excluded_ids=set(),
        unpublished_ids=set(),
        market_ids=set(),
        industry_ids=set(),
    )
    resolve = AsyncMock()
    monkeypatch.setattr(operation, "resolve_history_region", resolve)
    with pytest.raises(ValueError):
        asyncio.run(
            operation.fetch_selected_market_history(
                Mock(),
                selection=static,
                worker_count=workers,
                failure_limit=limit,
                stale_after_days=stale,
            )
        )
    resolve.assert_not_awaited()


def test_selected_fetch_propagates_unexpected_discovery_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unexpected exceptions are not converted into successful regional results."""
    from pfmsoft.eve_argus.application import market_history as operation
    from pfmsoft.eve_argus.application.market_history_selection import (
        HistorySelectionRequest,
        HistoryStaticSelection,
        SelectionMode,
    )

    static = Mock(spec=HistoryStaticSelection)
    static.request = HistorySelectionRequest(
        region_ids=(100, 200), mode=SelectionMode.ACTIVE
    )
    resolve = AsyncMock(side_effect=TypeError("unexpected"))
    monkeypatch.setattr(operation, "resolve_history_region", resolve)
    with pytest.raises(TypeError, match="unexpected"):
        asyncio.run(operation.fetch_selected_market_history(Mock(), selection=static))
    resolve.assert_awaited_once()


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
