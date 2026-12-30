# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "httpx2>=2.18.1",
# ]
# [tool.uv]
# exclude-newer = "1 week"
# ///
"""A simple script to count the number of words in a given text.

Version: 1.0.0
Source Url: https://gist.github.com/830f8f3f68a5bcc76cf7c1dcfdfcae2c
Release Date: 2026-12-29

"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal
from enum import StrEnum
from typing import TypedDict

_CURRENCY_QUANTUM = Decimal("0.01")
_ZERO_CURRENCY = Decimal("0.00")


class Range(StrEnum):
    """Enumeration of valid market order ranges."""

    STATION = "station"
    REGION = "region"
    SOLARSYSTEM = "solarsystem"
    ONE = "1"
    TWO = "2"
    THREE = "3"
    FOUR = "4"
    FIVE = "5"
    TEN = "10"
    TWENTY = "20"
    THIRTY = "30"
    FORTY = "40"


class GetMarketsRegionIdOrdersResponseItem(TypedDict):
    """Represents a single market order response item from the ESI API."""

    duration: int
    is_buy_order: bool
    issued: str
    location_id: int
    min_volume: int
    order_id: int
    price: float | Decimal
    range: Range
    system_id: int
    type_id: int
    volume_remain: int
    volume_total: int


GetMarketsRegionIdOrdersResponse = Sequence[GetMarketsRegionIdOrdersResponseItem]
"""Represents the response from the ESI API for market orders in a region."""


@dataclass(slots=True, kw_only=True, frozen=True)
class MarketOrder:
    """Represent a market order with its price rounded to two decimal places."""

    duration: int
    is_buy_order: bool
    issued: str
    location_id: int
    min_volume: int
    order_id: int
    price: Decimal
    range: Range
    system_id: int
    type_id: int
    volume_remain: int
    volume_total: int

    def __post_init__(self) -> None:
        """Round the price to currency precision using ties-to-even."""
        price = Decimal(str(self.price)).quantize(
            _CURRENCY_QUANTUM, rounding=ROUND_HALF_EVEN
        )
        object.__setattr__(self, "price", price)


@dataclass(slots=True, kw_only=True)
class DividedOrders:
    """A container for divided market orders, separating buy and sell orders."""

    buy_orders: Sequence[MarketOrder] = field(default_factory=tuple[MarketOrder, ...])
    sell_orders: Sequence[MarketOrder] = field(default_factory=tuple[MarketOrder, ...])

    def __post_init__(self):
        """Sort buy and sell orders after initialization by price, descending for buy orders and ascending for sell orders."""
        # sort buy orders by price descending
        self.buy_orders = tuple(
            sorted(self.buy_orders, key=lambda o: o.price, reverse=True)
        )
        # sort sell orders by price ascending
        self.sell_orders = tuple(sorted(self.sell_orders, key=lambda o: o.price))


OrderDict = dict[int, DividedOrders]


@dataclass(slots=True)
class OrderSummaryItem:
    """Represents a summary of market orders."""

    type_id: int
    """The type ID of the item."""
    is_buy_summary: bool
    """Whether the summary is for buy orders."""
    five_price: Decimal
    """The threshold price at which five percent can be transacted, to two decimal places."""
    five_orders: int
    """The number of orders accumulated to reach the five percent threshold."""
    five_items: int
    """The number of items available at or better than the five percent price."""
    lowest: Decimal
    """The lowest price, to two decimal places."""
    highest: Decimal
    """The highest price, to two decimal places."""
    total_items: int
    """The total number of items available."""
    total_orders: int
    """The total number of orders."""
    avg_price: Decimal
    """The average price of the available items, to two decimal places."""
    filtered_items: int
    """The number of items that did not meet the threshold."""
    filtered_orders: int
    """The number of orders that did not meet the threshold."""


@dataclass(slots=True)
class OrderSummary:
    """Represent market orders for a region and type, with None for empty sides."""

    solar_system_id: int | None
    """The solar system ID of the market orders."""
    location_id: int | None
    """The location ID of the market orders."""
    type_id: int
    """The type ID of the market orders."""
    buy_summary: OrderSummaryItem | None
    """Summary of buy orders, or None if no buy orders exist."""
    sell_summary: OrderSummaryItem | None
    """Summary of sell orders, or None if no sell orders exist."""


def collect_orders(orders: GetMarketsRegionIdOrdersResponse) -> OrderDict:
    """Collects market orders and groups them by type ID into DividedOrders."""
    grouped: dict[int, tuple[list[MarketOrder], list[MarketOrder]]] = {}

    for raw in orders:
        order = MarketOrder(
            duration=raw["duration"],
            is_buy_order=raw["is_buy_order"],
            issued=raw["issued"],
            location_id=raw["location_id"],
            min_volume=raw["min_volume"],
            order_id=raw["order_id"],
            price=Decimal(str(raw["price"])),
            range=raw["range"],
            system_id=raw["system_id"],
            type_id=raw["type_id"],
            volume_remain=raw["volume_remain"],
            volume_total=raw["volume_total"],
        )
        buys, sells = grouped.setdefault(order.type_id, ([], []))
        (buys if order.is_buy_order else sells).append(order)

    return {
        type_id: DividedOrders(buy_orders=buys, sell_orders=sells)
        for type_id, (buys, sells) in grouped.items()
    }


def calculate_order_summary(
    type_id: int,
    collected_orders: DividedOrders,
    solar_system_id: int | None = None,
    location_id: int | None = None,
    filter_factor: float | Decimal = 100.0,
) -> OrderSummary:
    """Calculate a summary of market orders for a specific region and type.

    Args:
        type_id: The ID of the item type for which the summary is being calculated.
        collected_orders: A DividedOrders object containing buy and sell orders for a specific region and type.
        solar_system_id: Optional solar system ID to include in the summary.
            Mutually exclusive with location_id. Defaults to None.
        location_id: Optional location ID to include in the summary.
            Mutually exclusive with solar_system_id. Defaults to None.
        filter_factor: Factor used to filter outlier orders. For buy orders, only
            orders with price >= (highest_price / filter_factor) are included.
            For sell orders, only orders with price <= (lowest_price * filter_factor)
            are included. Defaults to 100.0.

    Returns:
        An OrderSummary object containing buy and sell summaries for the
        specified region and type. A side is None when no orders remain after
        filtering.

    Raises:
        ValueError: If both solar_system_id and location_id are provided.
    """
    if solar_system_id is not None and location_id is not None:
        msg = "solar_system_id and location_id are mutually exclusive."
        raise ValueError(msg)

    if solar_system_id is not None:
        buy_orders = [
            o for o in collected_orders.buy_orders if o.system_id == solar_system_id
        ]
        sell_orders = [
            o for o in collected_orders.sell_orders if o.system_id == solar_system_id
        ]
    elif location_id is not None:
        buy_orders = [
            o for o in collected_orders.buy_orders if o.location_id == location_id
        ]
        sell_orders = [
            o for o in collected_orders.sell_orders if o.location_id == location_id
        ]
    else:
        buy_orders = collected_orders.buy_orders
        sell_orders = collected_orders.sell_orders
    buy_summary = (
        calculate_order_summary_detail(
            buy_orders, is_buy_summary=True, filter_factor=filter_factor
        )
        if buy_orders
        else None
    )
    sell_summary = (
        calculate_order_summary_detail(
            sell_orders, is_buy_summary=False, filter_factor=filter_factor
        )
        if sell_orders
        else None
    )
    return OrderSummary(
        solar_system_id=solar_system_id,
        location_id=location_id,
        type_id=type_id,
        buy_summary=buy_summary,
        sell_summary=sell_summary,
    )


def calculate_order_summary_detail(
    orders: Sequence[MarketOrder],
    is_buy_summary: bool,
    filter_factor: float | Decimal = 100.0,
) -> OrderSummaryItem:
    """Calculate a summary of market orders.

    Assumes orders are already filtered by type_id and is_buy_order, as well as
    location if desired.

    Args:
        orders: A sequence of MarketOrder objects to summarize. Should be
            pre-filtered by type_id and is_buy_order, and optionally by location.
        is_buy_summary: If True, summarize buy orders.
            If False, summarize sell orders.
        filter_factor: Factor used to filter outlier orders. For buy orders, only
            orders with price >= (highest_price / filter_factor) are included.
            For sell orders, only orders with price <= (lowest_price * filter_factor)
            are included. Defaults to 100.0.

    Returns:
        OrderSummaryItem containing:
            - type_id: The item type ID of the orders
            - is_buy_summary: Whether this is a buy or sell summary
            - five_price: The price at the 5% volume threshold
            - five_orders: Number of orders in the top 5% by volume
            - five_items: Total volume at or better than five_price
            - lowest: Lowest price among valid orders
            - highest: Highest price among valid orders
            - total_items: Total volume of all valid orders
            - total_orders: Count of valid orders
            - avg_price: Volume-weighted average price of valid orders
            - filtered_items: Total volume of filtered/excluded orders
            - filtered_orders: Count of filtered/excluded orders

    Raises:
        ValueError: If orders contain mismatched is_buy_order values or multiple
            type_ids.

    Note:
        The function calculates the "five percent" metrics by accumulating orders
        from the best price until reaching 5% of the total volume, then determining
        the price and volume at that threshold.
    """
    # sort orders by price (descending for buys, ascending for sells) to calculate five percent metrics
    if is_buy_summary:
        sorted_orders = sorted(orders, key=lambda o: o.price, reverse=True)
    else:
        sorted_orders = sorted(orders, key=lambda o: o.price)
    five_price = lowest = highest = avg_price = _ZERO_CURRENCY
    total_items = total_orders = five_orders_count = 0
    five_items = filtered_items = filtered_orders = 0

    # Check that all orders have the same is_buy_order and type_id
    type_id_check: int = sorted_orders[0].type_id if sorted_orders else 0
    for order in sorted_orders:
        if order.is_buy_order != is_buy_summary:
            msg = f"Order is_buy_order {order.is_buy_order} does not match summary type {is_buy_summary}"
            raise ValueError(msg)
        if order.type_id != type_id_check:
            msg = "All orders must be of the same type_id."
            raise ValueError(msg)

    # Filter out outlier orders based on filter_factor
    decimal_filter_factor = Decimal(str(filter_factor))
    if is_buy_summary:
        price_cutoff = (
            sorted_orders[0].price / decimal_filter_factor
            if sorted_orders
            else _ZERO_CURRENCY
        )
        valid_orders = [o for o in sorted_orders if o.price >= price_cutoff]
        excluded_orders = [o for o in sorted_orders if o.price < price_cutoff]
    else:
        price_cutoff = (
            sorted_orders[0].price * decimal_filter_factor
            if sorted_orders
            else _ZERO_CURRENCY
        )
        valid_orders = [o for o in sorted_orders if o.price <= price_cutoff]
        excluded_orders = [o for o in sorted_orders if o.price > price_cutoff]
    highest = max((o.price for o in valid_orders), default=_ZERO_CURRENCY)
    lowest = min((o.price for o in valid_orders), default=_ZERO_CURRENCY)
    total_volume = sum(o.volume_remain for o in valid_orders)
    # Calculate volume-weighted average price
    avg_price = (
        (
            sum(
                (o.price * o.volume_remain for o in valid_orders),
                start=Decimal(0),
            )
            / total_volume
        ).quantize(_CURRENCY_QUANTUM)
        if valid_orders
        else _ZERO_CURRENCY
    )
    total_items = sum(o.volume_remain for o in valid_orders)
    total_orders = len(valid_orders)
    filtered_items = sum(o.volume_remain for o in excluded_orders)
    filtered_orders = len(excluded_orders)
    five_percent_orders: list[MarketOrder] = []
    items = 0
    for order in valid_orders:
        # Compare against 5% exactly without floating-point rounding.
        if items * 20 < total_items:
            five_percent_orders.append(order)
            items += order.volume_remain
        else:
            break

    five_price = (
        five_percent_orders[-1].price if five_percent_orders else _ZERO_CURRENCY
    )
    five_orders_count = len(five_percent_orders)
    if is_buy_summary:
        # For buy orders, we want the total volume of items at or above the five_price
        five_items = (
            sum(o.volume_remain for o in valid_orders if o.price >= five_price)
            if five_percent_orders
            else 0
        )
    else:
        # For sell orders, we want the total volume of items at or below the five_price
        five_items = (
            sum(o.volume_remain for o in valid_orders if o.price <= five_price)
            if five_percent_orders
            else 0
        )

    summary = OrderSummaryItem(
        type_id=type_id_check,
        is_buy_summary=is_buy_summary,
        five_price=five_price,
        five_orders=five_orders_count,
        five_items=five_items,
        lowest=lowest,
        highest=highest,
        total_items=total_items,
        total_orders=total_orders,
        avg_price=avg_price,
        filtered_items=filtered_items,
        filtered_orders=filtered_orders,
    )

    return summary


def main() -> None:
    """Fetch and print summaries for the first page of market orders."""
    import httpx2

    region_id = 10000002  # Example region ID
    url = f"https://esi.evetech.net/markets/{region_id}/orders"
    print(f"Fetching orders from URL: {url}")
    print("Note that this only fetches the first page of orders.")

    response = httpx2.get(url, params={"order_type": "all", "page": 1}, timeout=30.0)
    response.raise_for_status()
    orders: GetMarketsRegionIdOrdersResponse = response.json(parse_float=Decimal)
    grouped_orders = collect_orders(orders)
    print(f"Received {len(orders)} orders across {len(grouped_orders)} item types.")
    for type_id, divided_orders in grouped_orders.items():
        print(calculate_order_summary(type_id, divided_orders))


if __name__ == "__main__":
    main()
