"""Collect scrapmetal deals and sourcing price points from local data."""

import logging
import sqlite3
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from whenever import Instant

from pfmsoft.eve_argus.application.hub_snapshots import (
    HubSnapshot,
    select_hub_snapshots,
)
from pfmsoft.eve_argus.dynamic import read as dynamic_read
from pfmsoft.eve_argus.dynamic.order_summary import calculate_dataset_summaries
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.helpers.connection_helpers import db_connection_manager
from pfmsoft.eve_argus.market_history import read as history_read
from pfmsoft.eve_argus.market_history.models import HistorySummaryRecord
from pfmsoft.eve_argus.reports.scrapmetal import (
    HistoryLookup,
    HubPriceInputs,
    ScrapmetalHubReport,
    ScrapmetalOptions,
    ScrapmetalPricePointsReport,
    collect_scrapmetal_deals,
    collect_scrapmetal_price_points,
)
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.snapshot import open_snapshot

logger = logging.getLogger(__name__)


@dataclass(slots=True, kw_only=True, frozen=True)
class ScrapmetalPrepared:
    """Selected snapshots and timestamp, before order or history data is read."""

    snapshots: tuple[HubSnapshot, ...]
    generated_at: Instant


@dataclass(slots=True, kw_only=True, frozen=True)
class ScrapmetalHistoryUnavailable:
    """The optional market-history database is absent."""

    path: Path


@dataclass(slots=True, kw_only=True, frozen=True)
class ScrapmetalStarted:
    """A hub's deals are about to be collected."""

    snapshot: HubSnapshot


@dataclass(slots=True, kw_only=True, frozen=True)
class ScrapmetalDealsCollected:
    """A hub's deals have been collected."""

    report: ScrapmetalHubReport


@dataclass(slots=True, kw_only=True, frozen=True)
class ScrapmetalPricing:
    """Cross-hub sourcing price points are about to be calculated."""


type ScrapmetalEvent = (
    ScrapmetalPrepared
    | ScrapmetalHistoryUnavailable
    | ScrapmetalStarted
    | ScrapmetalDealsCollected
    | ScrapmetalPricing
)


@dataclass(slots=True, kw_only=True, frozen=True)
class ScrapmetalResult:
    """Ordered hub deals, cross-hub price points, and history availability."""

    deals: tuple[ScrapmetalHubReport, ...]
    price_points: ScrapmetalPricePointsReport
    history_available: bool


def _history_lookup(connection: sqlite3.Connection, region_id: int) -> HistoryLookup:
    cache: dict[int, HistorySummaryRecord | None] = {}

    def lookup(type_id: int) -> HistorySummaryRecord | None:
        if type_id not in cache:
            try:
                cache[type_id] = history_read.history_summary(
                    connection, region_id=region_id, type_id=type_id
                )
            except ValueError as error:
                logger.info(
                    "No usable history for type %s in region %s: %s",
                    type_id,
                    region_id,
                    error,
                )
                cache[type_id] = None
        return cache[type_id]

    return lookup


def collect_scrapmetal_reports(
    settings: EveArgusSettings,
    *,
    options: ScrapmetalOptions,
    generated_at: Instant | None = None,
    on_event: Callable[[ScrapmetalEvent], None] | None = None,
) -> ScrapmetalResult:
    """Collect deals and price points without fetching or writing files.

    All hubs require stored regional orders. Missing history produces reports
    without history context and is identified in the result and events. This
    operation owns its static snapshot and optional read-only history connection.
    It holds the static lifecycle lock during collection and synchronous events;
    preparation occurs before reading order books. Callback errors propagate and
    owned resources are closed.

    Raises:
        ValueError: If required orders or static/report data are invalid.
    """
    timestamp = generated_at if generated_at is not None else Instant.now()
    with ExitStack() as stack:
        static = stack.enter_context(open_snapshot(settings))
        dynamic = static.dynamic_connection
        snapshots = select_hub_snapshots(dynamic)
        if on_event is not None:
            on_event(
                ScrapmetalPrepared(snapshots=tuple(snapshots), generated_at=timestamp)
            )
        history: sqlite3.Connection | None = None
        history_available = settings.market_history_database.is_file()
        if history_available:
            history = stack.enter_context(
                db_connection_manager(settings.market_history_database, read_only=True)
            )
        elif on_event is not None:
            on_event(
                ScrapmetalHistoryUnavailable(path=settings.market_history_database)
            )
        types = {
            record.typeID: record
            for _, record in static.records("types", converter=converters.types)
        }
        type_materials = {
            record.typeID: record
            for _, record in static.records(
                "typeMaterials", converter=converters.typeMaterials
            )
        }
        market_groups = static.market_groups()
        deals: list[ScrapmetalHubReport] = []
        price_inputs: list[HubPriceInputs] = []
        for snapshot in snapshots:
            hub, response = snapshot.hub, snapshot.response
            if on_event is not None:
                on_event(ScrapmetalStarted(snapshot=snapshot))
            orders = dynamic_read.market_orders(
                dynamic, response_metadata_id=response.response_metadata_id
            )
            summaries = calculate_dataset_summaries(orders, system_id=hub.system_id)
            lookup = (
                _history_lookup(history, hub.region_id) if history is not None else None
            )
            report = collect_scrapmetal_deals(
                hub=hub,
                response=response,
                orders=orders,
                summaries=summaries,
                types=types,
                type_materials=type_materials,
                market_groups=market_groups,
                history=lookup,
                options=options,
                static_release_id=static.release_id,
                generated_at=timestamp,
            )
            deals.append(report)
            if on_event is not None:
                on_event(ScrapmetalDealsCollected(report=report))
            price_inputs.append(
                HubPriceInputs(
                    hub=hub, response=response, summaries=summaries, history=lookup
                )
            )
        if on_event is not None:
            on_event(ScrapmetalPricing())
        price_points = collect_scrapmetal_price_points(
            hubs=price_inputs,
            types=types,
            type_materials=type_materials,
            market_groups=market_groups,
            yield_percent=options.yield_percent,
            static_release_id=static.release_id,
            generated_at=timestamp,
        )
        return ScrapmetalResult(
            deals=tuple(deals),
            price_points=price_points,
            history_available=history_available,
        )
