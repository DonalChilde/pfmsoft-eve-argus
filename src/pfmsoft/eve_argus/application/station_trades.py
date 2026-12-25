"""Collect station-trading reports from stored orders and optional history."""

import sqlite3
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from whenever import Instant

from pfmsoft.eve_argus.application.hub_snapshots import (
    HubSnapshot,
    select_hub_snapshots,
)
from pfmsoft.eve_argus.dynamic import read as dynamic_read
from pfmsoft.eve_argus.helpers.connection_helpers import db_connection_manager
from pfmsoft.eve_argus.market_history import read as history_read
from pfmsoft.eve_argus.market_history.models import MarketHistoryRecord
from pfmsoft.eve_argus.reports.station_trades import (
    RegionalHistory,
    StationTradesOptions,
    StationTradesReport,
    collect_station_trades,
    select_history_window,
    validate_market_group_ids,
)
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import open_static_snapshot


class InvalidStationTradeMarketGroupError(ValueError):
    """A requested market-group filter is not available in static data."""


@dataclass(slots=True, kw_only=True, frozen=True)
class StationTradesPrepared:
    """All selected hub snapshots, before order or history data is read."""

    snapshots: tuple[HubSnapshot, ...]


@dataclass(slots=True, kw_only=True, frozen=True)
class StationTradesHistoryUnavailable:
    """The optional market-history database is absent."""

    path: Path


@dataclass(slots=True, kw_only=True, frozen=True)
class StationTradesStarted:
    """A station's report is about to be collected."""

    snapshot: HubSnapshot


@dataclass(slots=True, kw_only=True, frozen=True)
class StationTradesFinished:
    """A station's report has been collected."""

    report: StationTradesReport


type StationTradesEvent = (
    StationTradesPrepared
    | StationTradesHistoryUnavailable
    | StationTradesStarted
    | StationTradesFinished
)


@dataclass(slots=True, kw_only=True, frozen=True)
class StationTradesResult:
    """Ordered station reports and whether the history database was available."""

    reports: tuple[StationTradesReport, ...]
    history_available: bool


def _regional_history(
    connection: sqlite3.Connection, *, region_id: int, generated_at: Instant
) -> RegionalHistory:
    generation_date = date.fromisoformat(generated_at.format_iso()[:10])
    newest = history_read.newest_market_history_date(
        connection, region_id=region_id, before=generation_date.isoformat()
    )
    window = (
        None
        if newest is None
        else select_history_window(
            newest_stored_date=newest, generation_date=generation_date
        )
    )

    def records(type_id: int) -> tuple[MarketHistoryRecord, ...]:
        if window is None:
            return ()
        return history_read.market_history_date_range(
            connection,
            region_id=region_id,
            type_id=type_id,
            start=window.newest_date,
            end=window.oldest_date,
        )

    return RegionalHistory(window=window, records=records)


def collect_station_trade_reports(
    settings: EveArgusSettings,
    *,
    options: StationTradesOptions,
    generated_at: Instant | None = None,
    on_event: Callable[[StationTradesEvent], None] | None = None,
    argus_static: bool = False,
) -> StationTradesResult:
    """Collect one report per hub without fetching or writing report files.

    All hubs require stored regional orders. A missing history database yields
    reports with unknown history and is identified in the result and events.
    The operation owns its static snapshot and optional read-only history
    connection. The legacy path holds the static lifecycle write lock during
    collection and synchronous events. The Argus path does not take that lock
    or fall back to Eve-SD. Preparation occurs before order books are read.
    Callback errors propagate and owned resources are closed.

    Raises:
        InvalidStationTradeMarketGroupError: If a market-group filter is unknown.
        ValueError: If required orders or static/report data are invalid.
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
            raise InvalidStationTradeMarketGroupError(str(error)) from error
        snapshots = select_hub_snapshots(dynamic)
        if on_event is not None:
            on_event(StationTradesPrepared(snapshots=tuple(snapshots)))
        history: sqlite3.Connection | None = None
        history_available = settings.market_history_database.is_file()
        if history_available:
            history = stack.enter_context(
                db_connection_manager(settings.market_history_database, read_only=True)
            )
        elif on_event is not None:
            on_event(
                StationTradesHistoryUnavailable(path=settings.market_history_database)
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
        histories: dict[int, RegionalHistory | None] = {}
        reports: list[StationTradesReport] = []
        for snapshot in snapshots:
            hub, response = snapshot.hub, snapshot.response
            if on_event is not None:
                on_event(StationTradesStarted(snapshot=snapshot))
            if hub.region_id not in histories:
                histories[hub.region_id] = (
                    None
                    if history is None
                    else _regional_history(
                        history, region_id=hub.region_id, generated_at=timestamp
                    )
                )
            orders = dynamic_read.market_orders(
                dynamic, response_metadata_id=response.response_metadata_id
            )
            report = collect_station_trades(
                hub=hub,
                response=response,
                orders=orders,
                types=types,
                market_groups=market_groups,
                history=histories[hub.region_id],
                options=options,
                static_release_id=release_id,
                generated_at=timestamp,
            )
            reports.append(report)
            if on_event is not None:
                on_event(StationTradesFinished(report=report))
        return StationTradesResult(
            reports=tuple(reports), history_available=history_available
        )
