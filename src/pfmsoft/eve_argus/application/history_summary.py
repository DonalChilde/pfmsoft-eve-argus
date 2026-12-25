"""Collect regional history summaries from a consistent static-data release."""

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
from typing import Literal

from whenever import Instant

from pfmsoft.eve_argus.helpers.connection_helpers import db_connection_manager
from pfmsoft.eve_argus.market_history import read as history_read
from pfmsoft.eve_argus.market_history.helpers import first_possible_date
from pfmsoft.eve_argus.market_history.history_summary import date_range_days
from pfmsoft.eve_argus.reports.history_summary import (
    HistorySummaryInput,
    HistorySummaryReport,
    collect_history_summary_report,
)
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import open_static_snapshot


class InvalidHistoryRegionError(ValueError):
    """A selected region is invalid or absent from the current static release."""


@dataclass(frozen=True, slots=True, kw_only=True)
class HistorySummaryEvent:
    """A region being collected, or a region without stored history."""

    kind: Literal["starting", "empty"]
    region_id: int
    region_name: str


def read_history_summary_inputs(
    *,
    connection: sqlite3.Connection,
    region_id: int,
    type_ids: tuple[int, ...],
    period_days: int,
    start_date: str | None,
) -> tuple[HistorySummaryInput, ...]:
    """Read independent windows and latest metadata using a caller-owned connection."""
    inputs: list[HistorySummaryInput] = []
    for type_id in sorted(type_ids):
        latest = history_read.market_history(
            connection, region_id=region_id, type_id=type_id, count=1
        )
        latest_record = latest[0] if latest else None
        selected_start = start_date
        if selected_start is None and latest_record is not None:
            selected_start = first_possible_date(latest_record.received_at)
        dates = (
            tuple(date_range_days(selected_start, period_days))
            if selected_start is not None
            else ()
        )
        records = (
            history_read.market_history_date_range(
                connection,
                region_id=region_id,
                type_id=type_id,
                start=dates[0],
                end=dates[-1],
            )
            if dates
            else ()
        )
        inputs.append(
            HistorySummaryInput(
                type_id=type_id,
                dates=dates,
                records=records,
                latest_record=latest_record,
            )
        )
    return tuple(inputs)


def collect_history_summaries(
    settings: EveArgusSettings,
    *,
    region_ids: Sequence[int],
    period_days: int = 10,
    start_date: str | None = None,
    generated_at: Instant | None = None,
    on_event: Callable[[HistorySummaryEvent], None] | None = None,
    argus_static: bool = False,
) -> tuple[HistorySummaryReport, ...]:
    """Collect ordered regional reports without writing files or producing output.

    Opens and closes its own read-only history connection and a release-pinned
    static snapshot. Duplicate regions are processed once in input order.
    Events are delivered synchronously during collection, if requested.
    The opt-in Argus snapshot never falls back to Eve-SD and does not take
    the legacy dynamic-database lifecycle lock.

    Raises:
        ValueError: If report options or static records are invalid.
        InvalidHistoryRegionError: If a region is invalid or not in the release.
        FileNotFoundError: If the required history database does not exist.
    """
    if not region_ids:
        raise ValueError("Select at least one region.")
    if period_days <= 0:
        raise ValueError("period_days must be positive.")
    if (
        start_date is not None
        and date.fromisoformat(start_date).isoformat() != start_date
    ):
        raise ValueError("start_date must be an ISO date in YYYY-MM-DD format.")
    timestamp = generated_at if generated_at is not None else Instant.now()
    if start_date is not None and start_date > timestamp.format_iso()[:10]:
        raise ValueError("start_date cannot be in the future.")
    if not settings.market_history_database.is_file():
        raise FileNotFoundError(
            f"Market history database not found at {settings.market_history_database}. "
            "Fetch source data with 'eve-argus fetch market-history'."
        )
    with ExitStack() as stack:
        history = stack.enter_context(
            db_connection_manager(settings.market_history_database, read_only=True)
        )
        if argus_static:
            argus = stack.enter_context(open_static_snapshot(settings))
            legacy = None
            regions = {key: record.name for key, record in argus.regions().items()}
            release_id = argus.release_id
        else:
            from pfmsoft.eve_argus.eve_sde_msgspec import converters
            from pfmsoft.eve_argus.static.snapshot import open_snapshot

            legacy = stack.enter_context(open_snapshot(settings))
            argus = None
            regions = {
                record.regionID: record.name.en
                for _, record in legacy.records(
                    "mapRegions", converter=converters.mapRegions
                )
            }
            release_id = legacy.release_id
        selected = tuple(dict.fromkeys(region_ids))
        for region_id in selected:
            if region_id <= 0 or region_id not in regions:
                raise InvalidHistoryRegionError(
                    f"Unknown or invalid region ID {region_id}."
                )
        if argus is not None:
            types = argus.types()
            group_ids = {
                record.market_group_id
                for record in types.values()
                if record.market_group_id is not None
            }
            market_groups = (
                argus.market_group_paths(group_ids=group_ids) if group_ids else {}
            )
        else:
            from pfmsoft.eve_argus.application._legacy_types import legacy_type
            from pfmsoft.eve_argus.eve_sde_msgspec import converters

            assert legacy is not None
            types = {
                record.typeID: legacy_type(record)
                for _, record in legacy.records("types", converter=converters.types)
            }
            market_groups = legacy.market_group_paths()
        reports: list[HistorySummaryReport] = []
        for region_id in selected:
            region_name = regions[region_id]
            if on_event is not None:
                on_event(
                    HistorySummaryEvent(
                        kind="starting", region_id=region_id, region_name=region_name
                    )
                )
            type_ids = history_read.types_in_region(history, region_id=region_id)
            if not type_ids and on_event is not None:
                on_event(
                    HistorySummaryEvent(
                        kind="empty", region_id=region_id, region_name=region_name
                    )
                )
            reports.append(
                collect_history_summary_report(
                    region_id=region_id,
                    region_name=region_name,
                    period_days=period_days,
                    start_date=start_date,
                    summaries=read_history_summary_inputs(
                        connection=history,
                        region_id=region_id,
                        type_ids=type_ids,
                        period_days=period_days,
                        start_date=start_date,
                    ),
                    types=types,
                    market_groups=market_groups,
                    static_release_id=release_id,
                    generated_at=timestamp,
                )
            )
    return tuple(reports)
