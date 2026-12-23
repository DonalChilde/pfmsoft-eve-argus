"""Collect hub-to-hub trade reports from stored order snapshots."""

from collections.abc import Callable
from dataclasses import dataclass

from whenever import Instant

from pfmsoft.eve_argus.application.hub_snapshots import (
    HubSnapshot,
    select_hub_snapshots,
)
from pfmsoft.eve_argus.dynamic import read as dynamic_read
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.models.market_hubs import MarketHub
from pfmsoft.eve_argus.reports.hub_trades import (
    HubStationBooks,
    HubTradesOptions,
    HubTradesReport,
    build_station_books,
    collect_hub_trades,
)
from pfmsoft.eve_argus.reports.station_trades import validate_market_group_ids
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.snapshot import open_snapshot


class InvalidHubTradeMarketGroupError(ValueError):
    """A requested market-group filter is not available in static data."""


@dataclass(slots=True, kw_only=True, frozen=True)
class HubTradesPrepared:
    """Selected sources, emitted before static types or order books are read."""

    snapshots: tuple[HubSnapshot, ...]
    generated_at: Instant


@dataclass(slots=True, kw_only=True, frozen=True)
class HubTradesReading:
    """A hub's stored orders are about to be read under the static lock."""

    snapshot: HubSnapshot


@dataclass(slots=True, kw_only=True, frozen=True)
class HubTradesMatching:
    """A source hub is about to be matched after the static lock is released."""

    hub: MarketHub


type HubTradesEvent = HubTradesPrepared | HubTradesReading | HubTradesMatching


def collect_hub_trade_reports(
    settings: EveArgusSettings,
    *,
    options: HubTradesOptions,
    generated_at: Instant | None = None,
    on_event: Callable[[HubTradesEvent], None] | None = None,
) -> tuple[HubTradesReport, ...]:
    """Collect one report per configured source hub without fetching or writing.

    The operation opens and closes a release-pinned snapshot, holding the dynamic
    database's static lifecycle write lock while reading types and orders.
    Matching runs after the lock is released. Optional synchronous events expose
    selected sources before loading order books, reads, and matching. Callback
    errors propagate; the caller owns no database resources.

    Raises:
        InvalidHubTradeMarketGroupError: If a requested market group is unknown.
        ValueError: If any source orders are missing or static/report data is invalid.
    """
    timestamp = generated_at if generated_at is not None else Instant.now()
    with open_snapshot(settings) as static:
        dynamic = static.dynamic_connection
        market_groups = static.market_groups()
        try:
            validate_market_group_ids(
                market_groups,
                (*options.include_market_group_ids, *options.exclude_market_group_ids),
            )
        except ValueError as error:
            raise InvalidHubTradeMarketGroupError(str(error)) from error
        snapshots = select_hub_snapshots(dynamic)
        if on_event is not None:
            on_event(
                HubTradesPrepared(snapshots=tuple(snapshots), generated_at=timestamp)
            )
        types = {
            record.typeID: record
            for _, record in static.records("types", converter=converters.types)
        }
        release_id = static.release_id
        books: list[HubStationBooks] = []
        for snapshot in snapshots:
            if on_event is not None:
                on_event(HubTradesReading(snapshot=snapshot))
            books.append(
                build_station_books(
                    hub=snapshot.hub,
                    response=snapshot.response,
                    orders=dynamic_read.market_orders(
                        dynamic,
                        response_metadata_id=snapshot.response.response_metadata_id,
                    ),
                )
            )
    reports: list[HubTradesReport] = []
    for source in books:
        if on_event is not None:
            on_event(HubTradesMatching(hub=source.hub))
        reports.append(
            collect_hub_trades(
                source=source,
                destinations=[item for item in books if item is not source],
                types=types,
                market_groups=market_groups,
                options=options,
                static_release_id=release_id,
                generated_at=timestamp,
            )
        )
    return tuple(reports)
