"""Contracts for the hub-trades collector, renderers, and CLI command."""

import csv
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner, Result
from whenever import Instant

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.dynamic import models
from pfmsoft.eve_argus.dynamic import util as dynamic_util
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import TypesRecord
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.helpers.markdown import format_markdown
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS, MarketHub
from pfmsoft.eve_argus.reports.hub_trades import (
    HubStationBooks,
    HubTradeRow,
    HubTradesOptions,
    HubTradesReport,
    build_station_books,
    collect_hub_trades,
    trade_totals,
    unit_volume_m3,
    walk_books,
)
from pfmsoft.eve_argus.reports.hub_trades_render import (
    HUB_TRADES_CSV_COLUMNS,
    render_hub_trades_csv,
    render_hub_trades_json,
    render_hub_trades_markdown,
)
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
from pfmsoft.eve_argus.static.derived_market_groups import (
    DerivedMarketGroup,
    derive_market_groups,
)

RECEIVED = "2026-10-18T10:00:00Z"
EXPIRES = "2026-10-18T13:00:00Z"
GENERATED = Instant.parse_iso("2026-10-18T12:00:00Z")
JITA, AMARR, DODIXIE, HEK, RENS = MARKET_HUBS
NO_COSTS = HubTradesOptions()

# (type_id, market_group_id, name, published, volume, packaged_volume)
TYPES: list[tuple[int, int | None, str, int, float, float | None]] = [
    (34, 18, "Tritanium", 1, 0.01, None),
    (35, 18, "Pyerite", 1, 0.01, None),
    (40, None, "Nonmarket Thing", 1, 1.0, None),
    (100, 10, "Gun | Mk1", 1, 5.0, None),
    (101, 11, "Laser", 1, 10.0, 2.0),
    (103, 10, "Hidden Gun", 0, 1.0, None),
    (106, 10, "Ghost", 1, 0.0, None),
]


def static_datasets() -> dict[str, tuple[str, list[dict[str, object]]]]:
    """Provide SDE records with representative paths and packaged volumes."""
    groups: list[tuple[int, str, int | None]] = [
        (1031, "Raw Materials", None),
        (18, "Minerals", 1031),
        (9, "Ship Equipment", None),
        (10, "Weapons", 9),
        (11, "Lasers", 10),
        (777, "Empty", None),
    ]
    return {
        "marketGroups": (
            "marketGroupID",
            [
                {
                    "marketGroupID": group_id,
                    "name": {"en": name},
                    "hasTypes": True,
                    **({"parentGroupID": parent} if parent is not None else {}),
                }
                for group_id, name, parent in groups
            ],
        ),
        "types": (
            "typeID",
            [
                {
                    "typeID": type_id,
                    "groupID": 1,
                    "name": {"en": name},
                    "published": bool(published),
                    "volume": volume,
                    **({"marketGroupID": group} if group is not None else {}),
                    **({"packagedVolume": packaged} if packaged is not None else {}),
                }
                for type_id, group, name, published, volume, packaged in TYPES
            ],
        ),
    }


@dataclass(slots=True, kw_only=True, frozen=True)
class Static:
    """Generated static records and their derived market paths."""

    types: dict[int, TypesRecord]
    market_groups: dict[int, DerivedMarketGroup]


@pytest.fixture
def static() -> Static:
    """Validate test records using the generated converters."""
    datasets = static_datasets()
    types = [converters.types(row) for row in datasets["types"][1]]
    groups = [converters.marketGroups(row) for row in datasets["marketGroups"][1]]
    return Static(
        types={record.typeID: record for record in types},
        market_groups=derive_market_groups(groups=groups, types=types),
    )


type OrderRow = tuple[int, bool, str, int, int]
"""(type_id, is_buy, price, volume_remain, station offset from the hub station)"""

# Jita sells; the other hubs buy at different prices.
HUB_ORDERS: dict[str, list[OrderRow]] = {
    "Jita": [
        (34, False, "5.00", 100, 0),
        (34, False, "1.00", 100, 1),
        (35, False, "10.00", 10, 0),
        (40, False, "1.00", 1, 0),
        (100, False, "100.00", 2, 0),
        (101, False, "1000.00", 1, 0),
        (103, False, "1.00", 1, 0),
    ],
    "Amarr": [
        (34, True, "7.00", 100, 0),
        (34, True, "100.00", 100, 1),
        (34, True, "90.00", 0, 0),
        (35, True, "10.00", 10, 0),
        (40, True, "5.00", 1, 0),
        (100, True, "150.00", 2, 0),
        (101, True, "1100.00", 1, 0),
        (103, True, "5.00", 1, 0),
    ],
    "Dodixie": [
        (34, True, "6.00", 100, 0),
        (101, True, "1100.00", 1, 0),
    ],
    "Hek": [(34, True, "5.50", 100, 0)],
    "Rens": [],
}


def order(
    order_id: int,
    *,
    is_buy: bool,
    price: str,
    volume: int,
    hub: MarketHub = JITA,
    type_id: int = 34,
    offset: int = 0,
    min_volume: int = 1,
) -> models.MarketOrderRecord:
    """Build one station order."""
    return models.MarketOrderRecord(
        response_metadata_id=hub.region_id,
        region_id=hub.region_id,
        duration=90,
        is_buy_order=is_buy,
        issued=RECEIVED,
        location_id=hub.station_id + offset,
        min_volume=min_volume,
        order_id=order_id,
        price=Decimal(price),
        range="station",
        system_id=hub.system_id,
        type_id=type_id,
        volume_remain=volume,
        volume_total=max(volume, 1),
    )


def books(
    hub: MarketHub,
    rows: list[OrderRow] | None = None,
    *,
    received_at: str = RECEIVED,
    expires_at: str | None = EXPIRES,
) -> HubStationBooks:
    """Build validated station books from one hub's regional snapshot."""
    rows = HUB_ORDERS[hub.system_name] if rows is None else rows
    by_type: dict[int, list[models.MarketOrderRecord]] = {}
    for index, (type_id, is_buy, price, volume, offset) in enumerate(rows, 1):
        by_type.setdefault(type_id, []).append(
            order(
                hub.region_id * 100 + index,
                is_buy=is_buy,
                price=price,
                volume=volume,
                hub=hub,
                type_id=type_id,
                offset=offset,
            )
        )
    response = models.MarketOrdersResponse(
        response_metadata_id=hub.region_id,
        received_at=received_at,
        expires_at=expires_at,
        argus_expires_at=None,
        region_id=hub.region_id,
    )
    dataset = models.MarketOrdersDataset(
        response_metadata_id=hub.region_id,
        received_at=received_at,
        expires_at=expires_at,
        argus_expires_at=None,
        region_id=hub.region_id,
        records={
            type_id: models.BuySellOrders(
                buy_orders=tuple(o for o in items if o.is_buy_order),
                sell_orders=tuple(o for o in items if not o.is_buy_order),
            )
            for type_id, items in by_type.items()
        },
    )
    return build_station_books(hub=hub, response=response, orders=dataset)


def collect(
    static: Static,
    options: HubTradesOptions = NO_COSTS,
    *,
    source: HubStationBooks | None = None,
    destinations: list[HubStationBooks] | None = None,
) -> HubTradesReport:
    """Collect Jita's trades to the other hubs."""
    return collect_hub_trades(
        source=source or books(JITA),
        destinations=destinations
        if destinations is not None
        else [books(hub) for hub in MARKET_HUBS[1:]],
        types=static.types,
        market_groups=static.market_groups,
        options=options,
        static_release_id="20260101T000000Z",
        generated_at=GENERATED,
    )


def route(report: HubTradesReport, type_id: int, system: str) -> HubTradeRow:
    """Return one route row."""
    matches = [
        row
        for row in report.records
        if row.type_id == type_id and row.destination_system_name == system
    ]
    assert len(matches) == 1
    return matches[0]


# --- Walk and totals ----------------------------------------------------------

EXAMPLE_SELLS = [
    order(1, is_buy=False, price="100", volume=10),
    order(2, is_buy=False, price="105", volume=10),
]
EXAMPLE_BUYS = [
    order(3, is_buy=True, price="120", volume=5),
    order(4, is_buy=True, price="110", volume=20),
]


def test_walk_worked_example_with_transport() -> None:
    """Both books are walked until source supply runs out."""
    options = HubTradesOptions(transport_per_m3=Decimal(1))
    walk = walk_books(
        sells=reversed(EXAMPLE_SELLS),
        buys=reversed(EXAMPLE_BUYS),
        m3_per_unit=Decimal(1),
        options=options,
    )
    assert [
        (f.source_order_id, f.destination_order_id, f.quantity) for f in walk.fills
    ] == [
        (1, 3, 5),
        (1, 4, 5),
        (2, 4, 10),
    ]
    assert walk.limit_reason == "source_supply"
    assert not walk.min_volume_skipped
    totals = trade_totals(fills=walk.fills, m3_per_unit=Decimal(1), options=options)
    assert totals.units == 20
    assert totals.total_m3 == 20
    assert totals.purchase_cost == 2050
    assert totals.gross_revenue == 2250
    assert totals.sales_tax == 0
    assert totals.transport_cost == 20
    assert totals.net_profit == 180
    assert totals.net_margin_percent == Decimal(180) / 2050 * 100
    assert totals.profit_per_m3 == 9
    assert (totals.last_sell_price, totals.last_buy_price) == (105, 110)
    assert totals.average_sell_price == Decimal("102.5")
    assert totals.average_buy_price == Decimal("112.5")
    assert (totals.source_order_count, totals.destination_order_count) == (2, 2)


def test_walk_worked_example_with_tax_exhausts_profit() -> None:
    """Sales tax stops the walk when the next unit would lose money."""
    options = HubTradesOptions(
        sales_tax_percent=Decimal(4), transport_per_m3=Decimal(1)
    )
    walk = walk_books(
        sells=EXAMPLE_SELLS, buys=EXAMPLE_BUYS, m3_per_unit=Decimal(1), options=options
    )
    assert walk.limit_reason == "profit_exhausted"
    totals = trade_totals(fills=walk.fills, m3_per_unit=Decimal(1), options=options)
    assert totals.units == 10
    assert totals.purchase_cost == 1000
    assert totals.gross_revenue == 1150
    assert totals.sales_tax == 46
    assert totals.transport_cost == 10
    assert totals.net_profit == 94
    assert [fill.net_profit_per_unit for fill in walk.fills] == [
        Decimal("14.2"),
        Decimal("4.6"),
    ]


def test_walk_limited_by_destination_demand() -> None:
    """The walk stops when destination buy orders are filled."""
    walk = walk_books(
        sells=EXAMPLE_SELLS,
        buys=EXAMPLE_BUYS[:1],
        m3_per_unit=Decimal(1),
        options=NO_COSTS,
    )
    assert walk.limit_reason == "destination_demand"
    assert sum(fill.quantity for fill in walk.fills) == 5


def test_walk_without_profitable_unit_has_no_fills() -> None:
    """Costs can erase a positive price spread."""
    walk = walk_books(
        sells=[order(1, is_buy=False, price="100", volume=1)],
        buys=[order(2, is_buy=True, price="101", volume=1)],
        m3_per_unit=Decimal(2),
        options=HubTradesOptions(transport_per_m3=Decimal(1)),
    )
    assert walk.fills == ()
    assert walk.limit_reason == "profit_exhausted"


def test_walk_skips_buy_whose_min_volume_cannot_be_met() -> None:
    """A buy order needing more profitable supply than exists is skipped."""
    walk = walk_books(
        sells=[order(1, is_buy=False, price="100", volume=3)],
        buys=[
            order(2, is_buy=True, price="200", volume=10, min_volume=5),
            order(3, is_buy=True, price="150", volume=3),
        ],
        m3_per_unit=Decimal(1),
        options=NO_COSTS,
    )
    assert walk.min_volume_skipped
    assert [(f.destination_order_id, f.quantity) for f in walk.fills] == [(3, 3)]


def test_trade_totals_require_fills() -> None:
    """Totals of an empty walk are rejected."""
    with pytest.raises(ValueError, match="at least one fill"):
        trade_totals(fills=(), m3_per_unit=None, options=NO_COSTS)


def test_unit_volume_prefers_packaged(static: Static) -> None:
    """Packaged volume wins; unusable volumes are unknown."""
    assert unit_volume_m3(static.types[101]) == Decimal(2)
    assert unit_volume_m3(static.types[34]) == Decimal("0.01")
    assert unit_volume_m3(static.types[106]) is None
    without_volume = converters.types(
        {"typeID": 1, "groupID": 1, "name": {"en": "No volume"}}
    )
    assert unit_volume_m3(without_volume) is None
    fallback = converters.types(
        {
            "typeID": 2,
            "groupID": 1,
            "name": {"en": "Fallback"},
            "packagedVolume": 0,
            "volume": 2.5,
        }
    )
    assert unit_volume_m3(fallback) == Decimal("2.5")


@pytest.mark.parametrize(
    "changes",
    [
        {"sales_tax_percent": Decimal(-1)},
        {"sales_tax_percent": Decimal(101)},
        {"transport_per_m3": Decimal(-1)},
        {"min_profit": Decimal("NaN")},
    ],
)
def test_invalid_options(changes: dict[str, Decimal]) -> None:
    """Out-of-range settings are rejected."""
    with pytest.raises(ValueError):
        HubTradesOptions(**changes)


# --- Collection ---------------------------------------------------------------


def test_report_ranks_routes_and_marks_best_matches(static: Static) -> None:
    """Rows rank by net profit, then profit per m³; best matches are marked."""
    report = collect(static)
    ranked = [(row.type_id, row.destination_system_name) for row in report.ranked]
    assert ranked == [
        (34, "Amarr"),
        (34, "Dodixie"),
        (101, "Amarr"),
        (101, "Dodixie"),
        (100, "Amarr"),
        (34, "Hek"),
    ]
    assert [row.rank for row in report.ranked] == [1, 2, 3, 4, 5, 6]
    tritanium = route(report, 34, "Amarr")
    assert tritanium.totals is not None
    assert tritanium.totals.net_profit == 200
    assert tritanium.totals.total_m3 == 1
    assert tritanium.is_best_match
    assert tritanium.destination_match_count == 3
    assert tritanium.alternate_destinations == ("Dodixie", "Hek")
    hek = route(report, 34, "Hek")
    assert not hek.is_best_match
    assert hek.best_match_destination == "Amarr"
    assert hek.destination_match_count == 3
    # Equal profit and m³: the earlier hub wins the tie.
    assert route(report, 101, "Amarr").is_best_match
    assert not route(report, 101, "Dodixie").is_best_match
    assert route(report, 100, "Amarr").destination_match_count == 1
    best = report.best_matches
    assert [row.type_id for row in best] == [34, 101, 100]
    multi = report.multi_destination_items
    assert [(item.best.type_id, len(item.alternates)) for item in multi] == [
        (34, 2),
        (101, 1),
    ]


def test_report_scopes_station_and_counts_candidates(static: Static) -> None:
    """Other stations, exhausted orders, and nonmarket types are excluded."""
    report = collect(static)
    tritanium = route(report, 34, "Amarr")
    assert tritanium.best_sell_price == 5
    assert tritanium.best_buy_price == 7
    assert tritanium.source_available_units == 100
    assert report.no_overlap_count == 1
    assert report.status_counts == {"no_overlap": 1, "ranked": 6}
    assert {row.type_id for row in report.records}.isdisjoint({35, 40, 103})
    assert any("Excluded 2 unpublished or nonmarket" in w for w in report.warnings)
    assert report.source.freshness == "current"
    assert report.snapshot_spread_seconds == 0
    assert "Rens" in [item.hub.system_name for item in report.destinations]


def test_min_profit_moves_rows_below_threshold(static: Static) -> None:
    """Rows at or below the minimum profit are kept but not ranked."""
    report = collect(static, HubTradesOptions(min_profit=Decimal(100)))
    assert [row.type_id for row in report.ranked] == [34]
    assert report.status_counts["below_min_profit"] == 5
    assert route(report, 34, "Amarr").destination_match_count == 1
    assert route(report, 101, "Amarr").rank is None


def test_costs_reduce_profit_and_create_no_overlap(static: Static) -> None:
    """Transport is charged per m³ and tax per gross revenue."""
    options = HubTradesOptions(
        sales_tax_percent=Decimal(10), transport_per_m3=Decimal(10)
    )
    report = collect(static, options)
    totals = route(report, 34, "Amarr").totals
    assert totals is not None
    assert totals.sales_tax == 70
    assert totals.transport_cost == 10
    assert totals.net_profit == Decimal("120")
    # Hek: 5.50 x 0.9 - 5 - 0.1 < 0; Dodixie: 6 x 0.9 - 5 - 0.1 > 0.
    assert [
        row.destination_system_name for row in report.records if row.type_id == 34
    ] == [
        "Amarr",
        "Dodixie",
    ]
    # Pyerite, Gun, Laser twice, and Tritanium to Hek lose money.
    assert report.no_overlap_count == 5
    assert "zero_sales_tax" not in route(report, 34, "Amarr").flags


def test_unknown_volume_depends_on_transport_rate(static: Static) -> None:
    """Unknown m³ ranks with free transport but is not evaluated otherwise."""
    source = books(JITA, [(106, False, "10", 1, 0)])
    destinations = [books(AMARR, [(106, True, "20", 1, 0)])]
    free = collect(static, source=source, destinations=destinations)
    row = route(free, 106, "Amarr")
    assert row.status == "ranked"
    assert "unknown_volume" in row.flags
    assert row.totals is not None
    assert row.totals.total_m3 is None
    assert row.totals.profit_per_m3 is None
    paid = collect(
        static,
        HubTradesOptions(transport_per_m3=Decimal(1)),
        source=source,
        destinations=destinations,
    )
    row = route(paid, 106, "Amarr")
    assert row.status == "unknown_volume"
    assert row.totals is None
    assert row.fills == ()
    assert any("unknown m³" in warning for warning in paid.warnings)


@pytest.mark.parametrize(
    ("received", "gap"),
    [("2026-10-18T10:30:00Z", False), ("2026-10-18T10:31:00Z", True)],
)
def test_snapshot_spread_warning(static: Static, received: str, gap: bool) -> None:
    """Snapshots received more than 30 minutes apart are flagged."""
    report = collect(static, destinations=[books(AMARR, received_at=received)])
    assert ("snapshot_age_gap" in route(report, 34, "Amarr").flags) is gap
    assert any("minutes apart" in warning for warning in report.warnings) is gap


def test_destination_freshness_flags(static: Static) -> None:
    """Stale or unknown destination snapshots flag their rows and warn."""
    report = collect(
        static,
        destinations=[
            books(AMARR, expires_at="2026-10-18T11:00:00Z"),
            books(DODIXIE, expires_at=None),
        ],
    )
    assert "expired_destination_orders" in route(report, 34, "Amarr").flags
    assert "unknown_destination_expiry" in route(report, 34, "Dodixie").flags
    assert any("Amarr order snapshot has expired" in w for w in report.warnings)
    assert any("Dodixie order snapshot has unknown" in w for w in report.warnings)


@pytest.mark.parametrize(
    ("options", "types", "filtered"),
    [
        (HubTradesOptions(exclude_market_group_ids=(11,)), {34, 100}, 1),
        (HubTradesOptions(include_market_group_ids=(1031,)), {34}, 2),
        (
            HubTradesOptions(
                include_market_group_ids=(9,), exclude_market_group_ids=(10,)
            ),
            set(),
            4,
        ),
    ],
)
def test_market_group_filters(
    static: Static, options: HubTradesOptions, types: set[int], filtered: int
) -> None:
    """Filters apply to market-group subtrees and count filtered types once."""
    report = collect(static, options)
    assert {row.type_id for row in report.records} == types
    assert report.filtered_out_count == filtered


def test_unknown_market_group_filter_rejected(static: Static) -> None:
    """Unknown filter IDs fail before collection."""
    with pytest.raises(ValueError):
        collect(static, HubTradesOptions(include_market_group_ids=(999,)))


def test_duplicate_destinations_rejected(static: Static) -> None:
    """The source may not also be a destination."""
    with pytest.raises(ValueError, match="distinct"):
        collect(static, destinations=[books(AMARR), books(JITA)])


# --- Rendering ----------------------------------------------------------------


def test_csv_rendering(static: Static) -> None:
    """CSV has the declared header, plain decimals, and empty unknowns."""
    report = collect(static)
    rows = list(csv.DictReader(StringIO(render_hub_trades_csv(report))))
    assert tuple(rows[0]) == HUB_TRADES_CSV_COLUMNS
    assert len(rows) == len(report.records)
    first = rows[0]
    assert first["type_name"] == "Tritanium"
    assert first["destination_system_name"] == "Amarr"
    assert first["is_best_match"] == "true"
    assert first["alternate_destinations"] == "Dodixie;Hek"
    assert first["net_profit"] == "200.00"
    assert first["total_m3"] == "1.00"
    assert first["source_orders_freshness"] == "current"
    assert rows[1]["is_best_match"] == "false"
    assert rows[1]["best_match_destination"] == "Amarr"
    unknown = collect(
        static,
        HubTradesOptions(transport_per_m3=Decimal(1)),
        source=books(JITA, [(106, False, "10", 1, 0)]),
        destinations=[books(AMARR, [(106, True, "20", 1, 0)])],
    )
    row = next(csv.DictReader(StringIO(render_hub_trades_csv(unknown))))
    assert row["m3_per_unit"] == ""
    assert row["net_profit"] == ""
    assert row["rank"] == ""


def test_json_rendering(static: Static) -> None:
    """JSON keeps fills, summary totals over best matches, and provenance."""
    report = collect(static)
    payload = json.loads(render_hub_trades_json(report))
    assert payload["report"] == "hub-trades"
    assert payload["schema_version"] == 2
    assert payload["static_release_id"] == "20260101T000000Z"
    assert payload["source"]["system_name"] == "Jita"
    assert payload["source"]["response_metadata_id"] == JITA.region_id
    assert len(payload["destinations"]) == 4
    summary = payload["summary"]
    assert summary["ranked_count"] == 6
    assert summary["best_match_item_count"] == 3
    assert summary["multi_destination_item_count"] == 2
    assert Decimal(summary["best_match_total_net_profit"]) == 400
    assert Decimal(summary["best_match_total_m3"]) == 13
    assert summary["status_counts"] == {"no_overlap": 1, "ranked": 6}
    first = payload["records"][0]
    assert first["fills"][0]["quantity"] == 100
    assert first["totals"]["net_profit"] == "200.00"
    assert payload["assumptions"]["transport_per_m3"] == "0"


def test_markdown_rendering(static: Static) -> None:
    """Markdown is formatted, escaped, and agrees with the other formats."""
    report = collect(static)
    markdown = render_hub_trades_markdown(report)
    assert format_markdown(markdown) == markdown
    assert "20260101T000000Z" in markdown
    assert "# Hub Trades from Jita" in markdown
    assert "Gun \\| Mk1" in markdown
    assert "Tritanium (`34`): best Amarr 200.00 ISK (1 m³); also Dodixie" in markdown
    assert "Amarr (+2)" in markdown
    assert "★" in markdown
    assert "**no\\_overlap:** 1" in markdown or "**no_overlap:** 1" in markdown
    assert "transport is 0 ISK/m³" in markdown
    assert "Snapshot age gap" not in markdown
    best_row = next(
        line
        for line in markdown.splitlines()
        if line.startswith("|") and line.split("|")[1].strip() == "1"
    )
    assert "Amarr" in best_row
    assert "400.00" in markdown


def test_markdown_limits_rows_and_handles_empty(static: Static) -> None:
    """An empty report renders a placeholder row."""
    report = collect(static, destinations=[books(RENS)])
    markdown = render_hub_trades_markdown(report)
    assert "No trades meet the ranking criteria" in markdown
    assert format_markdown(markdown) == markdown
    many = replace(report, records=collect(static).records * 20)
    assert "Showing 100 of 120 ranked rows" in render_hub_trades_markdown(many)


# --- CLI ----------------------------------------------------------------------


@dataclass(slots=True, kw_only=True)
class Environment:
    """On-disk local inputs exercised through the registered root CLI."""

    settings: EveArgusSettings
    dynamic_path: Path


@pytest.fixture
def environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
) -> Environment:
    """Set up real databases, fix the clock, and forbid network initialization."""
    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(dynamic_util.load_table_definitions())
    make_report_sde(dynamic_path, static_datasets())
    settings = Mock(spec=EveArgusSettings)
    settings.application_directory = tmp_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.argus_dynamic_database = dynamic_path
    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.reports.hub_trades.Instant",
        Mock(now=Mock(return_value=GENERATED)),
    )
    monkeypatch.setattr(
        "pfmsoft.eve_argus.eve_argus.EveArgusResources.__aenter__",
        Mock(side_effect=AssertionError("Reports must not initialize ESI resources")),
    )
    return Environment(settings=settings, dynamic_path=dynamic_path)


def save_orders(env: Environment, *, hubs: list[MarketHub] = MARKET_HUBS) -> None:
    """Store each hub's order book as its latest regional snapshot."""
    with closing(sqlite3.connect(env.dynamic_path)) as connection:
        for hub in hubs:
            metadata_id = connection.execute(
                "INSERT INTO response_metadata (received_at, expires_at) VALUES (?, ?)",
                (RECEIVED, EXPIRES),
            ).lastrowid
            connection.execute(
                """INSERT INTO get_markets_region_id_orders_response
                (response_metadata_id, region_id, received_at) VALUES (?, ?, ?)""",
                (metadata_id, hub.region_id, RECEIVED),
            )
            connection.executemany(
                """
                INSERT INTO market_orders (
                    response_metadata_id, region_id, duration, is_buy_order,
                    issued, location_id, min_volume, order_id, price, range_,
                    system_id, type_id, volume_remain, volume_total
                ) VALUES (?, ?, 90, ?, ?, ?, 1, ?, ?, 'station', ?, ?, ?, ?)
                """,
                [
                    (
                        metadata_id,
                        hub.region_id,
                        is_buy,
                        RECEIVED,
                        hub.station_id + offset,
                        hub.region_id * 100 + order_id,
                        int(Decimal(price) * 100),
                        hub.system_id,
                        type_id,
                        volume,
                        max(volume, 1),
                    )
                    for order_id, (type_id, is_buy, price, volume, offset) in enumerate(
                        HUB_ORDERS[hub.system_name], 1
                    )
                ],
            )
        connection.commit()


def invoke(env: Environment, destination: Path, *args: str) -> Result:
    """Run actual registration, readers, collectors, and renderers."""
    return CliRunner().invoke(
        app,
        [
            "reports",
            "hub-trades",
            *(
                []
                if "--argus-static" in args or "--legacy-static" in args
                else ["--legacy-static"]
            ),
            "--to",
            str(destination),
            *args,
        ],
        obj={SETTINGS_KEY: env.settings},
    )


def stem(hub: MarketHub) -> str:
    """Return the expected output file stem for a source hub."""
    return (
        f"hub-trades-from-{file_safe_string(hub.system_name)}-{hub.station_id}-"
        f"{file_safe_string(GENERATED.format_iso())}"
    )


def test_hub_trades_api_collects_reports_and_releases_lock_before_matching(
    environment: Environment,
) -> None:
    """Applications receive one release-pinned report per source without a CLI."""
    from pfmsoft.eve_argus.application.hub_trades import (
        HubTradesEvent,
        HubTradesMatching,
        HubTradesPrepared,
        HubTradesReading,
        collect_hub_trade_reports,
    )

    save_orders(environment)
    events: list[HubTradesEvent] = []

    def report(event: HubTradesEvent) -> None:
        if isinstance(event, HubTradesMatching):
            with closing(
                sqlite3.connect(environment.dynamic_path, timeout=0)
            ) as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.rollback()
        events.append(event)

    reports = collect_hub_trade_reports(
        environment.settings,
        options=NO_COSTS,
        generated_at=GENERATED,
        on_event=report,
        argus_static=False,
    )

    assert [item.source.hub.system_name for item in reports] == [
        hub.system_name for hub in MARKET_HUBS
    ]
    assert {item.static_release_id for item in reports} == {"20260101T000000Z"}
    assert {item.generated_at for item in reports} == {GENERATED.format_iso()}
    assert route(reports[0], 34, "Amarr").totals is not None
    assert isinstance(events[0], HubTradesPrepared)
    assert len(events[0].snapshots) == len(MARKET_HUBS)
    assert sum(isinstance(event, HubTradesReading) for event in events) == len(
        MARKET_HUBS
    )
    assert sum(isinstance(event, HubTradesMatching) for event in events) == len(
        MARKET_HUBS
    )


def test_argus_hub_trades_match_legacy_and_do_not_take_write_lock(
    environment: Environment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Keep subtree filters, packaged volume and event timing across sources."""
    from pfmsoft.eve_argus.application import hub_trades as operation
    from pfmsoft.eve_argus.application.hub_trades import (
        HubTradesEvent,
        HubTradesReading,
        collect_hub_trade_reports,
    )
    from pfmsoft.eve_argus.static import TypeRecord, import_release
    from pfmsoft.eve_argus.static.metadata import supported_schemas
    from pfmsoft.eve_argus.static.source import SdeReleaseSource

    save_orders(environment)
    options = HubTradesOptions(include_market_group_ids=(9,))
    collector = Mock(wraps=operation.collect_hub_trades)
    monkeypatch.setattr(operation, "collect_hub_trades", collector)
    legacy = collect_hub_trade_reports(
        environment.settings,
        options=options,
        generated_at=GENERATED,
        argus_static=False,
    )
    assert collector.call_count
    assert all(
        isinstance(path, tuple)
        for call in collector.call_args_list
        for path in call.kwargs["market_groups"].values()
    )
    assert all(
        isinstance(record, TypeRecord)
        for call in collector.call_args_list
        for record in call.kwargs["types"].values()
    )
    empty_options = HubTradesOptions(include_market_group_ids=(777,))
    legacy_empty = collect_hub_trade_reports(
        environment.settings,
        options=empty_options,
        generated_at=GENERATED,
        argus_static=False,
    )
    assert isinstance(environment.settings, Mock)
    environment.settings.language = "en"
    datasets = static_datasets()
    for dataset in ("types", "marketGroups"):
        for row in datasets[dataset][1]:
            names = row["name"]
            assert isinstance(names, dict)
            names["de"] = f"DE {names['en']}"
    source = Mock(spec=SdeReleaseSource)
    source.release_id = "argus-release"
    source.build_number = 1
    source.tenant = "tranquility"
    source.schema.side_effect = supported_schemas().__getitem__
    source.records.side_effect = {
        "categories": [
            {"categoryID": 1, "name": {"en": "Category"}, "published": True}
        ],
        "groups": [{"groupID": 1, "categoryID": 1, "name": {"en": "Group"}}],
        "metaGroups": [],
        "marketGroups": datasets["marketGroups"][1],
        "types": datasets["types"][1],
        "mapRegions": [],
        "mapSolarSystems": [],
        "industryActivities": [],
        "typeMaterials": [],
        "blueprints": [],
    }.__getitem__
    import_release(environment.settings, source=source)
    run_without_legacy_static(
        """
from pathlib import Path
from unittest.mock import Mock

from pfmsoft.eve_argus.application.hub_trades import collect_hub_trade_reports
from pfmsoft.eve_argus.reports.hub_trades import HubTradesOptions
from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings

settings = Mock(spec=EveArgusSettings, language="en")
settings.application_directory = Path(sys.argv[1])
settings.argus_dynamic_database = Path(sys.argv[2])
settings.eve_link_settings = get_settings(settings.application_directory).eve_link_settings
reports = collect_hub_trade_reports(
    settings, options=HubTradesOptions(include_market_group_ids=(9,)), argus_static=True
)
assert all(report.static_release_id == "argus-release" for report in reports)
assert any(row.type_name == "Laser" for row in reports[0].records)
""",
        str(environment.settings.application_directory),
        str(environment.dynamic_path),
    )
    legacy_open = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy_open)

    def event_callback(event: HubTradesEvent) -> None:
        if isinstance(event, HubTradesReading):
            with closing(
                sqlite3.connect(environment.dynamic_path, timeout=0)
            ) as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.rollback()

    reports = collect_hub_trade_reports(
        environment.settings,
        options=options,
        generated_at=GENERATED,
        on_event=event_callback,
    )
    assert reports == tuple(
        replace(report, static_release_id="argus-release") for report in legacy
    )
    assert route(reports[0], 101, "Amarr").m3_per_unit == Decimal(2)
    empty_reports = collect_hub_trade_reports(
        environment.settings,
        options=empty_options,
        generated_at=GENERATED,
        argus_static=True,
    )
    assert empty_reports == tuple(
        replace(report, static_release_id="argus-release") for report in legacy_empty
    )
    environment.settings.language = "de"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "hub-trades",
            "--to",
            str(tmp_path / "argus-hubs"),
            "--include",
            "9",
            "--quiet",
        ],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert result.exit_code == 0, (result.output, result.exception)
    payload = json.loads((tmp_path / "argus-hubs" / f"{stem(JITA)}.json").read_text())
    assert payload["static_release_id"] == "argus-release"
    assert any(row["type_name"] == "DE Laser" for row in payload["records"])
    assert any(
        row["market_path_names"][0] == "DE Ship Equipment" for row in payload["records"]
    )
    legacy_open.assert_not_called()


def test_cli_missing_argus_hub_trades_never_falls_back(
    environment: Environment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report missing Argus data even when quiet and do not write files."""
    save_orders(environment)
    legacy_open = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy_open)
    output = tmp_path / "missing-hubs"
    result = invoke(environment, output, "--argus-static", "--quiet")
    assert result.exit_code == 1
    assert "Static catalog" in result.output
    assert not output.exists()
    legacy_open.assert_not_called()


def test_hub_trades_api_requires_every_source(
    environment: Environment,
) -> None:
    """Missing snapshots fail explicitly before emitting prepared data."""
    from pfmsoft.eve_argus.application.hub_trades import collect_hub_trade_reports

    save_orders(environment, hubs=MARKET_HUBS[:-1])
    with pytest.raises(ValueError, match="Rens"):
        collect_hub_trade_reports(
            environment.settings, options=NO_COSTS, argus_static=False
        )


def test_hub_trades_api_rejects_unknown_market_groups(environment: Environment) -> None:
    """Direct callers receive a typed validation error before loading orders."""
    from pfmsoft.eve_argus.application.hub_trades import (
        InvalidHubTradeMarketGroupError,
        collect_hub_trade_reports,
    )

    with pytest.raises(InvalidHubTradeMarketGroupError, match="999"):
        collect_hub_trade_reports(
            environment.settings,
            options=HubTradesOptions(include_market_group_ids=(999,)),
            argus_static=False,
        )


def test_hub_trades_preflight_failure_skips_books_and_releases_lock(
    environment: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rejected preflight cannot start order loading or retain the lock."""
    from pfmsoft.eve_argus.application.hub_trades import (
        HubTradesEvent,
        HubTradesPrepared,
        collect_hub_trade_reports,
    )
    from pfmsoft.eve_argus.dynamic import read

    save_orders(environment)
    read_orders = Mock(wraps=read.market_orders)
    monkeypatch.setattr(read, "market_orders", read_orders)

    def preflight(event: HubTradesEvent) -> None:
        if isinstance(event, HubTradesPrepared):
            raise ValueError("preflight rejected")

    with pytest.raises(ValueError, match="preflight rejected"):
        collect_hub_trade_reports(
            environment.settings,
            options=NO_COSTS,
            on_event=preflight,
            argus_static=False,
        )
    read_orders.assert_not_called()
    with closing(sqlite3.connect(environment.dynamic_path, timeout=0)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.rollback()


def test_cli_registered_with_options() -> None:
    """The command is registered under reports and exposes its options."""
    runner = CliRunner()
    assert "hub-trades" in runner.invoke(app, ["reports", "--help"]).output
    result = runner.invoke(app, ["reports", "hub-trades", "--help"])
    assert result.exit_code == 0
    for option in (
        "--to",
        "--overwrite",
        "--quiet",
        "--sales-tax",
        "--transport-per-m3",
        "--min-profit",
        "--include",
        "--exclude",
    ):
        assert option in result.output


def test_cli_writes_all_outputs(environment: Environment, tmp_path: Path) -> None:
    """Every hub is a source; options reach the outputs."""
    save_orders(environment)
    destination = tmp_path / "reports"
    result = invoke(
        environment,
        destination,
        "--exclude",
        "11",
        "--sales-tax",
        "2.5",
        "--transport-per-m3",
        "0.5",
    )
    assert result.exit_code == 0, result.output
    assert "Wrote" in result.output
    assert result.output.count("primary station are matched") == 1
    names = sorted(path.name for path in destination.iterdir())
    assert len(names) == 3 * len(MARKET_HUBS)
    for hub in MARKET_HUBS:
        for suffix in ("md", "csv", "json"):
            assert f"{stem(hub)}.{suffix}" in names
    parsed = json.loads((destination / f"{stem(JITA)}.json").read_text())
    assert parsed["static_release_id"] == "20260101T000000Z"
    assert parsed["assumptions"]["sales_tax_percent"] == "2.5"
    assert parsed["assumptions"]["transport_per_m3"] == "0.5"
    assert parsed["filters"]["exclude_market_group_ids"] == [11]
    assert parsed["filters"]["filtered_out_count"] == 1
    assert parsed["records"][0]["type_id"] == 34
    assert parsed["records"][0]["destination_system_name"] == "Amarr"
    amarr = json.loads((destination / f"{stem(AMARR)}.json").read_text())
    assert amarr["summary"]["ranked_count"] == 0
    rows = list(
        csv.DictReader(StringIO((destination / f"{stem(JITA)}.csv").read_text()))
    )
    assert {row["static_release_id"] for row in rows} == {"20260101T000000Z"}
    assert (
        rows[0]["destination_system_name"]
        == parsed["records"][0]["destination_system_name"]
    )


def test_cli_rejects_cache_from_another_release(
    environment: Environment, tmp_path: Path
) -> None:
    """Do not generate reports using a stale market-group cache."""
    save_orders(environment)
    with closing(sqlite3.connect(environment.dynamic_path)) as connection:
        with connection:
            connection.execute(
                "UPDATE sde_market_groups_state SET release_id = 'old-release'"
            )
    destination = tmp_path / "stale"
    result = invoke(environment, destination, "--quiet")
    assert result.exit_code == 1
    assert "old-release" in result.stderr
    assert "20260101T000000Z" in result.stderr
    assert "eve-argus static sync" in result.stderr
    assert not destination.exists()


def test_cli_quiet_keeps_warnings(environment: Environment, tmp_path: Path) -> None:
    """Quiet suppresses progress but not data warnings."""
    save_orders(environment)
    result = invoke(environment, tmp_path / "reports", "--quiet")
    assert result.exit_code == 0, result.output
    assert "Wrote" not in result.output
    assert "Warning [" in result.output


def test_cli_missing_orders_writes_nothing(
    environment: Environment, tmp_path: Path
) -> None:
    """A missing hub snapshot fails before any output is written."""
    save_orders(environment, hubs=MARKET_HUBS[:-1])
    destination = tmp_path / "reports"
    result = invoke(environment, destination)
    assert result.exit_code == 1
    assert "Rens" in result.output
    assert "fetch market-orders" in result.output
    assert not destination.exists()


def test_cli_existing_outputs_require_overwrite(
    environment: Environment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Existing reports are protected unless --overwrite is given."""
    from pfmsoft.eve_argus.dynamic import read

    save_orders(environment)
    destination = tmp_path / "reports"
    destination.mkdir()
    existing = destination / f"{stem(JITA)}.md"
    existing.write_text("old")
    read_orders = Mock(wraps=read.market_orders)
    monkeypatch.setattr(read, "market_orders", read_orders)
    result = invoke(environment, destination)
    assert result.exit_code == 1
    assert "already exists" in result.output
    assert existing.read_text() == "old"
    assert len(list(destination.iterdir())) == 1
    read_orders.assert_not_called()
    result = invoke(environment, destination, "--overwrite")
    assert result.exit_code == 0, result.output
    assert existing.read_text().startswith("# Hub Trades from Jita")


@pytest.mark.parametrize(
    "args",
    [
        ("--sales-tax", "101"),
        ("--transport-per-m3", "-1"),
        ("--min-profit", "-1"),
        ("--include", "999"),
    ],
)
def test_cli_rejects_bad_options(
    environment: Environment, tmp_path: Path, args: tuple[str, str]
) -> None:
    """Invalid options exit with a usage error and write nothing."""
    save_orders(environment)
    destination = tmp_path / "reports"
    result = invoke(environment, destination, *args)
    assert result.exit_code == 2, result.output
    assert not destination.exists()
