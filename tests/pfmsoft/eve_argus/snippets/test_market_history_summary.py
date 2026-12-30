# /// script
# requires-python = ">=3.15"
# dependencies = [
#   "pytest>=9.2.0",
#   "pytest-cov>=7.1.0",
#   "ruff>=0.17.6",
#   "ty>=1.5.0",
# ]
# [tool.uv]
# exclude-newer = "1 week"
# ///
"""Tests for market history summary calculations."""

import sys
from decimal import Decimal

import pytest

from pfmsoft.eve_argus.snippets.market_history_summary import (
    MarketHistoryItem,
    MarketHistorySummary,
    calculate_history_summary,
    collect_history,
    date_range_days,
)


def make_record(
    date: str,
    average: Decimal = Decimal("0.00"),
    highest: Decimal = Decimal("0.00"),
    lowest: Decimal = Decimal("0.00"),
    volume: int = 0,
    order_count: int = 0,
) -> MarketHistoryItem:
    """Create a market-history record for a test case."""
    return MarketHistoryItem(
        date=date,
        average=average,
        highest=highest,
        lowest=lowest,
        volume=volume,
        order_count=order_count,
    )


def test_collect_history_converts_api_prices_to_decimals() -> None:
    """Verify API float prices are converted through their decimal representation."""
    records = collect_history([
        {
            "date": "2024-06-01",
            "average": 10.1,
            "highest": 12.3,
            "lowest": 8.7,
            "volume": 2,
            "order_count": 4,
        }
    ])

    assert records == [
        MarketHistoryItem(
            date="2024-06-01",
            average=Decimal("10.1"),
            highest=Decimal("12.3"),
            lowest=Decimal("8.7"),
            volume=2,
            order_count=4,
        )
    ]


def test_calculate_history_summary_weights_prices_and_counts_missing_dates() -> None:
    """Verify weighted prices and daily metrics over the complete date window."""
    records = [
        make_record(
            "2024-06-03",
            average=Decimal(10),
            highest=Decimal(12),
            lowest=Decimal(8),
            volume=2,
            order_count=4,
        ),
        make_record(
            "2024-06-01",
            average=Decimal(20),
            highest=Decimal(24),
            lowest=Decimal(16),
            volume=1,
            order_count=6,
        ),
        make_record(
            "2024-05-31",
            average=Decimal(999),
            highest=Decimal(999),
            lowest=Decimal(999),
            volume=100,
            order_count=100,
        ),
    ]

    summary = calculate_history_summary(
        records, {"2024-06-01", "2024-06-02", "2024-06-03"}
    )

    assert summary == MarketHistorySummary(
        start="2024-06-03",
        end="2024-06-01",
        missing=1,
        highest=Decimal("16.00"),
        average=Decimal("13.33"),
        lowest=Decimal("10.67"),
        order_count=3,
        volume=Decimal("1.00"),
    )


def test_calculate_history_summary_returns_zero_prices_when_total_volume_is_zero() -> (
    None
):
    """Verify zero-volume records produce two-decimal zero price summaries."""
    summary = calculate_history_summary(
        [
            make_record(
                "2024-06-01",
                average=Decimal(10),
                highest=Decimal(12),
                lowest=Decimal(8),
                volume=0,
                order_count=4,
            )
        ],
        {"2024-06-01"},
    )

    assert summary.average == Decimal("0.00")
    assert summary.highest == Decimal("0.00")
    assert summary.lowest == Decimal("0.00")
    assert summary.volume == Decimal("0.00")


def test_calculate_history_summary_returns_zero_metrics_when_all_dates_are_missing() -> (
    None
):
    """Verify out-of-window records do not affect a fully missing date window."""
    summary = calculate_history_summary(
        [
            make_record(
                "2024-05-31",
                average=Decimal(10),
                highest=Decimal(12),
                lowest=Decimal(8),
                volume=100,
                order_count=100,
            )
        ],
        {"2024-06-01", "2024-06-02"},
    )

    assert summary == MarketHistorySummary(
        start="2024-06-02",
        end="2024-06-01",
        missing=2,
        highest=Decimal("0.00"),
        average=Decimal("0.00"),
        lowest=Decimal("0.00"),
        order_count=0,
        volume=Decimal("0.00"),
    )


@pytest.mark.parametrize(
    ("records", "dates", "message"),
    [
        ([], {"2024-06-01"}, "Market history records are empty"),
        ([make_record("2024-06-01")], set(), "The dates sequence is empty"),
    ],
)
def test_calculate_history_summary_rejects_empty_inputs(
    records: list[MarketHistoryItem], dates: set[str], message: str
) -> None:
    """Verify empty records or date windows raise a clear error."""
    with pytest.raises(ValueError, match=message):
        calculate_history_summary(records, dates)


@pytest.mark.parametrize(
    ("descending", "expected"),
    [
        (
            True,
            ["2024-06-01", "2024-05-31", "2024-05-30"],
        ),
        (
            False,
            ["2024-06-01", "2024-06-02", "2024-06-03"],
        ),
    ],
)
def test_date_range_days_generates_dates_in_requested_order(
    descending: bool, expected: list[str]
) -> None:
    """Verify date ranges support chronological and reverse-chronological order."""
    assert date_range_days("2024-06-01", 3, descending) == expected


@pytest.mark.parametrize("days", [0, -1])
def test_date_range_days_rejects_nonpositive_day_counts(days: int) -> None:
    """Verify date ranges require at least one day."""
    with pytest.raises(ValueError, match="Days must be a positive integer"):
        date_range_days("2024-06-01", days)


if __name__ == "__main__":
    # Pass any extra CLI args (e.g., -v, -k) straight to pytest
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
