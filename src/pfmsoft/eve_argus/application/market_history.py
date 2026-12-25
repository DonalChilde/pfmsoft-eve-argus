"""Reusable market-history selection and regional updates."""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass

from pfmsoft.eve_argus.application.market_history_selection import (
    HistoryRegionSelection,
    HistoryStaticSelection,
    SelectionMode,
    resolve_history_region,
)
from pfmsoft.eve_argus.eve_argus import EveArgusResources
from pfmsoft.eve_argus.fetch_esi import market_history_bulk as bulk
from pfmsoft.eve_argus.fetch_esi.market_history import MarketHistoryUpdateResult
from pfmsoft.eve_argus.models.types import Language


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


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketHistoryDiscoveryStarted:
    """Active-type discovery is about to begin for a region."""

    region_id: int


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketHistoryDiscoveryFailed:
    """An active-type discovery failed without preventing later regions."""

    region_id: int
    error: ValueError | OSError | RuntimeError


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketHistorySelectionResolved:
    """A region's selection is ready to fetch."""

    region_id: int
    selection: HistoryRegionSelection


type SelectedMarketHistoryEvent = (
    MarketHistoryEvent
    | MarketHistoryDiscoveryStarted
    | MarketHistoryDiscoveryFailed
    | MarketHistorySelectionResolved
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SelectedMarketHistoryRegion:
    """Resolved selection and fetch summary for a processed region."""

    region_id: int
    selection: HistoryRegionSelection
    summary: bulk.MarketHistoryBulkResult


@dataclass(frozen=True, slots=True, kw_only=True)
class SelectedMarketHistoryResult:
    """Processed regions, discovery failures, and aggregate totals."""

    regions: tuple[SelectedMarketHistoryRegion, ...]
    discovery_failures: tuple[MarketHistoryDiscoveryFailed, ...]
    totals: bulk.MarketHistoryBulkResult


def _validate_execution_options(
    *, worker_count: int, failure_limit: int, stale_after_days: int | None
) -> None:
    if worker_count <= 0:
        raise ValueError("worker_count must be positive")
    if failure_limit <= 0:
        raise ValueError("failure_limit must be positive")
    if stale_after_days is not None and stale_after_days < 0:
        raise ValueError("stale_after_days must be nonnegative")


def _add_totals(
    totals: bulk.MarketHistoryBulkResult, summary: bulk.MarketHistoryBulkResult
) -> None:
    totals.total += summary.total
    totals.updated += summary.updated
    totals.skipped += summary.skipped
    totals.failed += summary.failed
    totals.cancelled += summary.cancelled
    totals.aborted |= summary.aborted


async def fetch_selected_market_history(
    resources: EveArgusResources,
    *,
    selection: HistoryStaticSelection,
    worker_count: int = bulk.MARKET_HISTORY_WORKER_COUNT,
    failure_limit: int = bulk.MARKET_HISTORY_FAILURE_LIMIT,
    stale_after_days: int | None = 6,
    compatibility_date: str | None = None,
    on_event: Callable[[SelectedMarketHistoryEvent], None] | None = None,
) -> SelectedMarketHistoryResult:
    """Resolve and fetch each unique region in order using caller-owned resources.

    The prepared selection holds copies from one release; no static lock is
    held during discovery or fetching. Active discovery `ValueError`, `OSError`,
    and `RuntimeError` failures are returned and emitted, and later regions
    still run. Other exceptions and cancellation propagate. Each fetched region
    has an independent failure limit. Optional synchronous events are emitted
    in processing order.

    Raises:
        ValueError: If no regions are selected or execution limits are invalid.
    """
    if not selection.request.region_ids:
        raise ValueError("Select at least one region.")
    _validate_execution_options(
        worker_count=worker_count,
        failure_limit=failure_limit,
        stale_after_days=stale_after_days,
    )
    regions: list[SelectedMarketHistoryRegion] = []
    failures: list[MarketHistoryDiscoveryFailed] = []
    totals = bulk.MarketHistoryBulkResult(total=0)
    for region_id in dict.fromkeys(selection.request.region_ids):
        if selection.request.mode is SelectionMode.ACTIVE:
            if on_event is not None:
                on_event(MarketHistoryDiscoveryStarted(region_id=region_id))
            try:
                selected = await resolve_history_region(
                    selection,
                    region_id=region_id,
                    esi_link=resources.esi_link,
                    compatibility_date=compatibility_date,
                )
            except (ValueError, OSError, RuntimeError) as error:
                failure = MarketHistoryDiscoveryFailed(region_id=region_id, error=error)
                failures.append(failure)
                if on_event is not None:
                    on_event(failure)
                continue
        else:
            selected = await resolve_history_region(selection, region_id=region_id)
        if on_event is not None:
            on_event(
                MarketHistorySelectionResolved(region_id=region_id, selection=selected)
            )
        result = await fetch_market_history(
            resources,
            region_ids=(region_id,),
            type_ids=selected.type_ids,
            worker_count=worker_count,
            failure_limit=failure_limit,
            stale_after_days=stale_after_days,
            compatibility_date=compatibility_date,
            language=selection.language,
            on_event=on_event,
        )
        regions.append(
            SelectedMarketHistoryRegion(
                region_id=region_id,
                selection=selected,
                summary=result.regions[0].summary,
            )
        )
        _add_totals(totals, result.totals)
    return SelectedMarketHistoryResult(
        regions=tuple(regions), discovery_failures=tuple(failures), totals=totals
    )


async def fetch_market_history(
    resources: EveArgusResources,
    *,
    region_ids: Sequence[int],
    type_ids: Collection[int],
    worker_count: int = bulk.MARKET_HISTORY_WORKER_COUNT,
    failure_limit: int = bulk.MARKET_HISTORY_FAILURE_LIMIT,
    stale_after_days: int | None = 6,
    compatibility_date: str | None = None,
    language: Language | None = None,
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
    _validate_execution_options(
        worker_count=worker_count,
        failure_limit=failure_limit,
        stale_after_days=stale_after_days,
    )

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
                language=language,
            )
        else:
            summary = bulk.MarketHistoryBulkResult(total=0)
        finished = MarketHistoryRegionFinished(region_id=region_id, summary=summary)
        regions.append(finished)
        _add_totals(totals, summary)
        if on_event is not None:
            on_event(finished)
    return MarketHistoryFetchResult(regions=tuple(regions), totals=totals)
