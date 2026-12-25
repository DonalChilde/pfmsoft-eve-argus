"""Contracts for the station-trades collector, renderers, and CLI command."""

import csv
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date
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
from pfmsoft.eve_argus.market_history import util as history_util
from pfmsoft.eve_argus.market_history.models import MarketHistoryRecord
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS, MarketHub
from pfmsoft.eve_argus.reports.station_trades import (
    HistoryWindow,
    RegionalHistory,
    StationTradeRow,
    StationTradesOptions,
    StationTradesReport,
    calculate_history_metrics,
    calculate_unit_economics,
    collect_station_trades,
    evaluate_opportunity,
    is_selected_market_path,
    market_tick,
    proposed_price_targets,
    select_history_window,
)
from pfmsoft.eve_argus.reports.station_trades_render import (
    STATION_TRADES_CSV_COLUMNS,
    render_station_trades_csv,
    render_station_trades_json,
    render_station_trades_markdown,
)
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
from pfmsoft.eve_argus.static.derived_market_groups import (
    DerivedMarketGroup,
    derive_market_groups,
)

RECEIVED = "2026-10-18T10:00:00Z"
GENERATED = Instant.parse_iso("2026-10-18T12:00:00Z")
GENERATION_DATE = date(2026, 10, 18)
JITA = MARKET_HUBS[0]
ZERO_FEES = StationTradesOptions()
FEES = StationTradesOptions(
    acquisition_broker_fee_percent=Decimal(1),
    sale_broker_fee_percent=Decimal(1),
    sales_tax_percent=Decimal(2),
)

# (type_id, market_group_id, name, published)
TYPES: list[tuple[int, int | None, str, int]] = [
    (34, 18, "Tritanium", 1),
    (35, 18, "Pyerite", 1),
    (40, None, "Nonmarket Thing", 1),
    (100, 10, "Gun | Mk1", 1),
    (101, 11, "Laser", 1),
    (102, 10, "Lonely Buy", 1),
    (103, 10, "Hidden Gun", 0),
    (104, 10, "Crossed", 1),
    (105, 10, "Unknown History", 1),
]


def static_datasets() -> dict[str, tuple[str, list[dict[str, object]]]]:
    """Provide SDE records with the same market paths and publication states."""
    groups: list[tuple[int, str, int | None]] = [
        (1031, "Raw Materials", None),
        (18, "Minerals", 1031),
        (9, "Ship Equipment", None),
        (10, "Weapons", 9),
        (11, "Lasers | Beams", 10),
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
                    "volume": 1.0,
                    **({"marketGroupID": group} if group is not None else {}),
                }
                for type_id, group, name, published in TYPES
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
    """Validate the test records using the generated converters."""
    datasets = static_datasets()
    types = [converters.types(row) for row in datasets["types"][1]]
    groups = [converters.marketGroups(row) for row in datasets["marketGroups"][1]]
    return Static(
        types={record.typeID: record for record in types},
        market_groups=derive_market_groups(groups=groups, types=types),
    )


# (type_id, is_buy, price, volume_remain, station offset from the hub station)
ORDERS = [
    (34, True, "100.00", 10, 0),
    (34, False, "120.00", 10, 0),
    (34, False, "90.00", 10, 1),
    (34, False, "80.00", 0, 0),
    (35, True, "10.00", 10, 0),
    (35, False, "50.00", 10, 0),
    (40, False, "5.00", 1, 0),
    (100, True, "100.00", 5, 0),
    (100, False, "120.00", 5, 0),
    (101, True, "1000.00", 1, 0),
    (101, False, "2000.00", 1, 0),
    (102, True, "10.00", 1, 0),
    (103, False, "5.00", 1, 0),
    (104, True, "0.01", 1, 0),
    (104, False, "0.02", 1, 0),
    (105, True, "10.00", 1, 0),
    (105, False, "20.00", 1, 0),
]


def orders(
    hub: MarketHub = JITA,
    rows: list[tuple[int, bool, str, int, int]] = ORDERS,
    *,
    expires_at: str | None = "2026-10-18T10:05:00Z",
) -> models.MarketOrdersDataset:
    """Build one regional dataset, including an order at another station."""
    by_type: dict[int, list[models.MarketOrderRecord]] = {}
    for order_id, (type_id, is_buy, price, volume, offset) in enumerate(rows, 1):
        by_type.setdefault(type_id, []).append(
            models.MarketOrderRecord(
                response_metadata_id=7,
                region_id=hub.region_id,
                duration=90,
                is_buy_order=is_buy,
                issued=RECEIVED,
                location_id=hub.station_id + offset,
                min_volume=1,
                order_id=order_id,
                price=Decimal(price),
                range="station",
                system_id=hub.system_id,
                type_id=type_id,
                volume_remain=volume,
                volume_total=max(volume, 1),
            )
        )
    return models.MarketOrdersDataset(
        response_metadata_id=7,
        received_at=RECEIVED,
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


def response(data: models.MarketOrdersDataset) -> models.MarketOrdersResponse:
    """Identify the regional snapshot used for the calculation."""
    return models.MarketOrdersResponse(
        response_metadata_id=data.response_metadata_id,
        received_at=data.received_at,
        expires_at=data.expires_at,
        argus_expires_at=data.argus_expires_at,
        region_id=data.region_id,
    )


WINDOW = select_history_window(
    newest_stored_date="2026-10-17", generation_date=GENERATION_DATE
)


def daily_history(
    type_id: int, *, average: str, volume: int, dates: tuple[str, ...] = WINDOW.dates
) -> tuple[MarketHistoryRecord, ...]:
    """Build one Jita history record per date with constant values."""
    return tuple(
        MarketHistoryRecord(
            received_at="2026-10-18T11:00:00Z",
            expires_at=None,
            argus_expires_at=None,
            region_id=JITA.region_id,
            type_id=type_id,
            average=Decimal(average),
            date=day,
            highest=Decimal(average),
            lowest=Decimal(average),
            order_count=3,
            volume=volume,
        )
        for day in dates
    )


HISTORY = {
    34: daily_history(34, average="110.00", volume=200),
    35: daily_history(35, average="30.00", volume=50),
    100: daily_history(100, average="110.00", volume=100),
    101: daily_history(101, average="1500.00", volume=0)[:1],
    104: daily_history(104, average="0.02", volume=10),
}


def regional_history(
    records: dict[int, tuple[MarketHistoryRecord, ...]] = HISTORY,
    window: HistoryWindow | None = WINDOW,
) -> RegionalHistory:
    """Serve history from memory through the production lookup shape."""
    return RegionalHistory(
        window=window, records=lambda type_id: records.get(type_id, ())
    )


def collect(
    static: Static,
    *,
    options: StationTradesOptions = ZERO_FEES,
    history: RegionalHistory | None = None,
    data: models.MarketOrdersDataset | None = None,
) -> StationTradesReport:
    """Collect the Jita station report with in-memory inputs."""
    data = data or orders()
    return collect_station_trades(
        hub=JITA,
        response=response(data),
        orders=data,
        types=static.types,
        market_groups=static.market_groups,
        history=regional_history() if history is None else history,
        options=options,
        static_release_id="20260101T000000Z",
        generated_at=GENERATED,
    )


def row(report: StationTradesReport, type_id: int) -> StationTradeRow:
    """Return one report row by type ID."""
    return next(item for item in report.records if item.type_id == type_id)


@pytest.mark.parametrize(
    ("price", "tick"),
    [
        ("0.01", "0.01"),
        ("0.99", "0.01"),
        ("1", "0.01"),
        ("999900", "100"),
        ("1000000", "1000"),
        ("1112000", "1000"),
    ],
)
def test_market_tick(price: str, tick: str) -> None:
    """Ticks use four significant figures with a 0.01 ISK minimum."""
    assert market_tick(Decimal(price)) == Decimal(tick)


@pytest.mark.parametrize(
    ("buy", "sell", "proposed_buy", "proposed_sell", "invalid"),
    [
        ("100", "120", "100.1", "119.9", False),
        ("0.01", "0.02", "0.02", "0.01", True),
        ("100", "0.01", "100.1", None, True),
        ("999900", "1000000", "1000000", "999900", True),
        ("1112000", "1112000", "1113000", "1111000", True),
    ],
)
def test_proposed_price_targets(
    buy: str, sell: str, proposed_buy: str, proposed_sell: str | None, invalid: bool
) -> None:
    """Proposals move one valid tick inside the station spread."""
    result = proposed_price_targets(best_buy=Decimal(buy), best_sell=Decimal(sell))
    assert result == (
        Decimal(proposed_buy),
        None if proposed_sell is None else Decimal(proposed_sell),
        invalid,
    )


def test_unit_economics_worked_example() -> None:
    """Fees are proportional and participation applies once per daily cycle."""
    economics = calculate_unit_economics(
        buy_price=Decimal(100),
        sell_price=Decimal(120),
        regional_daily_volume=Decimal(200),
        options=FEES,
    )
    assert economics.net_profit_per_unit == Decimal("15.4")
    assert economics.estimated_daily_units == Decimal(2)
    assert economics.estimated_daily_net_profit == Decimal("30.8")
    assert economics.modeled_acquisition_capital == Decimal(202)
    assert economics.modeled_sale_listing_cost == Decimal("2.4")
    partial = calculate_unit_economics(
        buy_price=Decimal(100),
        sell_price=Decimal(120),
        regional_daily_volume=Decimal(150),
        options=FEES,
    )
    assert partial.estimated_daily_units == Decimal("1.5")
    assert partial.estimated_daily_net_profit == Decimal("23.10")
    assert partial.one_day_order_units == 1
    assert partial.one_day_order_acquisition_capital == Decimal(101)


@pytest.mark.parametrize(
    ("buy", "sell", "volume", "status"),
    [
        (None, None, None, "missing_buy"),
        ("100", None, None, "missing_sell"),
        ("0.01", "0.02", None, "invalid_price_target"),
        ("100", "120", None, "missing_history"),
        ("100", "120", "0", "zero_history_volume"),
        ("100", "100.2", "10", "invalid_price_target"),
        ("100", "120", "200", "ranked"),
    ],
)
def test_status_precedence(
    buy: str | None, sell: str | None, volume: str | None, status: str
) -> None:
    """Statuses follow the documented precedence."""
    result = evaluate_opportunity(
        best_buy=None if buy is None else Decimal(buy),
        best_sell=None if sell is None else Decimal(sell),
        regional_daily_volume=None if volume is None else Decimal(volume),
        options=ZERO_FEES,
    )
    assert result[0] == status


def test_fees_can_make_a_positive_spread_unprofitable() -> None:
    """A 1% sales tax turns a 0.92 ISK proposed spread into a loss."""
    status, _, _, economics = evaluate_opportunity(
        best_buy=Decimal(100),
        best_sell=Decimal("101.02"),
        regional_daily_volume=Decimal(100),
        options=StationTradesOptions(sales_tax_percent=Decimal(1)),
    )
    assert status == "unprofitable"
    assert economics is not None
    assert economics.net_profit_per_unit == Decimal("-0.11")


@pytest.mark.parametrize(
    "changes",
    [
        {"participation_percent": Decimal(0)},
        {"participation_percent": Decimal(101)},
        {"sales_tax_percent": Decimal(-1)},
        {"sale_broker_fee_percent": Decimal(101)},
    ],
)
def test_invalid_options(changes: dict[str, Decimal]) -> None:
    """Fee rates are 0-100 and participation is greater than 0 and at most 100."""
    with pytest.raises(ValueError):
        StationTradesOptions(**changes)  # type: ignore[arg-type]


def test_history_window_and_metrics() -> None:
    """Absent dates count as zero volume across the full common window."""
    assert WINDOW.newest_date == "2026-10-17"
    assert WINDOW.oldest_date == "2026-10-08"
    assert len(WINDOW.dates) == 10
    with pytest.raises(ValueError, match="strictly before"):
        select_history_window(
            newest_stored_date="2026-10-18", generation_date=GENERATION_DATE
        )
    metrics = calculate_history_metrics(
        records=daily_history(34, average="5", volume=125, dates=WINDOW.dates[:8]),
        region_id=JITA.region_id,
        type_id=34,
        window=WINDOW,
        generation_date=GENERATION_DATE,
    )
    assert metrics.average_daily_volume == Decimal(100)
    assert metrics.missing_days == 2
    assert metrics.freshness == "current"
    assert metrics.newest_date_used == "2026-10-17"


def test_stale_and_inconsistent_history() -> None:
    """History older than seven days is stale; foreign records are rejected."""
    old = select_history_window(
        newest_stored_date="2026-10-09", generation_date=GENERATION_DATE
    )
    records = daily_history(34, average="5", volume=1, dates=old.dates)
    metrics = calculate_history_metrics(
        records=records,
        region_id=JITA.region_id,
        type_id=34,
        window=old,
        generation_date=GENERATION_DATE,
    )
    assert metrics.freshness == "stale"
    with pytest.raises(ValueError, match="inconsistent"):
        calculate_history_metrics(
            records=records,
            region_id=JITA.region_id,
            type_id=35,
            window=old,
            generation_date=GENERATION_DATE,
        )


@pytest.mark.parametrize(
    ("path", "include", "exclude", "selected"),
    [
        ((9, 10), (), (), True),
        ((9, 10), (9,), (), True),
        ((9, 10), (1031,), (), False),
        ((9, 10, 11), (9,), (11,), False),
        ((9, 10), (10,), (10,), False),
    ],
)
def test_market_path_selection(
    path: tuple[int, ...],
    include: tuple[int, ...],
    exclude: tuple[int, ...],
    selected: bool,
) -> None:
    """Subtree match: empty include means all, and exclusions win."""
    assert is_selected_market_path(path, include=include, exclude=exclude) == selected


def test_report_ranks_by_daily_profit_and_scopes_station(static: Static) -> None:
    """Larger daily profit beats margin; other stations and empty orders are ignored."""
    report = collect(static)
    assert [(item.type_id, item.rank) for item in report.ranked] == [
        (34, 1),
        (35, 2),
        (100, 3),
    ]
    tritanium = row(report, 34)
    assert tritanium.best_station_sell_price == Decimal(120)
    assert tritanium.station_sell_order_count == 1
    assert tritanium.proposed_buy_price == Decimal("100.1")
    assert tritanium.proposed_sell_price == Decimal("119.9")
    assert tritanium.economics is not None
    assert tritanium.economics.estimated_daily_net_profit == Decimal("39.6")
    assert tritanium.market_path_names == ("Raw Materials", "Minerals")
    pyerite = row(report, 35)
    assert pyerite.economics is not None
    assert pyerite.economics.net_margin_percent > tritanium.economics.net_margin_percent
    assert {item.type_id: item.status for item in report.records if not item.rank} == {
        101: "zero_history_volume",
        102: "missing_sell",
        104: "invalid_price_target",
        105: "missing_history",
    }
    assert [item.type_id for item in report.records[3:]] == [104, 105, 102, 101]
    assert "missing_history" in row(report, 105).flags
    assert "invalid_price_target" in row(report, 104).flags
    assert "station_sell_book" in row(report, 102).missing_data


def test_report_metadata_flags_and_warnings(static: Static) -> None:
    """Report-wide state is on every row and summarized in warnings."""
    report = collect(static)
    assert report.orders_freshness == "expired"
    assert report.orders_expiry_used == "2026-10-18T10:05:00Z"
    assert report.history_window == WINDOW
    assert report.filtered_out_count == 0
    for item in report.records:
        assert {
            "incomplete_competition_coverage",
            "zero_fee_assumptions",
            "expired_orders",
        } <= set(item.flags)
    text = " ".join(report.warnings)
    assert "station-anchored only" in text
    assert "acquisition_broker_fee_percent" in text
    assert "has expired" in text
    assert "Excluded 2 unpublished or nonmarket" in text
    assert "missing for one or more candidate types" in text


def test_unknown_expiry_and_missing_history_database(static: Static) -> None:
    """No expiry is unknown freshness; no database leaves every row unranked."""
    data = orders(expires_at=None)
    report = collect_station_trades(
        hub=JITA,
        response=response(data),
        orders=data,
        types=static.types,
        market_groups=static.market_groups,
        history=None,
        options=FEES,
        static_release_id="20260101T000000Z",
        generated_at=GENERATED,
    )
    assert report.orders_freshness == "unknown"
    assert report.history_window is None
    assert not report.ranked
    assert "Market history database is unavailable" in " ".join(report.warnings)
    assert "zero_fee_assumptions" not in report.records[0].flags
    assert "unknown_order_expiry" in report.records[0].flags


def test_market_group_filters_drop_rows(static: Static) -> None:
    """Filtered types are dropped and counted; exclusions win over inclusions."""
    minerals = collect(
        static, options=StationTradesOptions(include_market_group_ids=(1031,))
    )
    assert [item.type_id for item in minerals.records] == [34, 35]
    assert minerals.filtered_out_count == 5
    weapons = collect(
        static,
        options=StationTradesOptions(
            include_market_group_ids=(9,), exclude_market_group_ids=(11,)
        ),
    )
    assert sorted(item.type_id for item in weapons.records) == [100, 102, 104, 105]
    assert weapons.filtered_out_count == 3
    with pytest.raises(ValueError, match="Unknown market group IDs"):
        collect(static, options=StationTradesOptions(include_market_group_ids=(999,)))


def test_empty_snapshot(static: Static) -> None:
    """A station with no active orders produces an empty report."""
    report = collect(static, data=orders(rows=[(34, False, "5.00", 0, 0)]))
    assert report.records == ()
    markdown = render_station_trades_markdown(report)
    assert "No opportunities meet the ranking criteria" in markdown
    assert render_station_trades_csv(report).splitlines() == [
        ",".join(STATION_TRADES_CSV_COLUMNS)
    ]


def test_inconsistent_snapshot_rejected(static: Static) -> None:
    """Orders from another response cannot be mixed into the report."""
    data = orders()
    with pytest.raises(ValueError, match="disagree"):
        collect_station_trades(
            hub=JITA,
            response=models.MarketOrdersResponse(
                response_metadata_id=8,
                received_at=RECEIVED,
                expires_at=data.expires_at,
                argus_expires_at=None,
                region_id=JITA.region_id,
            ),
            orders=data,
            types=static.types,
            market_groups=static.market_groups,
            history=regional_history(),
            options=ZERO_FEES,
            static_release_id="20260101T000000Z",
            generated_at=GENERATED,
        )


def test_csv_rendering(static: Static) -> None:
    """CSV keeps every row with stable columns, exact decimals, and empty nulls."""
    report = collect(
        static,
        options=StationTradesOptions(
            include_market_group_ids=(9, 1031), exclude_market_group_ids=(11,)
        ),
    )
    rows = list(csv.DictReader(StringIO(render_station_trades_csv(report))))
    assert tuple(rows[0]) == STATION_TRADES_CSV_COLUMNS
    assert len(rows) == len(report.records)
    first = rows[0]
    assert first["type_id"] == "34" and first["rank"] == "1"
    assert first["estimated_daily_net_profit"] == "39.6"
    assert first["include_market_group_ids"] == "9;1031"
    assert first["exclude_market_group_ids"] == "11"
    assert first["market_path"] == "Raw Materials/Minerals"
    missing = next(item for item in rows if item["type_id"] == "105")
    assert missing["rank"] == ""
    assert missing["regional_history_average_price"] == ""
    assert missing["net_profit_per_unit"] == "9.98"
    assert missing["estimated_daily_net_profit"] == ""
    assert missing["status"] == "missing_history"


def test_json_rendering(static: Static) -> None:
    """JSON records provenance, assumptions, filters, and order context."""
    report = collect(
        static, options=StationTradesOptions(exclude_market_group_ids=(10,))
    )
    parsed = json.loads(render_station_trades_json(report))
    assert parsed["schema_version"] == 2
    assert parsed["static_release_id"] == "20260101T000000Z"
    assert parsed["report"] == "station-trades"
    assert parsed["scope"]["station_id"] == JITA.station_id
    assert parsed["orders"]["freshness"] == "expired"
    assert parsed["history"]["window_start_date"] == "2026-10-08"
    assert parsed["assumptions"]["competition_scope"] == "station_anchored_only"
    assert parsed["filters"] == {
        "include_market_group_ids": [],
        "exclude_market_group_ids": [10],
        "filtered_out_count": 5,
    }
    assert parsed["summary"]["ranked_count"] == 2
    tritanium = parsed["records"][0]
    assert tritanium["economics"]["estimated_daily_net_profit"] == "39.6"
    assert tritanium["station_sell_orders"] == [
        {
            "order_id": 2,
            "price": "120.00",
            "volume_remain": 10,
            "range": "station",
            "min_volume": 1,
        }
    ]


def test_markdown_rendering(static: Static) -> None:
    """Markdown is formatted, escapes pipes, and shows notices and filters."""
    report = collect(
        static, options=StationTradesOptions(include_market_group_ids=(9, 1031))
    )
    markdown = render_station_trades_markdown(report)
    assert format_markdown(markdown) == markdown
    assert "20260101T000000Z" in markdown
    assert "Gun \\| Mk1" in markdown
    assert "**STALE:**" in markdown
    assert "Competition limitation" in markdown
    assert "include 9, 1031; exclude none (0 station types filtered out)" in markdown
    assert "39.60" in markdown
    assert "- **missing_history:** 1" in markdown
    ranked_line = next(line for line in markdown.splitlines() if "Tritanium" in line)
    assert "expired_orders" not in ranked_line


@dataclass(slots=True, kw_only=True)
class Environment:
    """On-disk local inputs exercised through the registered root CLI."""

    settings: EveArgusSettings
    dynamic_path: Path
    history_path: Path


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
    settings.market_history_database = tmp_path / "history.sqlite"
    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.reports.station_trades.Instant",
        Mock(now=Mock(return_value=GENERATED)),
    )
    monkeypatch.setattr(
        "pfmsoft.eve_argus.eve_argus.EveArgusResources.__aenter__",
        Mock(side_effect=AssertionError("Reports must not initialize ESI resources")),
    )
    return Environment(
        settings=settings,
        dynamic_path=dynamic_path,
        history_path=settings.market_history_database,
    )


def save_orders(env: Environment, *, hubs: list[MarketHub] = MARKET_HUBS) -> None:
    """Store the unit-test order book as each hub's latest regional snapshot."""
    with closing(sqlite3.connect(env.dynamic_path)) as connection:
        for hub in hubs:
            metadata_id = connection.execute(
                "INSERT INTO response_metadata (received_at, expires_at) VALUES (?, ?)",
                (RECEIVED, "2026-10-18T10:05:00Z"),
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
                        ORDERS, 1
                    )
                ],
            )
        connection.commit()


def save_history(env: Environment) -> None:
    """Store Jita history, plus a same-day record the window must ignore."""
    records = [record for items in HISTORY.values() for record in items]
    with closing(sqlite3.connect(env.history_path)) as connection:
        connection.executescript(history_util.load_table_definitions())
        connection.executemany(
            """INSERT INTO market_history
            (received_at, expires_at, region_id, type_id, average, date_, highest,
             lowest, order_count, volume)
            VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    record.received_at,
                    record.region_id,
                    record.type_id,
                    int(record.average * 100),
                    record.date,
                    int(record.highest * 100),
                    int(record.lowest * 100),
                    record.order_count,
                    record.volume,
                )
                for record in records
            ]
            + [
                (
                    "2026-10-18T11:00:00Z",
                    JITA.region_id,
                    34,
                    100,
                    "2026-10-18",
                    100,
                    100,
                    1,
                    999_999,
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
            "station-trades",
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
    """Return the expected output file stem for a hub."""
    return (
        f"station-trades-{file_safe_string(hub.system_name)}-{hub.station_id}-"
        f"{file_safe_string(RECEIVED)}"
    )


@pytest.mark.parametrize("with_history", [False, True])
def test_station_trades_api_collects_reports_with_optional_history(
    environment: Environment, with_history: bool
) -> None:
    """Applications receive source reports and explicit missing-history status."""
    from pfmsoft.eve_argus.application.station_trades import (
        StationTradesEvent,
        StationTradesHistoryUnavailable,
        StationTradesPrepared,
        StationTradesStarted,
        collect_station_trade_reports,
    )

    save_orders(environment)
    if with_history:
        save_history(environment)
    events: list[StationTradesEvent] = []
    result = collect_station_trade_reports(
        environment.settings,
        options=ZERO_FEES,
        generated_at=GENERATED,
        on_event=events.append,
        argus_static=False,
    )

    assert result.history_available is with_history
    assert [report.hub.system_name for report in result.reports] == [
        hub.system_name for hub in MARKET_HUBS
    ]
    assert {report.static_release_id for report in result.reports} == {
        "20260101T000000Z"
    }
    assert {report.generated_at for report in result.reports} == {
        GENERATED.format_iso()
    }
    row = next(item for item in result.reports[0].records if item.type_id == 34)
    assert row.history.average_daily_volume == (Decimal(200) if with_history else None)
    assert isinstance(events[0], StationTradesPrepared)
    assert sum(isinstance(event, StationTradesStarted) for event in events) == len(
        MARKET_HUBS
    )
    assert (
        any(isinstance(event, StationTradesHistoryUnavailable) for event in events)
        is not with_history
    )


@pytest.mark.parametrize("with_history", [False, True])
def test_argus_station_trades_match_legacy_without_write_lock(
    environment: Environment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    with_history: bool,
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Keep subtree filters and history behavior with localized Argus records."""
    from pfmsoft.eve_argus.application import station_trades as operation
    from pfmsoft.eve_argus.application.station_trades import (
        StationTradesEvent,
        StationTradesStarted,
        collect_station_trade_reports,
    )
    from pfmsoft.eve_argus.static import TypeRecord, import_release
    from pfmsoft.eve_argus.static.metadata import supported_schemas
    from pfmsoft.eve_argus.static.source import SdeReleaseSource

    save_orders(environment)
    if with_history:
        save_history(environment)
    options = StationTradesOptions(include_market_group_ids=(9,))
    collector = Mock(wraps=operation.collect_station_trades)
    monkeypatch.setattr(operation, "collect_station_trades", collector)
    legacy = collect_station_trade_reports(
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
    assert isinstance(environment.settings, Mock)
    environment.settings.language = "en"
    datasets = static_datasets()
    for dataset in ("types", "marketGroups"):
        for item in datasets[dataset][1]:
            names = item["name"]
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

from pfmsoft.eve_argus.application.station_trades import collect_station_trade_reports
from pfmsoft.eve_argus.reports.station_trades import StationTradesOptions
from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings

settings = Mock(spec=EveArgusSettings, language="en")
settings.application_directory = Path(sys.argv[1])
settings.argus_dynamic_database = Path(sys.argv[2])
settings.market_history_database = Path(sys.argv[3])
settings.eve_link_settings = get_settings(settings.application_directory).eve_link_settings
result = collect_station_trade_reports(
    settings, options=StationTradesOptions(include_market_group_ids=(9,)), argus_static=True
)
assert all(report.static_release_id == "argus-release" for report in result.reports)
assert any(row.type_name == "Laser" for row in result.reports[0].records)
""",
        str(environment.settings.application_directory),
        str(environment.dynamic_path),
        str(environment.history_path),
    )
    legacy_open = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy_open)

    def event_callback(event: StationTradesEvent) -> None:
        if isinstance(event, StationTradesStarted):
            with closing(
                sqlite3.connect(environment.dynamic_path, timeout=0)
            ) as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.rollback()

    result = collect_station_trade_reports(
        environment.settings,
        options=options,
        generated_at=GENERATED,
        on_event=event_callback,
    )
    assert result.history_available == legacy.history_available
    assert result.reports == tuple(
        replace(report, static_release_id="argus-release") for report in legacy.reports
    )
    environment.settings.language = "de"
    output = tmp_path / "argus-stations"
    cli = CliRunner().invoke(
        app,
        ["reports", "station-trades", "--to", str(output), "--include", "9", "--quiet"],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert cli.exit_code == 0, (cli.output, cli.exception)
    payload = json.loads((output / f"{stem(JITA)}.json").read_text())
    assert payload["static_release_id"] == "argus-release"
    assert any(row["type_name"] == "DE Laser" for row in payload["records"])
    if not with_history:
        assert "history database not found" in cli.output
    legacy_open.assert_not_called()


def test_cli_missing_argus_station_trades_never_falls_back(
    environment: Environment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report a missing catalog even when quiet and do not write files."""
    save_orders(environment)
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    output = tmp_path / "missing-stations"
    result = invoke(environment, output, "--argus-static", "--quiet")
    assert result.exit_code == 1
    assert "Static catalog" in result.output
    assert not output.exists()
    legacy.assert_not_called()


def test_station_trades_preflight_failure_skips_books_and_releases_lock(
    environment: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preflight failures occur before reading orders, and release the lock."""
    from pfmsoft.eve_argus.application.station_trades import (
        StationTradesEvent,
        StationTradesPrepared,
        collect_station_trade_reports,
    )
    from pfmsoft.eve_argus.dynamic import read

    save_orders(environment)
    read_orders = Mock(wraps=read.market_orders)
    monkeypatch.setattr(read, "market_orders", read_orders)

    def preflight(event: StationTradesEvent) -> None:
        if isinstance(event, StationTradesPrepared):
            raise ValueError("preflight rejected")

    with pytest.raises(ValueError, match="preflight rejected"):
        collect_station_trade_reports(
            environment.settings,
            options=ZERO_FEES,
            on_event=preflight,
            argus_static=False,
        )
    read_orders.assert_not_called()
    with closing(sqlite3.connect(environment.dynamic_path, timeout=0)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.rollback()


def test_station_trades_api_rejects_unknown_market_groups(
    environment: Environment,
) -> None:
    """Invalid group filters are distinguishable from operational errors."""
    from pfmsoft.eve_argus.application.station_trades import (
        InvalidStationTradeMarketGroupError,
        collect_station_trade_reports,
    )

    with pytest.raises(InvalidStationTradeMarketGroupError, match="999"):
        collect_station_trade_reports(
            environment.settings,
            options=StationTradesOptions(include_market_group_ids=(999,)),
            argus_static=False,
        )


def test_cli_registered_with_options() -> None:
    """The command is registered under reports and exposes its options."""
    runner = CliRunner()
    assert "station-trades" in runner.invoke(app, ["reports", "--help"]).output
    result = runner.invoke(app, ["reports", "station-trades", "--help"])
    assert result.exit_code == 0
    for option in (
        "--to",
        "--overwrite",
        "--quiet",
        "--buy-broker-fee",
        "--sell-broker-fee",
        "--sales-tax",
        "--participation",
        "--include",
        "--exclude",
    ):
        assert option in result.output


def test_cli_writes_all_outputs_with_history(
    environment: Environment, tmp_path: Path
) -> None:
    """History before the generation date drives ranking; options reach outputs."""
    save_orders(environment)
    save_history(environment)
    destination = tmp_path / "reports"
    result = invoke(
        environment,
        destination,
        "--include",
        "1031",
        "--include",
        "9",
        "--exclude",
        "11",
        "--sales-tax",
        "2.5",
    )
    assert result.exit_code == 0, result.output
    assert "Wrote" in result.output
    assert "order snapshot has expired" in result.output
    assert result.output.count("station-anchored only") == 1
    names = sorted(path.name for path in destination.iterdir())
    assert len(names) == 3 * len(MARKET_HUBS)
    for hub in MARKET_HUBS:
        for suffix in ("md", "csv", "json"):
            assert f"{stem(hub)}.{suffix}" in names
    parsed = json.loads((destination / f"{stem(JITA)}.json").read_text())
    assert parsed["static_release_id"] == "20260101T000000Z"
    rows = list(
        csv.DictReader((destination / f"{stem(JITA)}.csv").read_text().splitlines())
    )
    assert {row["static_release_id"] for row in rows} == {"20260101T000000Z"}
    assert parsed["history"]["window_end_date"] == "2026-10-17"
    assert parsed["assumptions"]["sales_tax_percent"] == "2.5"
    assert parsed["filters"]["include_market_group_ids"] == [9, 1031]
    assert parsed["filters"]["exclude_market_group_ids"] == [11]
    assert parsed["filters"]["filtered_out_count"] == 1
    assert [item["type_id"] for item in parsed["records"][:3]] == [34, 35, 100]
    assert parsed["records"][0]["history"]["average_daily_volume"] == "200"
    amarr = json.loads((destination / f"{stem(MARKET_HUBS[1])}.json").read_text())
    assert amarr["history"]["window_end_date"] is None
    assert amarr["summary"]["ranked_count"] == 0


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


def test_cli_without_history_database_warns_and_continues(
    environment: Environment, tmp_path: Path
) -> None:
    """A missing history database warns even when quiet and still writes reports."""
    save_orders(environment)
    destination = tmp_path / "reports"
    result = invoke(environment, destination, "--quiet")
    assert result.exit_code == 0, result.output
    assert "Wrote" not in result.output
    assert "market history database not found" in result.output
    assert "eve-argus fetch market-history --hubs --market-types" in result.output
    assert len(list(destination.iterdir())) == 3 * len(MARKET_HUBS)


def test_cli_missing_orders_writes_nothing(
    environment: Environment, tmp_path: Path
) -> None:
    """Hubs without stored orders fail before any file is written."""
    save_orders(environment, hubs=[JITA])
    destination = tmp_path / "reports"
    result = invoke(environment, destination)
    assert result.exit_code == 1
    assert "No stored regional market orders for: Amarr" in result.output
    assert "eve-argus fetch market-orders --hubs" in result.output
    assert not destination.exists()


def test_cli_existing_outputs_require_overwrite(
    environment: Environment, tmp_path: Path
) -> None:
    """Existing files are protected unless --overwrite is passed."""
    save_orders(environment)
    destination = tmp_path / "reports"
    destination.mkdir()
    existing = destination / f"{stem(JITA)}.md"
    existing.write_text("old")
    result = invoke(environment, destination)
    assert result.exit_code == 1
    assert "already exists" in result.output
    assert existing.read_text() == "old"
    assert len(list(destination.iterdir())) == 1
    result = invoke(environment, destination, "--overwrite")
    assert result.exit_code == 0, result.output
    assert existing.read_text() != "old"


@pytest.mark.parametrize(
    "args",
    [
        ("--sales-tax", "101"),
        ("--buy-broker-fee", "-1"),
        ("--participation-percent", "0"),
        ("--include", "999"),
        ("--exclude", "not-a-number"),
    ],
)
def test_cli_rejects_bad_options(
    environment: Environment, tmp_path: Path, args: tuple[str, ...]
) -> None:
    """Out-of-range values and unknown market groups are usage errors."""
    save_orders(environment)
    destination = tmp_path / "reports"
    result = invoke(environment, destination, *args)
    assert result.exit_code == 2, result.output
    assert not destination.exists()
