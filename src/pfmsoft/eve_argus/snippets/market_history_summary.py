# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "httpx2>=2.18.1",
# ]
# [tool.uv]
# exclude-newer = "1 week"
# ///
"""Market history summary calculation utilities for EVE Online API responses.

Version: 1.0.0
Source Url: https://gist.github.com/8fe117d4eaed798676b5f2a1d36c6ff0
Release Date: 2026-12-29
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import TypedDict

_TWO_DECIMAL_PLACES = Decimal("0.01")
_ZERO_CURRENCY = Decimal("0.00")


class GetMarketsRegionIdHistoryResponseItem(TypedDict):
    """Represents a single day's market history for a specific region and item type."""

    date: str
    average: float
    highest: float
    lowest: float
    volume: int
    order_count: int


GetMarketsRegionIdHistoryResponse = Sequence[GetMarketsRegionIdHistoryResponseItem]
"""Represents the full market history for a specific region and item type.

Matches the structure returned by the EVE Online API for market history queries.
"""


@dataclass(slots=True, kw_only=True, frozen=True)
class MarketHistoryItem:
    """Represents a single day's market history for a specific region and item type."""

    date: str
    average: Decimal
    highest: Decimal
    lowest: Decimal
    volume: int
    order_count: int


MarketHistoryRecords = Sequence[MarketHistoryItem]
"""Represents the full market history for a specific region and item type."""


@dataclass(slots=True, kw_only=True, frozen=True)
class MarketHistorySummary:
    """Represents an aggregate market-history summary for one region and item type.

    The summary covers a fixed window of consecutive days and stores the volume-weighted
    price averages for that window along with the average daily order count and volume.
    """

    start: str
    """The end date of the window as an ISO date string in `YYYY-MM-DD` format."""
    end: str
    """The start date of the window as an ISO date string in `YYYY-MM-DD` format."""
    missing: int
    """The number of dates in the requested window that were missing from the source data."""
    highest: Decimal
    """The volume-weighted average of the daily highest prices in the window."""
    average: Decimal
    """The volume-weighted average of the daily average prices in the window."""
    lowest: Decimal
    """The volume-weighted average of the daily lowest prices in the window."""
    order_count: int
    """The average daily order count across the selected window."""
    volume: Decimal
    """The average daily traded volume across the selected window."""


def collect_history(
    history: GetMarketsRegionIdHistoryResponse,
) -> MarketHistoryRecords:
    """Convert raw API history response into structured market history records."""
    return [
        MarketHistoryItem(
            date=item["date"],
            average=Decimal(str(item["average"])),
            highest=Decimal(str(item["highest"])),
            lowest=Decimal(str(item["lowest"])),
            volume=item["volume"],
            order_count=item["order_count"],
        )
        for item in history
    ]


def calculate_history_summary(
    records: MarketHistoryRecords, dates: set[str]
) -> MarketHistorySummary:
    """Calculate a volume-weighted summary for a market history window.

    The summary covers dates specified in the `dates` sequence.
    Missing dates are counted in `missing`, but they are excluded from the weighted price
    calculations and contribute zero to the daily average totals.

    The price fields are each computed as a volume-weighted average over the selected dates:
    `highest` is the weighted mean of the daily highest prices, `average` is the weighted
    mean of the daily average prices, and `lowest` is the weighted mean of the daily
    lowest prices. `order_count` is the average daily order count across the full window,
    and `volume` is the average daily traded volume across the same window. Decimal results
    are rounded to two decimal places.

    Args:
        records: The full market history payload containing daily trading data for one
            region and item type.
        dates: A set of ISO date strings specifying the dates to include in the summary.

    Returns:
        A MarketHistorySummary containing the aggregated price and volume metrics for the
        specified dates.

    Raises:
        ValueError: If `dates` is empty, if the history payload is empty, or if any
            other preconditions for calculating the summary are not met.

    Notes:
        - The per-day price values are weighted by that day's traded volume.
        - `missing` counts dates in the requested window that are absent from the history.
        - If the total valid volume is zero, all weighted price fields are reported as 0.
        - Records with dates outside `dates` are ignored.
        - `start` is the newest requested date and `end` is the oldest, regardless of
          the order of `dates`.
        - Response metadata (received/expiry timestamps) is taken from the most
          recently received record.
    """
    if not dates:
        raise ValueError("The dates sequence is empty; cannot calculate summary.")
    if not records:
        raise ValueError("Market history records are empty; cannot calculate summary.")
    date_set = set(dates)
    indexed_records = {
        record.date: record for record in records if record.date in date_set
    }
    missing = order_count = volume = 0
    average = highest = lowest = _ZERO_CURRENCY
    for date_key in dates:
        record = indexed_records.get(date_key)
        if record is None:
            missing += 1
            continue
        average += record.average * record.volume
        highest += record.highest * record.volume
        lowest += record.lowest * record.volume
        order_count += record.order_count
        volume += record.volume
    return MarketHistorySummary(
        start=max(dates),
        end=min(dates),
        missing=missing,
        highest=(highest / volume if volume > 0 else _ZERO_CURRENCY).quantize(
            _TWO_DECIMAL_PLACES
        ),
        average=(average / volume if volume > 0 else _ZERO_CURRENCY).quantize(
            _TWO_DECIMAL_PLACES
        ),
        lowest=(lowest / volume if volume > 0 else _ZERO_CURRENCY).quantize(
            _TWO_DECIMAL_PLACES
        ),
        order_count=order_count // len(dates),
        volume=(Decimal(volume) / len(dates)).quantize(_TWO_DECIMAL_PLACES),
    )


def date_range_days(start_date: str, days: int, descending: bool = True) -> list[str]:
    """Generate a consecutive set of ISO date strings.

    The function requires a positive `days` value. When `descending` is True, the list is
    generated in reverse chronological order from `start_date` back to
    `start_date - (days - 1) days`. When `descending` is False, it moves forward from
    `start_date` to `start_date + (days - 1) days`.

    Args:
        start_date: The start date as an ISO string in `YYYY-MM-DD` format.
        days: The number of consecutive days to include. Must be at least 1.
        descending: If True, generate dates backwards from `start_date`; otherwise,
            generate dates forwards from `start_date`.

    Example:
        date_range_days("2024-06-01", 3, descending=True)
        # Returns ["2024-06-01", "2024-05-31", "2024-05-30"]

    Returns:
        A list of ISO date strings in the requested order.

    Raises:
        ValueError: If `days` is less than or equal to 0.
    """
    if days <= 0:
        raise ValueError("Days must be a positive integer.")
    start = date.fromisoformat(start_date)
    if descending:
        return [(start - timedelta(days=i)).isoformat() for i in range(days)]
    else:
        return [(start + timedelta(days=i)).isoformat() for i in range(days)]


if __name__ == "__main__":
    import httpx2

    # get the market history for The Forge region, tritanium
    region_id = "10000002"  # The Forge
    type_id = "34"  # Tritanium
    url = f"https://esi.evetech.net/markets/{region_id}/history/"
    print(f"Fetching market history from {url} for type_id {type_id}")
    response = httpx2.get(url, params={"type_id": type_id})
    response.raise_for_status()
    history: GetMarketsRegionIdHistoryResponse = response.json()
    records = collect_history(history)
    today = date.today().isoformat()
    period = 30
    dates = set(date_range_days(today, period))
    print(f"Generating date range for the past {period} days starting from {today}")
    summary = calculate_history_summary(records, dates)
    print(summary)
