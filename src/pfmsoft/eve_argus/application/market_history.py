"""Reusable market-history updates for explicitly selected regions and types."""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass

from pfmsoft.eve_argus.eve_argus import EveArgusResources
from pfmsoft.eve_argus.fetch_esi import market_history_bulk as bulk
from pfmsoft.eve_argus.fetch_esi.market_history import MarketHistoryUpdateResult


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketHistoryRegionStarted:
    """A regional run is about to begin."""

    region_id: int
    type_count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketHistoryPairCompleted:
    """A regional type update completed."""

    region_id: int
    type_id: int
    update: MarketHistoryUpdateResult


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketHistoryRegionFinished:
    """A regional run completed or reached its failure limit."""

    region_id: int
    summary: bulk.MarketHistoryBulkResult


type MarketHistoryEvent = (
    MarketHistoryRegionStarted
    | MarketHistoryPairCompleted
    | MarketHistoryRegionFinished
)


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketHistoryFetchResult:
    """Ordered regional results and reconciled totals across all regions."""

    regions: tuple[MarketHistoryRegionFinished, ...]
    totals: bulk.MarketHistoryBulkResult


async def fetch_market_history(
    resources: EveArgusResources,
    *,
    region_ids: Sequence[int],
    type_ids: Collection[int],
    worker_count: int = bulk.MARKET_HISTORY_WORKER_COUNT,
    failure_limit: int = bulk.MARKET_HISTORY_FAILURE_LIMIT,
    stale_after_days: int | None = 6,
    compatibility_date: str | None = None,
    on_event: Callable[[MarketHistoryEvent], None] | None = None,
) -> MarketHistoryFetchResult:
    """Update explicit type IDs in each unique region, in region order.

    The caller owns and closes the entered resources. Each region has its own
    failure limit; an aborted region does not prevent subsequent regions from
    running. Completed writes remain committed on abort. Optional synchronous
    events report starts, completed pairs, and regional totals.

    No static-data validation or type discovery is performed. Cancellation
    propagates after in-flight workers finish cleanup.

    Raises:
        ValueError: If no regions are supplied or an execution limit is invalid.
    """
    if not region_ids:
        raise ValueError("Select at least one region.")
    if worker_count <= 0:
        raise ValueError("worker_count must be positive")
    if failure_limit <= 0:
        raise ValueError("failure_limit must be positive")
    if stale_after_days is not None and stale_after_days < 0:
        raise ValueError("stale_after_days must be nonnegative")

    selected_types = frozenset(type_ids)
    regions: list[MarketHistoryRegionFinished] = []
    totals = bulk.MarketHistoryBulkResult(total=0)
    for region_id in dict.fromkeys(region_ids):
        if on_event is not None:
            on_event(
                MarketHistoryRegionStarted(
                    region_id=region_id, type_count=len(selected_types)
                )
            )

        def report_pair(
            completed_region: int, type_id: int, update: MarketHistoryUpdateResult
        ) -> None:
            if on_event is not None:
                on_event(
                    MarketHistoryPairCompleted(
                        region_id=completed_region, type_id=type_id, update=update
                    )
                )

        if selected_types:
            summary = await bulk.update_market_histories(
                resources.esi_link,
                resources.market_history_db_connection,
                region_ids={region_id},
                type_ids=set(selected_types),
                on_result=report_pair,
                worker_count=worker_count,
                failure_limit=failure_limit,
                stale_after_days=stale_after_days,
                compatibility_date=compatibility_date,
            )
        else:
            summary = bulk.MarketHistoryBulkResult(total=0)
        finished = MarketHistoryRegionFinished(region_id=region_id, summary=summary)
        regions.append(finished)
        totals.total += summary.total
        totals.updated += summary.updated
        totals.skipped += summary.skipped
        totals.failed += summary.failed
        totals.cancelled += summary.cancelled
        totals.aborted |= summary.aborted
        if on_event is not None:
            on_event(finished)
    return MarketHistoryFetchResult(regions=tuple(regions), totals=totals)
