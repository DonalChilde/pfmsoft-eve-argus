"""Regional accounting and observer boundaries for the new history workflow."""

import asyncio
from collections.abc import Callable
from unittest.mock import AsyncMock, Mock

import pytest
from pfmsoft.eve_link import ProgressSnapshot

from pfmsoft.eve_argus.application import market_history as operation
from pfmsoft.eve_argus.application.market_history_selection import (
    HistoryRegionSelection,
    HistorySelectionRequest,
    SelectionMode,
)
from pfmsoft.eve_argus.market_history_new import (
    BatchUpdateError,
    HistoryKey,
    UpdateResult,
)


@pytest.mark.parametrize("unresolved", [True, False])
def test_batch_error_preserves_totals_and_continues_regions(
    monkeypatch: pytest.MonkeyPatch,
    *,
    unresolved: bool,
) -> None:
    """A batch error counts completed pairs once and never replays events."""
    selection = Mock()
    selection.request = HistorySelectionRequest(
        region_ids=(1, 1, 2), mode=SelectionMode.EXPLICIT, type_ids=frozenset({34, 35})
    )
    resolve = AsyncMock(return_value=HistoryRegionSelection(type_ids={34, 35}))
    monkeypatch.setattr(operation, "resolve_history_region", resolve)
    service = Mock()
    calls: list[int] = []

    async def update(
        *,
        region_id: int,
        type_ids: set[int],
        on_result: Callable[[UpdateResult], None],
        on_progress: Callable[[ProgressSnapshot], None] | None,
    ) -> None:
        calls.append(region_id)
        results = [
            UpdateResult(
                key=HistoryKey(region_id=region_id, type_id=34), outcome="updated"
            )
        ]
        if region_id == 2 or not unresolved:
            results.append(
                UpdateResult(
                    key=HistoryKey(region_id=region_id, type_id=35), outcome="fresh"
                )
            )
        for result in results:
            on_result(result)
        if region_id == 1:
            raise BatchUpdateError(
                "stream failed",
                completed=tuple(results),
                unresolved=(HistoryKey(region_id=1, type_id=35),) if unresolved else (),
            )

    service.update_region = update
    events: list[operation.HistoryEvent] = []
    result = asyncio.run(
        operation.fetch_history(
            service=service, esi=Mock(), selection=selection, on_event=events.append
        )
    )
    assert calls == [1, 2]
    assert result.failed
    assert result.totals.selected == 4
    assert result.totals.updated == 2
    assert result.totals.fresh == (1 if unresolved else 2)
    assert result.totals.unresolved == int(unresolved)
    assert len(
        [event for event in events if isinstance(event, operation.HistoryPairOutcome)]
    ) == (3 if unresolved else 4)


def test_observer_failure_stops_before_later_regions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A RuntimeError from presentation is not a regional discovery failure."""
    from pfmsoft.eve_argus.esi_source.errors import ObserverError

    selection = Mock()
    selection.request = HistorySelectionRequest(
        region_ids=(1, 2), mode=SelectionMode.ACTIVE
    )
    resolve = AsyncMock()
    monkeypatch.setattr(operation, "resolve_history_region", resolve)

    def observer(_event: operation.HistoryEvent) -> None:
        raise RuntimeError("console failed")

    with pytest.raises(ObserverError, match="console failed"):
        asyncio.run(
            operation.fetch_history(
                service=Mock(), esi=Mock(), selection=selection, on_event=observer
            )
        )
    resolve.assert_not_awaited()


def test_discovery_failure_does_not_add_unknown_pair_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Later regions run while discovery failures remain separate from totals."""
    from pfmsoft.eve_argus.esi_source.errors import EsiSourceError

    selection = Mock()
    selection.request = HistorySelectionRequest(
        region_ids=(1, 2), mode=SelectionMode.ACTIVE
    )
    resolve = AsyncMock(
        side_effect=[
            EsiSourceError("discovery unavailable"),
            HistoryRegionSelection(type_ids=set()),
        ]
    )
    monkeypatch.setattr(operation, "resolve_history_region", resolve)
    service = Mock()
    service.update_region = AsyncMock()
    result = asyncio.run(
        operation.fetch_history(service=service, esi=Mock(), selection=selection)
    )
    assert result.failed
    assert result.totals.selected == 0
    assert [region.region_id for region in result.regions] == [2]
    assert [failure.region_id for failure in result.discovery_failures] == [1]


def test_failed_event_observer_is_not_reinvoked_during_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Terminal source progress cannot call a failed application observer again."""
    from pfmsoft.eve_argus.esi_source.errors import ObserverError

    selection = Mock()
    selection.request = HistorySelectionRequest(
        region_ids=(1, 2), mode=SelectionMode.EXPLICIT, type_ids=frozenset({34})
    )
    monkeypatch.setattr(
        operation,
        "resolve_history_region",
        AsyncMock(return_value=HistoryRegionSelection(type_ids={34})),
    )
    service = Mock()
    calls: list[operation.HistoryEvent] = []

    def observer(event: operation.HistoryEvent) -> None:
        calls.append(event)
        if isinstance(event, operation.HistoryPairOutcome):
            raise RuntimeError("presentation failed")

    async def update(
        *,
        region_id: int,
        type_ids: set[int],
        on_result: Callable[[UpdateResult], None],
        on_progress: Callable[[ProgressSnapshot], None] | None,
    ) -> None:
        try:
            on_result(
                UpdateResult(
                    key=HistoryKey(region_id=region_id, type_id=34), outcome="updated"
                )
            )
        except ObserverError:
            assert on_progress is not None
            on_progress(ProgressSnapshot(state="cancelled"))
            raise

    service.update_region = update
    with pytest.raises(ObserverError, match="presentation failed"):
        asyncio.run(
            operation.fetch_history(
                service=service, esi=Mock(), selection=selection, on_event=observer
            )
        )
    assert isinstance(calls[-1], operation.HistoryPairOutcome)
    assert all(event.region_id == 1 for event in calls)
