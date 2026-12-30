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
"""Tests for market-order summaries and the executable example."""

import sys
import types
from dataclasses import asdict, replace
from decimal import Decimal
from unittest.mock import Mock

import pytest

from pfmsoft.eve_argus.snippets.order_summary import (
    DividedOrders,
    GetMarketsRegionIdOrdersResponseItem,
    MarketOrder,
    Range,
    calculate_order_summary,
    calculate_order_summary_detail,
    collect_orders,
    main,
)


@pytest.fixture
def example_order() -> MarketOrder:
    """Provide an order that can be used on either side of the market."""
    return MarketOrder(
        duration=90,
        is_buy_order=True,
        issued="2026-12-29T00:00:00Z",
        location_id=1,
        min_volume=1,
        order_id=1,
        price=Decimal("10.00"),
        range=Range.REGION,
        system_id=1,
        type_id=34,
        volume_remain=10,
        volume_total=10,
    )


@pytest.mark.parametrize(
    ("price", "expected"),
    [
        (Decimal("10.005"), Decimal("10.00")),
        (Decimal("10.015"), Decimal("10.02")),
        (Decimal("10.019"), Decimal("10.02")),
    ],
)
def test_market_order_rounds_prices(
    example_order: MarketOrder, price: Decimal, expected: Decimal
) -> None:
    """Round market-order inputs to cents using ties-to-even."""
    order = replace(example_order, price=price)

    assert isinstance(order.price, Decimal)
    assert order.price == expected
    assert order.price.as_tuple().exponent == -2


def test_collect_orders_normalizes_float_and_decimal_prices(
    example_order: MarketOrder,
) -> None:
    """Accept API floats and exact Decimals without discarding input precision."""
    raw_float: GetMarketsRegionIdOrdersResponseItem = {
        "duration": example_order.duration,
        "is_buy_order": example_order.is_buy_order,
        "issued": example_order.issued,
        "location_id": example_order.location_id,
        "min_volume": example_order.min_volume,
        "order_id": example_order.order_id,
        "price": 1.005,
        "range": example_order.range,
        "system_id": example_order.system_id,
        "type_id": example_order.type_id,
        "volume_remain": example_order.volume_remain,
        "volume_total": example_order.volume_total,
    }
    raw_decimal = raw_float.copy()
    raw_decimal["price"] = Decimal("1.0050000000000000000001")

    orders = collect_orders((raw_float, raw_decimal))[example_order.type_id].buy_orders

    assert [order.price for order in orders] == [Decimal("1.01"), Decimal("1.00")]
    assert all(isinstance(order.price, Decimal) for order in orders)


@pytest.mark.parametrize("factor", [100.0, Decimal("100.0")])
def test_sell_filter_includes_exact_decimal_cutoff(
    example_order: MarketOrder, factor: float | Decimal
) -> None:
    """Include a sell order exactly at the outlier cutoff."""
    orders = (
        replace(example_order, is_buy_order=False, price=Decimal("0.29")),
        replace(example_order, is_buy_order=False, price=Decimal("29.00")),
    )

    summary = calculate_order_summary_detail(
        orders, is_buy_summary=False, filter_factor=factor
    )

    assert summary.total_orders == 2
    assert summary.filtered_orders == 0


def test_five_items_use_rounded_market_prices(example_order: MarketOrder) -> None:
    """Treat orders that round to the same threshold price as tied."""
    orders = (
        replace(
            example_order, is_buy_order=False, price=Decimal("1.004"), volume_remain=6
        ),
        replace(
            example_order, is_buy_order=False, price=Decimal("1.0049"), volume_remain=4
        ),
        replace(
            example_order,
            is_buy_order=False,
            price=Decimal("2.00"),
            volume_remain=90,
            volume_total=90,
        ),
    )

    summary = calculate_order_summary_detail(orders, is_buy_summary=False)

    assert summary.five_price == Decimal("1.00")
    assert summary.five_items == 10


@pytest.mark.parametrize(
    ("has_buy", "has_sell"),
    [(False, False), (False, True), (True, False), (True, True)],
)
def test_missing_order_sides(
    example_order: MarketOrder, has_buy: bool, has_sell: bool
) -> None:
    """Represent each empty side as None and preserve populated summaries."""
    sell_order = replace(example_order, is_buy_order=False, price=Decimal("12.00"))
    orders = DividedOrders(
        buy_orders=(example_order,) if has_buy else (),
        sell_orders=(sell_order,) if has_sell else (),
    )

    summary = calculate_order_summary(34, orders)

    assert (summary.buy_summary is not None) == has_buy
    assert (summary.sell_summary is not None) == has_sell
    if summary.buy_summary is not None:
        assert summary.buy_summary.type_id == 34
        assert summary.buy_summary.five_price == Decimal("10.00")
    if summary.sell_summary is not None:
        assert summary.sell_summary.type_id == 34
        assert summary.sell_summary.five_price == Decimal("12.00")


@pytest.mark.parametrize(
    ("system_id", "has_buy", "has_sell"),
    [
        (None, True, True),
        (1, True, False),
        (2, False, True),
        (3, False, False),
    ],
)
def test_missing_order_sides_after_system_filter(
    example_order: MarketOrder, system_id: int | None, has_buy: bool, has_sell: bool
) -> None:
    """Apply the location filter before deciding whether a side is absent."""
    orders = DividedOrders(
        buy_orders=(example_order,),
        sell_orders=(replace(example_order, is_buy_order=False, system_id=2),),
    )

    summary = calculate_order_summary(34, orders, solar_system_id=system_id)

    assert (summary.buy_summary is not None) == has_buy
    assert (summary.sell_summary is not None) == has_sell


@pytest.mark.parametrize(
    ("location_id", "has_buy", "has_sell"),
    [(None, True, True), (1, True, False), (2, False, True), (0, False, False)],
)
def test_location_filter(
    example_order: MarketOrder, location_id: int | None, has_buy: bool, has_sell: bool
) -> None:
    """Filter both sides by location and retain the selected location."""
    orders = DividedOrders(
        buy_orders=(example_order,),
        sell_orders=(replace(example_order, is_buy_order=False, location_id=2),),
    )

    summary = calculate_order_summary(34, orders, location_id=location_id)

    assert summary.location_id == location_id
    assert summary.solar_system_id is None
    assert (summary.buy_summary is not None) == has_buy
    assert (summary.sell_summary is not None) == has_sell


def test_location_filter_accepts_zero(example_order: MarketOrder) -> None:
    """Treat zero as a supplied location ID rather than skipping the filter."""
    orders = DividedOrders(
        buy_orders=(replace(example_order, location_id=0),),
        sell_orders=(replace(example_order, is_buy_order=False, location_id=1),),
    )

    summary = calculate_order_summary(34, orders, location_id=0)

    assert summary.location_id == 0
    assert summary.buy_summary is not None
    assert summary.sell_summary is None


@pytest.mark.parametrize(("system_id", "location_id"), [(1, 2), (0, 0)])
def test_system_and_location_filters_are_mutually_exclusive(
    system_id: int, location_id: int
) -> None:
    """Reject simultaneous filters, including zero-valued identifiers."""
    with pytest.raises(ValueError, match="solar_system_id.*location_id"):
        calculate_order_summary(
            34, DividedOrders(), solar_system_id=system_id, location_id=location_id
        )


def test_empty_detail_summary_remains_supported() -> None:
    """Keep the direct detail function's existing empty-input behavior."""
    summary = calculate_order_summary_detail((), is_buy_summary=True)

    assert summary.type_id == 0
    assert summary.total_orders == 0
    assert summary.five_price == Decimal("0.00")
    assert summary.lowest == Decimal("0.00")
    assert summary.highest == Decimal("0.00")
    assert summary.avg_price == Decimal("0.00")
    for price in (
        summary.five_price,
        summary.lowest,
        summary.highest,
        summary.avg_price,
    ):
        assert isinstance(price, Decimal)
        assert price.as_tuple().exponent == -2


def test_summary_prices_use_currency_precision(example_order: MarketOrder) -> None:
    """Represent summary prices as Decimals rounded to two currency places."""
    orders = (
        replace(example_order, price=Decimal("10.01"), volume_remain=1),
        replace(example_order, order_id=2, price=Decimal("10.02"), volume_remain=1),
    )

    summary = calculate_order_summary_detail(orders, is_buy_summary=True)

    assert all(
        isinstance(price, Decimal)
        for price in (
            summary.five_price,
            summary.lowest,
            summary.highest,
            summary.avg_price,
        )
    )
    assert summary.five_price == Decimal("10.02")
    assert summary.lowest == Decimal("10.01")
    assert summary.highest == Decimal("10.02")
    assert summary.avg_price == Decimal("10.02")
    for price in (
        summary.five_price,
        summary.lowest,
        summary.highest,
        summary.avg_price,
    ):
        assert price.as_tuple().exponent == -2


def test_average_price_is_weighted_by_remaining_volume(
    example_order: MarketOrder,
) -> None:
    """Weight prices by available volume rather than by order count."""
    orders = (
        replace(example_order, price=Decimal("10.01"), volume_remain=1),
        replace(example_order, price=Decimal("10.05"), volume_remain=3),
    )

    summary = calculate_order_summary_detail(orders, is_buy_summary=True)

    assert summary.total_items == 4
    assert summary.avg_price == Decimal("10.04")


@pytest.mark.parametrize(
    ("is_buy", "best", "boundary", "outlier", "expected_average"),
    [
        (True, Decimal(100), Decimal(10), Decimal(9), Decimal("46.00")),
        (False, Decimal(10), Decimal(100), Decimal(101), Decimal("64.00")),
    ],
)
def test_outlier_filter_includes_cutoff_and_excludes_prices_beyond_it(
    example_order: MarketOrder,
    is_buy: bool,
    best: Decimal,
    boundary: Decimal,
    outlier: Decimal,
    expected_average: Decimal,
) -> None:
    """Include prices on the cutoff in all totals and exclude outliers."""
    orders = (
        replace(example_order, is_buy_order=is_buy, price=outlier, volume_remain=7),
        replace(example_order, is_buy_order=is_buy, price=boundary, volume_remain=3),
        replace(example_order, is_buy_order=is_buy, price=best, volume_remain=2),
    )

    summary = calculate_order_summary_detail(orders, is_buy, filter_factor=10.0)

    assert summary.total_orders == 2
    assert summary.total_items == 5
    assert summary.filtered_orders == 1
    assert summary.filtered_items == 7
    assert summary.lowest == Decimal("10.00")
    assert summary.highest == Decimal("100.00")
    assert summary.avg_price == expected_average
    assert summary.five_price == best


@pytest.mark.parametrize(
    ("is_buy", "best", "worse"),
    [
        (True, Decimal(100), Decimal(90)),
        (False, Decimal(90), Decimal(100)),
    ],
)
def test_five_percent_stops_at_exact_volume_threshold(
    example_order: MarketOrder, is_buy: bool, best: Decimal, worse: Decimal
) -> None:
    """Do not include a worse price after reaching exactly five percent."""
    orders = (
        replace(
            example_order,
            is_buy_order=is_buy,
            price=worse,
            volume_remain=95,
            volume_total=95,
        ),
        replace(example_order, is_buy_order=is_buy, price=best, volume_remain=5),
    )

    summary = calculate_order_summary_detail(orders, is_buy)

    assert summary.five_price == best
    assert summary.five_orders == 1
    assert summary.five_items == 5


@pytest.mark.parametrize(
    ("is_buy", "best", "worse"),
    [
        (True, Decimal(100), Decimal(90)),
        (False, Decimal(90), Decimal(100)),
    ],
)
def test_five_percent_items_include_all_orders_at_threshold_price(
    example_order: MarketOrder, is_buy: bool, best: Decimal, worse: Decimal
) -> None:
    """Count all available items at the threshold price, including tied orders."""
    orders = (
        replace(example_order, is_buy_order=is_buy, price=best, volume_remain=6),
        replace(example_order, is_buy_order=is_buy, price=best, volume_remain=4),
        replace(
            example_order,
            is_buy_order=is_buy,
            price=worse,
            volume_remain=90,
            volume_total=90,
        ),
    )

    summary = calculate_order_summary_detail(orders, is_buy)

    assert summary.five_price == best
    assert summary.five_orders == 1
    assert summary.five_items == 10


@pytest.mark.parametrize(
    ("is_buy", "best", "threshold", "worse"),
    [
        (True, Decimal(100), Decimal(90), Decimal(80)),
        (False, Decimal(80), Decimal(90), Decimal(100)),
    ],
)
def test_five_percent_accumulates_until_threshold_is_reached(
    example_order: MarketOrder,
    is_buy: bool,
    best: Decimal,
    threshold: Decimal,
    worse: Decimal,
) -> None:
    """Include all volume at or better than the price that crosses five percent."""
    orders = (
        replace(
            example_order,
            is_buy_order=is_buy,
            price=worse,
            volume_remain=91,
            volume_total=91,
        ),
        replace(example_order, is_buy_order=is_buy, price=threshold, volume_remain=4),
        replace(example_order, is_buy_order=is_buy, price=best, volume_remain=2),
        replace(example_order, is_buy_order=is_buy, price=threshold, volume_remain=3),
    )

    summary = calculate_order_summary_detail(orders, is_buy)

    assert summary.five_price == threshold
    assert summary.five_orders == 2
    assert summary.five_items == 9


def test_example_fetches_and_summarizes_first_page(
    example_order: MarketOrder,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Summarize buy and sell orders from the first page."""
    response = Mock()
    response.json.return_value = [
        asdict(example_order),
        asdict(
            replace(
                example_order, is_buy_order=False, order_id=2, price=Decimal("12.00")
            )
        ),
    ]
    get = Mock(return_value=response)
    httpx2 = types.ModuleType("httpx2")
    monkeypatch.setattr(httpx2, "get", get, raising=False)
    monkeypatch.setitem(sys.modules, "httpx2", httpx2)

    main()

    get.assert_called_once_with(
        "https://esi.evetech.net/markets/10000002/orders",
        params={"order_type": "all", "page": 1},
        timeout=30.0,
    )
    response.raise_for_status.assert_called_once_with()
    response.json.assert_called_once_with(parse_float=Decimal)
    output = capsys.readouterr().out
    assert "Received 2 orders across 1 item types." in output
    assert "OrderSummary(solar_system_id=None, location_id=None, type_id=34" in output
    assert "is_buy_summary=True, five_price=Decimal('10.00')" in output
    assert "is_buy_summary=False, five_price=Decimal('12.00')" in output


def test_example_http_failure_is_not_silenced(monkeypatch: pytest.MonkeyPatch) -> None:
    """Propagate HTTP errors without trying to process the response."""
    response = Mock()
    response.raise_for_status.side_effect = RuntimeError("request failed")
    httpx2 = types.ModuleType("httpx2")
    monkeypatch.setattr(httpx2, "get", Mock(return_value=response), raising=False)
    monkeypatch.setitem(sys.modules, "httpx2", httpx2)

    with pytest.raises(RuntimeError, match="request failed"):
        main()
    response.json.assert_not_called()


if __name__ == "__main__":
    # Pass any extra CLI args (e.g., -v, -k) straight to pytest
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
