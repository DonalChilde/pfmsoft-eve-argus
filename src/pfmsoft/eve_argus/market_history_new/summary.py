"""Adapt stored daily history to the maintained summary snippet."""

from datetime import date, timedelta
from decimal import Decimal

from pfmsoft.eve_snippets.eve.eve_dates import downtime_bracket
from whenever import Instant

from pfmsoft.eve_argus.market_history_new.models import (
    HistoryDay,
    HistoryKey,
    HistorySummary,
)
from pfmsoft.eve_argus.snippets.market_history_summary import (
    MarketHistoryItem,
    calculate_history_summary,
)

ALGORITHM_VERSION = "market-history-summary-1.0.0"


def rolling_window(*, received_at: str) -> tuple[date, date]:
    """Return the inclusive ten-day window ending before the latest downtime."""
    previous, _ = downtime_bracket(Instant(received_at))
    newest = previous.to_stdlib().date() - timedelta(days=1)
    return newest - timedelta(days=9), newest


def summarize(
    *,
    key: HistoryKey,
    rows: tuple[HistoryDay, ...],
    oldest: date,
    newest: date,
    source_attempt_id: int,
    received_at: str,
    expires_at: str,
    data_revision: int,
) -> HistorySummary:
    """Calculate a summary, including the package-owned empty-window case."""
    if oldest > newest:
        raise ValueError("oldest must not be later than newest")
    dates = {
        (oldest + timedelta(days=offset)).isoformat()
        for offset in range((newest - oldest).days + 1)
    }
    if rows:
        values = calculate_history_summary(
            [
                MarketHistoryItem(
                    date=row.date.isoformat(),
                    average=Decimal(str(row.average)),
                    highest=Decimal(str(row.highest)),
                    lowest=Decimal(str(row.lowest)),
                    volume=row.volume,
                    order_count=row.order_count,
                )
                for row in rows
            ],
            dates,
        )
        missing, highest, average, lowest, order_count, volume = (
            values.missing,
            values.highest,
            values.average,
            values.lowest,
            values.order_count,
            values.volume,
        )
    else:
        missing = len(dates)
        highest = average = lowest = volume = Decimal("0.00")
        order_count = 0
    return HistorySummary(
        key=key,
        start=newest,
        end=oldest,
        missing=missing,
        highest=highest,
        average=average,
        lowest=lowest,
        order_count=order_count,
        volume=volume,
        source_attempt_id=source_attempt_id,
        received_at=received_at,
        expires_at=expires_at,
        data_revision=data_revision,
        algorithm_version=ALGORITHM_VERSION,
    )
