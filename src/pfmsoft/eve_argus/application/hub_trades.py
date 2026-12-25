"""Collect hub-to-hub trade reports from stored order snapshots."""

from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass

from whenever import Instant

from pfmsoft.eve_argus.application.hub_snapshots import (
    HubSnapshot,
    select_hub_snapshots,
)
from pfmsoft.eve_argus.dynamic import read as dynamic_read
from pfmsoft.eve_argus.helpers.connection_helpers import db_connection_manager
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
from pfmsoft.eve_argus.static import open_static_snapshot


class InvalidHubTradeMarketGroupError(ValueError):
    """A requested market-group filter is not available in static data."""


@dataclass(slots=True, kw_only=True, frozen=True)
class HubTradesPrepared:
    """Selected sources, emitted before static types or order books are read."""

    snapshots: tuple[HubSnapshot, ...]
    generated_at: Instant


@dataclass(slots=True, kw_only=True, frozen=True)
class HubTradesReading:
    """A hub's stored orders are about to be read."""

    snapshot: HubSnapshot


@dataclass(slots=True, kw_only=True, frozen=True)
class HubTradesMatching:
    """A source hub is about to be matched after input snapshots close."""

    hub: MarketHub


type HubTradesEvent = HubTradesPrepared | HubTradesReading | HubTradesMatching


def collect_hub_trade_reports(
    settings: EveArgusSettings,
    *,
    options: HubTradesOptions,
    generated_at: Instant | None = None,
    on_event: Callable[[HubTradesEvent], None] | None = None,
    argus_static: bool = False,
) -> tuple[HubTradesReport, ...]:
    """Collect one report per configured source hub without fetching or writing.

    The operation opens and closes a release-pinned snapshot. The legacy path
    holds the dynamic database's static lifecycle write lock while reading types
    and orders. The Argus path does not take that lock or fall back to Eve-SD.
    Matching runs after input snapshots close. Optional synchronous events expose
    selected sources before loading order books, reads, and matching. Callback
    errors propagate; the caller owns no database resources.

    Raises:
        InvalidHubTradeMarketGroupError: If a requested market group is unknown.
        ValueError: If any source orders are missing or static/report data is invalid.
    """
    timestamp = generated_at if generated_at is not None else Instant.now()
    with ExitStack() as stack:
        if argus_static:
            dynamic = stack.enter_context(
                db_connection_manager(settings.argus_dynamic_database, read_only=True)
            )
            argus = stack.enter_context(open_static_snapshot(settings))
            legacy = None
            market_groups = argus.market_group_paths()
            release_id = argus.release_id
        else:
            from pfmsoft.eve_argus.static.snapshot import open_snapshot

            legacy = stack.enter_context(open_snapshot(settings))
            argus = None
            dynamic = legacy.dynamic_connection
            market_groups = legacy.market_group_paths()
            release_id = legacy.release_id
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
        if argus is not None:
            types = argus.types()
        else:
            from pfmsoft.eve_argus.application._legacy_types import legacy_type
            from pfmsoft.eve_argus.eve_sde_msgspec import converters

            assert legacy is not None
            types = {
                record.typeID: legacy_type(record)
                for _, record in legacy.records("types", converter=converters.types)
            }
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
