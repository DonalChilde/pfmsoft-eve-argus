"""Reusable regional market-order fetch orchestration."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pfmsoft.eve_argus.dynamic import read
from pfmsoft.eve_argus.eve_argus import EveArgusResources
from pfmsoft.eve_argus.fetch_esi import update_market_orders
from pfmsoft.eve_argus.fetch_esi.market_orders import MarketOrdersUpdateResult
from pfmsoft.eve_argus.fetch_esi.update import UpdateStatus
from pfmsoft.eve_argus.models.types import Language


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketOrdersStarted:
    """A region is about to be checked for updated market orders."""

    region_id: int


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketOrdersResult:
    """Update outcome and stored order count for one region."""

    region_id: int
    update: MarketOrdersUpdateResult
    order_count: int | None


async def fetch_market_orders(
    resources: EveArgusResources,
    *,
    region_ids: Sequence[int],
    compatibility_date: str | None = None,
    language: Language | None = None,
    on_event: Callable[[MarketOrdersStarted | MarketOrdersResult], None] | None = None,
) -> tuple[MarketOrdersResult, ...]:
    """Fetch unique regions in order, stopping after failure or a missing response.

    The caller owns the entered resources and must close them. No terminal
    output is produced; optional events are delivered as each region is processed.
    """
    if not region_ids:
        raise ValueError("Select at least one region.")
    results: list[MarketOrdersResult] = []
    for region_id in dict.fromkeys(region_ids):
        if on_event is not None:
            on_event(MarketOrdersStarted(region_id=region_id))
        update = await update_market_orders(
            resources.esi_link,
            resources.argus_dynamic_db_connection,
            region_id=region_id,
            compatibility_date=compatibility_date,
            language=language,
        )
        response = (
            update.previous_state
            if update.status is UpdateStatus.SKIPPED
            else update.new_state
        )
        count = (
            read.market_order_count(
                resources.argus_dynamic_db_connection,
                response_metadata_id=response.response_metadata_id,
            )
            if update.status is not UpdateStatus.FAILED and response is not None
            else None
        )
        outcome = MarketOrdersResult(
            region_id=region_id, update=update, order_count=count
        )
        results.append(outcome)
        if on_event is not None:
            on_event(outcome)
        if update.status is UpdateStatus.FAILED or response is None:
            break
    return tuple(results)
