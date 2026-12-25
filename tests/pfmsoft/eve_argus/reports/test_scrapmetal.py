"""Contracts for scrapmetal reprocessing deal and price-point collection/rendering."""

import csv
import json
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import Mock

import msgspec
import pytest
from typer.testing import CliRunner, Result
from whenever import Instant

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.dynamic import models
from pfmsoft.eve_argus.dynamic import util as dynamic_util
from pfmsoft.eve_argus.dynamic.order_summary import calculate_dataset_summaries
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    TypeMaterialsRecord,
    TypesRecord,
)
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.market_history import util as history_util
from pfmsoft.eve_argus.market_history.models import HistorySummaryRecord
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS, MarketHub
from pfmsoft.eve_argus.reports import scrapmetal
from pfmsoft.eve_argus.reports.scrapmetal import (
    HubPriceInputs,
    ScrapmetalDealRow,
    ScrapmetalOptions,
    collect_scrapmetal_deals,
    collect_scrapmetal_price_points,
    eligible_input_ids,
    recovered_quantity,
)
from pfmsoft.eve_argus.reports.scrapmetal_render import (
    render_scrapmetal_deals_csv,
    render_scrapmetal_deals_json,
    render_scrapmetal_deals_markdown,
    render_scrapmetal_price_points_csv,
    render_scrapmetal_price_points_json,
)
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
from pfmsoft.eve_argus.static.derived_market_groups import (
    DerivedMarketGroup,
    derive_market_groups,
)

RECEIVED = "2026-10-18T10:00:00Z"
GENERATED = Instant.parse_iso("2026-10-18T12:00:00Z")
JITA = MARKET_HUBS[0]
AMARR = MARKET_HUBS[1]
OPTIONS = ScrapmetalOptions(min_profit=Decimal(100), max_slippage=Decimal(20))

# (type_id, market_group_id, name, portion_size, published, volume, packaged_volume)
TYPES: list[tuple[int, int | None, str, int, int, float, float | None]] = [
    (34, 18, "Tritanium", 1, 1, 0.01, None),
    (35, 18, "Pyerite", 1, 1, 0.01, None),
    (36, 18, "Mexallon", 1, 1, 0.01, None),
    (40, None, "Unmarketable Salvage", 1, 1, 0.01, None),
    (100, 10, "Scrap | Gun", 1, 1, 10.0, 5.0),
    (101, 10, "Ammo Pack", 100, 1, 0.01, None),
    (102, 18, "Ore Chunk", 1, 1, 1.0, None),
    (103, 10, "Hidden Gun", 1, 0, 5.0, None),
    (104, 10, "Plain Item", 1, 1, 5.0, None),
    (105, 10, "Salvaged Gun", 1, 1, 5.0, None),
    (106, 10, "Tiny Item", 1, 1, 5.0, None),
]
# (type_id, material_type_id, quantity)
MATERIALS: list[tuple[int, int, int]] = [
    (100, 34, 200),
    (100, 35, 20),
    (101, 34, 10),
    (102, 34, 100),
    (103, 34, 100),
    (105, 34, 100),
    (105, 40, 10),
    (106, 36, 1),
]


def static_datasets() -> dict[str, tuple[str, list[dict[str, object]]]]:
    """Provide SDE records with representative materials and market paths."""
    groups: list[tuple[int, str, int | None]] = [
        (1031, "Raw Materials", None),
        (18, "Minerals", 1031),
        (9, "Ship Equipment", None),
        (10, "Weapons", 9),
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
                    "portionSize": portion_size,
                    "published": bool(published),
                    "volume": volume,
                    **({"marketGroupID": group} if group is not None else {}),
                    **({"packagedVolume": packaged} if packaged is not None else {}),
                }
                for type_id, group, name, portion_size, published, volume, packaged in TYPES
            ],
        ),
        "typeMaterials": (
            "typeID",
            [
                {
                    "typeID": type_id,
                    "materials": [
                        {"materialTypeID": material_id, "quantity": quantity}
                        for item_id, material_id, quantity in MATERIALS
                        if item_id == type_id
                    ],
                }
                for type_id in sorted({item_id for item_id, _, _ in MATERIALS})
            ],
        ),
    }


def test_legacy_materials_read_from_snapshot() -> None:
    """Keep fixed and randomized materials in the release-pinned adapter."""
    from pfmsoft.eve_argus.application._legacy_materials import (
        legacy_type_materials,
    )
    from pfmsoft.eve_argus.static import (
        TypeMaterials_Material,
        TypeMaterials_RandomizedMaterial,
    )
    from pfmsoft.eve_argus.static import (
        TypeMaterialsRecord as ArgusTypeMaterialsRecord,
    )
    from pfmsoft.eve_argus.static.snapshot import StaticSnapshot

    snapshot = Mock(spec=StaticSnapshot)
    record = converters.typeMaterials(
        {
            "typeID": 100,
            "materials": [{"materialTypeID": 34, "quantity": 200}],
            "randomizedMaterials": [
                {"materialTypeID": 35, "quantityMin": 1, "quantityMax": 3}
            ],
        }
    )
    snapshot.records.return_value = [(100, record)]
    assert legacy_type_materials(snapshot) == {
        100: ArgusTypeMaterialsRecord(
            type_id=100,
            materials=(TypeMaterials_Material(material_type_id=34, quantity=200),),
            randomized_materials=(
                TypeMaterials_RandomizedMaterial(
                    material_type_id=35, quantity_min=1, quantity_max=3
                ),
            ),
        )
    }
    snapshot.records.assert_called_once_with(
        "typeMaterials", converter=converters.typeMaterials
    )


@dataclass(slots=True, kw_only=True, frozen=True)
class Static:
    """Generated records and their derived market paths."""

    types: dict[int, TypesRecord]
    type_materials: dict[int, TypeMaterialsRecord]
    market_groups: dict[int, DerivedMarketGroup]


@pytest.fixture
def static() -> Static:
    """Validate test records with generated converters."""
    datasets = static_datasets()
    types = [converters.types(row) for row in datasets["types"][1]]
    groups = [converters.marketGroups(row) for row in datasets["marketGroups"][1]]
    materials = [converters.typeMaterials(row) for row in datasets["typeMaterials"][1]]
    return Static(
        types={record.typeID: record for record in types},
        type_materials={record.typeID: record for record in materials},
        market_groups=derive_market_groups(groups=groups, types=types),
    )


# (type_id, is_buy, price, volume_remain, in hub system)
ORDERS = [
    (100, False, "50.00", 2, True),
    (100, False, "100.00", 3, True),
    (100, False, "200.00", 5, True),
    (100, False, "1.00", 50, False),
    (101, False, "0.01", 150, True),
    (102, False, "0.01", 1000, True),
    (103, False, "0.01", 1000, True),
    (105, False, "10.00", 1, True),
    (34, True, "1.00", 150, True),
    (34, True, "0.50", 1000, True),
    (34, False, "1.10", 1000, True),
    (35, True, "2.00", 100, True),
    (35, False, "2.20", 100, True),
]


def orders(
    hub: MarketHub = JITA, rows: list[tuple[int, bool, str, int, bool]] = ORDERS
) -> models.MarketOrdersDataset:
    """Build a regional dataset, including an order outside the hub system."""
    by_type: dict[int, list[models.MarketOrderRecord]] = {}
    for order_id, (type_id, is_buy, price, volume, in_hub) in enumerate(rows, 1):
        by_type.setdefault(type_id, []).append(
            models.MarketOrderRecord(
                response_metadata_id=7,
                region_id=hub.region_id,
                duration=90,
                is_buy_order=is_buy,
                issued=RECEIVED,
                location_id=hub.station_id,
                min_volume=1,
                order_id=order_id,
                price=Decimal(price),
                range="station",
                system_id=hub.system_id if in_hub else hub.system_id + 1,
                type_id=type_id,
                volume_remain=volume,
                volume_total=volume,
            )
        )
    return models.MarketOrdersDataset(
        response_metadata_id=7,
        received_at=RECEIVED,
        expires_at="2026-10-18T10:05:00Z",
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


def history(
    type_id: int,
    *,
    average: str = "60.00",
    volume: str = "1",
    newest: str = "2026-10-17",
) -> HistorySummaryRecord:
    """Build a 10-day summary; `start` is the newest date in the window."""
    return HistorySummaryRecord(
        received_at=RECEIVED,
        expires_at=None,
        argus_expires_at=None,
        region_id=JITA.region_id,
        type_id=type_id,
        start=newest,
        end="2026-10-01",
        missing=1,
        highest=Decimal(average),
        average=Decimal(average),
        lowest=Decimal(average),
        order_count=3,
        volume=Decimal(volume),
    )


def deals(
    static: Static,
    *,
    options: ScrapmetalOptions = OPTIONS,
    history_records: dict[int, HistorySummaryRecord] | None = None,
    data: models.MarketOrdersDataset | None = None,
) -> scrapmetal.ScrapmetalHubReport:
    """Collect Jita deals with optional in-memory history."""
    data = data or orders()
    return collect_scrapmetal_deals(
        hub=JITA,
        response=response(data),
        orders=data,
        summaries=calculate_dataset_summaries(data, system_id=JITA.system_id),
        types=static.types,
        type_materials=static.type_materials,
        market_groups=static.market_groups,
        history=None if history_records is None else history_records.get,
        options=options,
        static_release_id="20260101T000000Z",
        generated_at=GENERATED,
    )


def row(
    report: scrapmetal.ScrapmetalHubReport, type_id: int, scenario: str
) -> ScrapmetalDealRow:
    """Find one deal row by input type and scenario."""
    return next(
        item
        for item in report.records
        if item.type_id == type_id and item.scenario == scenario
    )


def test_recovered_quantity_rounds_down() -> None:
    """Fractional recovered units are lost, including fractional yields."""
    assert recovered_quantity(200, Decimal(55)) == 110
    assert recovered_quantity(1, Decimal(55)) == 0
    assert recovered_quantity(10, Decimal("54.5")) == 5


def test_eligible_inputs(static: Static) -> None:
    """Keep published market items with fixed, non-raw-material reprocessing output."""
    assert eligible_input_ids(
        types=static.types,
        type_materials=static.type_materials,
        market_groups=static.market_groups,
    ) == [100, 101, 105, 106]


@pytest.mark.parametrize(
    "changes",
    [
        {"yield_percent": Decimal(101)},
        {"sales_tax": Decimal(-1)},
        {"broker_fee": Decimal(100.5)},
        {"reprocessing_tax": Decimal(-0.1)},
        {"min_profit": Decimal(-1)},
        {"min_margin": Decimal(-1)},
        {"max_slippage": Decimal(-1)},
    ],
)
def test_invalid_options(changes: dict[str, Decimal]) -> None:
    """Reject rates outside 0-100 and negative thresholds."""
    with pytest.raises(ValueError):
        replace(OPTIONS, **changes)


def test_immediate_walk_sizes_the_profitable_portion_count(static: Static) -> None:
    """Walk cheapest input first, and walk material buy books down per portion."""
    report = deals(static)
    gun = row(report, 100, "sell_to_buy_orders")
    # Portion 1: 110 trit @1.00 + 11 pye @2.00 = 132 for 50.
    # Portion 2: 40 @1.00 + 70 @0.50 + 22 = 97 for 50.
    # Portion 3: 110 @0.50 + 22 = 77 for 100, a loss.
    assert gun.status == "profitable"
    assert gun.rank == 1
    assert (gun.portions, gun.units) == (2, 2)
    assert (gun.best_price, gun.worst_price, gun.average_price) == (
        Decimal("50.00"),
        Decimal("50.00"),
        Decimal("50.00"),
    )
    assert gun.total_cost == Decimal("100.00")
    assert gun.gross_proceeds == Decimal("229.00")
    assert gun.net_proceeds == Decimal("229.00")
    assert gun.profit == Decimal("129.00")
    assert gun.margin_percent == Decimal("129.00")
    assert gun.output_slippage_percent == Decimal("13.26")
    assert gun.limit_reason == "marginal portion not profitable"
    assert gun.input_volume_m3 == pytest.approx(10.0)
    assert gun.market_path_names == ("Ship Equipment", "Weapons")
    assert [(m.type_id, m.name, m.quantity) for m in gun.materials] == [
        (34, "Tritanium", 110),
        (35, "Pyerite", 11),
    ]
    assert gun.flags == ()


def test_listing_walk_uses_fixed_five_percent_sell(static: Static) -> None:
    """Listing prices have no depth limit and no slippage."""
    gun = row(deals(static), 100, "list_sell_orders")
    # 110 * 1.10 + 11 * 2.20 = 145.20 per portion; profitable through 100 ISK.
    assert (gun.portions, gun.units) == (5, 5)
    assert gun.total_cost == Decimal("400.00")
    assert gun.gross_proceeds == Decimal("726.00")
    assert gun.profit == Decimal("326.00")
    assert gun.margin_percent == Decimal("81.50")
    assert gun.output_slippage_percent is None
    assert gun.limit_reason == "marginal portion not profitable"


def test_high_slippage_is_thin_and_unranked(static: Static) -> None:
    """Default slippage limit makes the immediate gun row thin."""
    gun = row(
        deals(static, options=replace(OPTIONS, max_slippage=Decimal(10))),
        100,
        "sell_to_buy_orders",
    )
    assert gun.status == "thin"
    assert gun.rank is None
    assert gun.flags == ("high_output_slippage",)


def test_supply_limit_small_profit_and_incomplete(static: Static) -> None:
    """Keep unranked profitable and incomplete rows; drop unlisted or zero rows."""
    report = deals(static)
    ammo = row(report, 101, "sell_to_buy_orders")
    assert (ammo.portions, ammo.units) == (1, 100)
    assert ammo.limit_reason == "input supply exhausted"
    assert ammo.profit == Decimal("4.00")
    assert ammo.status == "profitable" and ammo.rank is None
    for scenario, missing in (
        ("sell_to_buy_orders", "Unmarketable Salvage buy orders"),
        ("list_sell_orders", "Unmarketable Salvage 5% sell"),
    ):
        salvaged = row(report, 105, scenario)
        assert salvaged.status == "incomplete"
        assert salvaged.missing_data == (missing,)
        assert salvaged.best_price == Decimal("10.00")
        assert salvaged.portions == 0
        assert salvaged.total_cost is None and salvaged.profit is None
    assert {item.type_id for item in report.records} == {100, 101, 105}


def test_material_buy_depth_limit(static: Static) -> None:
    """Stop when a material buy book cannot absorb the next portion."""
    rows = [item for item in ORDERS if item[0] != 34 or not item[1]]
    rows.append((34, True, "1.00", 200, True))
    gun = row(
        deals(static, data=orders(rows=rows)),
        100,
        "sell_to_buy_orders",
    )
    assert gun.portions == 1
    assert gun.limit_reason == "Tritanium buy depth exhausted"


def test_fees_are_reported_and_quantized(static: Static) -> None:
    """Fees are percentages of gross; listing cost only applies to listings."""
    options = replace(
        OPTIONS,
        reprocessing_tax=Decimal(10),
        sales_tax=Decimal(5),
        broker_fee=Decimal(2),
    )
    report = deals(static, options=options)
    listed = row(report, 101, "list_sell_orders")
    assert listed.gross_proceeds == Decimal("5.50")
    assert listed.reprocessing_tax == Decimal("0.55")
    assert listed.sales_tax == Decimal("0.28")
    assert listed.listing_cost == Decimal("0.11")
    assert listed.net_proceeds == Decimal("4.56")
    assert listed.profit == Decimal("3.56")
    immediate = row(report, 101, "sell_to_buy_orders")
    assert immediate.listing_cost == Decimal("0.00")
    assert immediate.reprocessing_tax == Decimal("0.50")
    assert immediate.net_proceeds == Decimal("4.25")


def test_min_margin_stops_the_walk(static: Static) -> None:
    """A portion below the minimum margin is not bought."""
    gun = row(
        deals(static, options=replace(OPTIONS, min_margin=Decimal(100))),
        100,
        "sell_to_buy_orders",
    )
    assert gun.portions == 1


def test_history_flags_and_report_range(static: Static) -> None:
    """History is context: stale, far-below, missing, and liquidity flags."""
    records = {
        100: history(100, average="80.00", newest="2026-10-10"),
        34: history(34, volume="100"),
    }
    report = deals(static, history_records=records)
    gun = row(report, 100, "sell_to_buy_orders")
    assert gun.input_history_average == Decimal("80.00")
    assert gun.input_price_vs_history_percent == Decimal("-37.50")
    assert gun.input_history_daily_volume == Decimal("1")
    assert gun.input_history_missing_days == 1
    assert gun.input_history_newest_date == "2026-10-10"
    assert gun.worst_material_name == "Tritanium"
    assert gun.worst_material_days_of_volume == Decimal("2.20")
    assert gun.flags == (
        "input_far_below_history_avg",
        "history_stale",
        "exceeds_daily_volume",
    )
    assert gun.status == "thin" and gun.rank is None
    ammo = row(report, 101, "sell_to_buy_orders")
    assert "input_history_missing" in ammo.flags
    assert report.history_oldest_date == "2026-10-01"
    assert report.history_newest_date == "2026-10-10"
    assert deals(static).history_newest_date is None


def test_zero_volume_history_price_is_not_used(static: Static) -> None:
    """A zero history average means no traded volume, not a zero price."""
    report = deals(static, history_records={100: history(100, average="0", volume="0")})
    gun = row(report, 100, "sell_to_buy_orders")
    assert gun.input_history_average is None
    assert gun.input_price_vs_history_percent is None


def test_report_metadata_and_order(static: Static) -> None:
    """Rows group by scenario, ranked first by margin; staleness uses expiry."""
    report = deals(static)
    assert report.schema_version == 2
    assert report.static_release_id == "20260101T000000Z"
    assert report.system_name == "Jita" and report.region_id == JITA.region_id
    assert report.received_at == RECEIVED
    assert report.generated_at == GENERATED.format_iso()
    assert report.is_stale is True
    assert [(item.scenario, item.type_id) for item in report.records] == [
        ("sell_to_buy_orders", 100),
        ("sell_to_buy_orders", 101),
        ("sell_to_buy_orders", 105),
        ("list_sell_orders", 100),
        ("list_sell_orders", 101),
        ("list_sell_orders", 105),
    ]
    fresh = replace(orders(), expires_at=None, argus_expires_at="2026-10-19T00:00:00Z")
    assert deals(static, data=fresh).is_stale is False
    unknown = replace(orders(), expires_at=None)
    assert deals(static, data=unknown).is_stale is None


def test_mismatched_inputs_rejected(static: Static) -> None:
    """Reject datasets for another region or a different response."""
    data = orders()
    with pytest.raises(ValueError):
        collect_scrapmetal_deals(
            hub=AMARR,
            response=response(data),
            orders=data,
            summaries=calculate_dataset_summaries(data, system_id=JITA.system_id),
            types=static.types,
            type_materials=static.type_materials,
            market_groups=static.market_groups,
            history=None,
            options=OPTIONS,
            static_release_id="20260101T000000Z",
            generated_at=GENERATED,
        )
    with pytest.raises(ValueError):
        collect_scrapmetal_deals(
            hub=JITA,
            response=replace(response(data), response_metadata_id=99),
            orders=data,
            summaries=calculate_dataset_summaries(data, system_id=JITA.system_id),
            types=static.types,
            type_materials=static.type_materials,
            market_groups=static.market_groups,
            history=None,
            options=OPTIONS,
            static_release_id="20260101T000000Z",
            generated_at=GENERATED,
        )


def test_deals_renderers(static: Static) -> None:
    """CSV/JSON keep every row; Markdown ranks per scenario and explains limits."""
    report = deals(static)
    parsed = json.loads(render_scrapmetal_deals_json(report))
    assert parsed["schema_version"] == 2
    assert parsed["static_release_id"] == "20260101T000000Z"
    assert parsed["options"]["min_profit"] == "100"
    assert parsed["records"][0]["profit"] == "129.00"
    assert parsed["records"][2]["profit"] is None
    rendered = render_scrapmetal_deals_csv(report)
    assert "\r" not in rendered
    rows = list(csv.DictReader(StringIO(rendered)))
    assert len(rows) == 6
    assert {row["static_release_id"] for row in rows} == {"20260101T000000Z"}
    assert rows[0]["system_name"] == "Jita"
    assert rows[0]["market_path_names"] == "Ship Equipment/Weapons"
    assert rows[0]["materials"] == "Tritanium x110;Pyerite x11"
    assert rows[0]["output_slippage_percent"] == "13.26"
    assert rows[2]["profit"] == "" and rows[2]["status"] == "incomplete"
    markdown = render_scrapmetal_deals_markdown(report)
    assert "20260101T000000Z" in markdown
    assert markdown.startswith("# Scrapmetal Reprocessing Deals: Jita\n")
    assert "Sell materials to buy orders (immediate)" in markdown
    assert "Post material sell orders at 5% sell price" in markdown
    assert "Scrap \\| Gun" in markdown
    assert "STALE" in markdown
    assert "`Limited by` definitions" in markdown
    assert "Listing cost" in markdown
    assert len(re.findall(r"^\|\s+1 \|", markdown, flags=re.MULTILINE)) == 2


def test_markdown_without_ranked_rows(static: Static) -> None:
    """Empty ranked tables say so instead of rendering nothing."""
    report = deals(static, options=replace(OPTIONS, min_profit=Decimal(10**9)))
    markdown = render_scrapmetal_deals_markdown(report)
    assert markdown.count("No opportunities meet the thresholds") == 2


def price_inputs(
    hub: MarketHub, data: models.MarketOrdersDataset, records: dict
) -> HubPriceInputs:
    """Bundle one hub's snapshot, summaries, and history lookup."""
    return HubPriceInputs(
        hub=hub,
        response=response(data),
        summaries=calculate_dataset_summaries(data, system_id=hub.system_id),
        history=records.get,
    )


def test_price_points(static: Static) -> None:
    """Per-unit break-even values per hub; missing material prices stay empty."""
    jita = orders()
    amarr = orders(AMARR, rows=[(34, True, "2.00", 10, True)])
    summaries = calculate_dataset_summaries(jita, system_id=JITA.system_id)
    trit_buy = summaries.records[34].buy_5
    assert trit_buy is not None
    report = collect_scrapmetal_price_points(
        hubs=(
            price_inputs(JITA, jita, {34: history(34, average="1.50")}),
            price_inputs(AMARR, amarr, {}),
        ),
        types=static.types,
        type_materials=static.type_materials,
        market_groups=static.market_groups,
        yield_percent=Decimal(55),
        static_release_id="20260101T000000Z",
        generated_at=GENERATED,
    )
    assert report.schema_version == 2
    assert report.static_release_id == "20260101T000000Z"
    assert [hub.system_name for hub in report.hubs] == ["Jita", "Amarr"]
    assert report.hubs[0].orders_received_at == RECEIVED
    assert report.hubs[0].history_newest_date == "2026-10-17"
    assert report.hubs[1].history_newest_date is None
    assert [item.type_id for item in report.records] == [101, 105, 100, 106]
    ammo = report.records[0]
    assert ammo.type_name == "Ammo Pack" and ammo.portion_size == 100
    jita_ammo, amarr_ammo = ammo.values
    assert jita_ammo.buy == (trit_buy * 5 / 100).quantize(Decimal("0.01"))
    assert jita_ammo.sell == Decimal("0.06")
    assert jita_ammo.history == Decimal("0.08")
    assert amarr_ammo.buy == Decimal("0.10")
    assert amarr_ammo.sell is None and amarr_ammo.history is None
    assert (ammo.best_buy_hub, ammo.best_buy_value) == ("Amarr", Decimal("0.10"))
    gun = report.records[2]
    assert gun.values[0].sell == Decimal("145.20")
    assert gun.values[0].history is None
    assert gun.values[1].buy is None
    assert gun.unit_volume_m3 == pytest.approx(5.0)
    salvaged = report.records[1]
    assert salvaged.values[0].buy is None and salvaged.best_buy_hub is None
    tiny = report.records[3]
    assert tiny.values[0].buy == Decimal("0.00")


@pytest.mark.parametrize(
    ("volume", "expected"), [(msgspec.UNSET, None), (0, 0.0), (1.5, 1.5)]
)
def test_price_points_preserve_optional_volume(
    static: Static, volume: int | float | msgspec.UnsetType, expected: float | None
) -> None:
    """Distinguish a missing volume from a supplied zero or positive volume."""
    types = dict(static.types)
    types[101] = msgspec.structs.replace(types[101], volume=volume)
    report = collect_scrapmetal_price_points(
        hubs=(),
        types=types,
        type_materials=static.type_materials,
        market_groups=static.market_groups,
        yield_percent=Decimal(55),
        static_release_id="20260101T000000Z",
        generated_at=GENERATED,
    )
    assert (
        next(item for item in report.records if item.type_id == 101).unit_volume_m3
        == expected
    )


def test_price_point_renderers(static: Static) -> None:
    """Wide CSV with per-hub values and source metadata; JSON keeps nesting."""
    jita = orders()
    report = collect_scrapmetal_price_points(
        hubs=(price_inputs(JITA, jita, {}),),
        types=static.types,
        type_materials=static.type_materials,
        market_groups=static.market_groups,
        yield_percent=Decimal(55),
        static_release_id="20260101T000000Z",
        generated_at=GENERATED,
    )
    rows = list(csv.DictReader(StringIO(render_scrapmetal_price_points_csv(report))))
    assert list(rows[0]) == [
        "generated_at",
        "static_release_id",
        "yield_percent",
        "type_id",
        "type_name",
        "market_path_names",
        "portion_size",
        "unit_volume_m3",
        "jita_buy",
        "jita_sell",
        "jita_hist",
        "best_buy_hub",
        "best_buy_value",
        "jita_orders_received_at",
        "jita_history_newest_date",
    ]
    gun = rows[2]
    assert {row["static_release_id"] for row in rows} == {"20260101T000000Z"}
    assert gun["jita_sell"] == "145.20" and gun["jita_hist"] == ""
    assert gun["jita_orders_received_at"] == RECEIVED
    assert gun["market_path_names"] == "Ship Equipment/Weapons"
    parsed = json.loads(render_scrapmetal_price_points_json(report))
    assert parsed["static_release_id"] == "20260101T000000Z"
    assert parsed["hubs"][0]["system_name"] == "Jita"
    assert parsed["records"][2]["values"][0]["sell"] == "145.20"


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
    """Set up real databases and forbid network resource initialization."""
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
                        hub.station_id,
                        hub.region_id * 100 + order_id,
                        int(Decimal(price) * 100),
                        hub.system_id if in_hub else hub.system_id + 1,
                        type_id,
                        volume,
                        volume,
                    )
                    for order_id, (type_id, is_buy, price, volume, in_hub) in enumerate(
                        ORDERS, 1
                    )
                ],
            )
        connection.commit()


def save_history(env: Environment, *, hub: MarketHub = JITA) -> None:
    """Store nine days of history for the gun and Tritanium in one region."""
    with closing(sqlite3.connect(env.history_path)) as connection:
        connection.executescript(history_util.load_table_definitions())
        connection.executemany(
            """INSERT INTO market_history
            (received_at, expires_at, region_id, type_id, average, date_, highest,
             lowest, order_count, volume)
            VALUES ('2026-10-18T12:00:00Z', NULL, ?, ?, ?, ?, ?, ?, 3, ?)""",
            [
                (
                    hub.region_id,
                    type_id,
                    cents,
                    f"2026-10-{day:02d}",
                    cents,
                    cents,
                    volume,
                )
                for type_id, cents, volume in ((100, 6000, 1), (34, 100, 1000))
                for day in range(9, 18)
            ],
        )
        connection.commit()


def invoke(env: Environment, destination: Path, *args: str) -> Result:
    """Run actual registration, readers, collectors, and renderers."""
    return CliRunner().invoke(
        app,
        [
            "reports",
            "scrapmetal",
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


@pytest.mark.parametrize("with_history", [False, True])
def test_scrapmetal_api_collects_deals_and_price_points(
    environment: Environment, with_history: bool
) -> None:
    """Applications receive both structured reports and history availability."""
    from pfmsoft.eve_argus.application.scrapmetal import (
        ScrapmetalEvent,
        ScrapmetalHistoryUnavailable,
        ScrapmetalPrepared,
        ScrapmetalStarted,
        collect_scrapmetal_reports,
    )

    save_orders(environment)
    if with_history:
        save_history(environment)
    events: list[ScrapmetalEvent] = []
    result = collect_scrapmetal_reports(
        environment.settings,
        options=OPTIONS,
        generated_at=GENERATED,
        on_event=events.append,
        argus_static=False,
    )
    assert result.history_available is with_history
    assert [report.system_name for report in result.deals] == [
        hub.system_name for hub in MARKET_HUBS
    ]
    assert result.price_points.static_release_id == "20260101T000000Z"
    assert {report.static_release_id for report in result.deals} == {
        result.price_points.static_release_id
    }
    assert (result.price_points.hubs[0].history_newest_date is not None) is with_history
    assert isinstance(events[0], ScrapmetalPrepared)
    assert sum(isinstance(event, ScrapmetalStarted) for event in events) == len(
        MARKET_HUBS
    )
    assert (
        any(isinstance(event, ScrapmetalHistoryUnavailable) for event in events)
        is not with_history
    )


@pytest.mark.parametrize("with_history", [False, True])
def test_argus_scrapmetal_matches_legacy_without_write_lock(
    environment: Environment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    with_history: bool,
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Keep deal calculations and price points pinned to one Argus generation."""
    from pfmsoft.eve_argus.application import scrapmetal as operation
    from pfmsoft.eve_argus.application.scrapmetal import (
        ScrapmetalEvent,
        ScrapmetalStarted,
        collect_scrapmetal_reports,
    )
    from pfmsoft.eve_argus.static import (
        TypeMaterialsRecord,
        TypeRecord,
        import_release,
    )
    from pfmsoft.eve_argus.static.metadata import supported_schemas
    from pfmsoft.eve_argus.static.source import SdeReleaseSource

    save_orders(environment)
    if with_history:
        save_history(environment)
    collector = Mock(wraps=operation.collect_scrapmetal_deals)
    monkeypatch.setattr(operation, "collect_scrapmetal_deals", collector)
    legacy = collect_scrapmetal_reports(
        environment.settings,
        options=OPTIONS,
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
    assert all(
        isinstance(record, TypeMaterialsRecord)
        for call in collector.call_args_list
        for record in call.kwargs["type_materials"].values()
    )
    assert isinstance(environment.settings, Mock)
    environment.settings.language = "en"
    datasets = static_datasets()
    gun_materials = next(
        row for row in datasets["typeMaterials"][1] if row["typeID"] == 100
    )
    gun_materials["randomizedMaterials"] = [
        {"materialTypeID": 36, "quantityMin": 50, "quantityMax": 100}
    ]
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
        "typeMaterials": datasets["typeMaterials"][1],
        "industryActivities": [],
        "blueprints": [],
        "mapRegions": [],
        "mapSolarSystems": [],
    }.__getitem__
    import_release(environment.settings, source=source)
    run_without_legacy_static(
        """
from pathlib import Path
from unittest.mock import Mock

from pfmsoft.eve_argus.application.scrapmetal import collect_scrapmetal_reports
from pfmsoft.eve_argus.reports.scrapmetal import ScrapmetalOptions
from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings

settings = Mock(spec=EveArgusSettings, language="en")
settings.application_directory = Path(sys.argv[1])
settings.argus_dynamic_database = Path(sys.argv[2])
settings.market_history_database = Path(sys.argv[3])
settings.eve_link_settings = get_settings(settings.application_directory).eve_link_settings
result = collect_scrapmetal_reports(settings, options=ScrapmetalOptions(), argus_static=True)
assert result.price_points.static_release_id == "argus-release"
assert any(row.type_name == "Scrap | Gun" for row in result.price_points.records)
""",
        str(environment.settings.application_directory),
        str(environment.dynamic_path),
        str(environment.history_path),
    )
    legacy_open = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy_open)

    def event_callback(event: ScrapmetalEvent) -> None:
        if isinstance(event, ScrapmetalStarted):
            with closing(
                sqlite3.connect(environment.dynamic_path, timeout=0)
            ) as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.rollback()

    result = collect_scrapmetal_reports(
        environment.settings,
        options=OPTIONS,
        generated_at=GENERATED,
        on_event=event_callback,
    )
    assert result.history_available == legacy.history_available
    assert result.deals == tuple(
        replace(report, static_release_id="argus-release") for report in legacy.deals
    )
    assert result.price_points == replace(
        legacy.price_points, static_release_id="argus-release"
    )
    environment.settings.language = "de"
    output = tmp_path / "argus-scrapmetal"
    cli = CliRunner().invoke(
        app,
        ["reports", "scrapmetal", "--to", str(output), "--quiet"],
        obj={SETTINGS_KEY: environment.settings},
    )
    assert cli.exit_code == 0, (cli.output, cli.exception)
    deals = json.loads(next(output.glob("scrapmetal-deals-Jita-*.json")).read_text())
    prices = json.loads(next(output.glob("scrapmetal-price-points-*.json")).read_text())
    assert deals["static_release_id"] == prices["static_release_id"] == "argus-release"
    assert any(row["type_name"] == "DE Scrap | Gun" for row in deals["records"])
    assert any(row["type_name"] == "DE Scrap | Gun" for row in prices["records"])
    if not with_history:
        assert "history database not found" in cli.output
    legacy_open.assert_not_called()


def test_cli_missing_argus_scrapmetal_never_falls_back(
    environment: Environment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep a missing catalog visible when quiet and do not write files."""
    save_orders(environment)
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    output = tmp_path / "missing-scrapmetal"
    result = invoke(environment, output, "--argus-static", "--quiet")
    assert result.exit_code == 1
    assert "Static catalog" in result.output
    assert not output.exists()
    legacy.assert_not_called()


def test_scrapmetal_preflight_failure_skips_books_and_releases_lock(
    environment: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A preflight rejection precedes book reads and releases resources."""
    from pfmsoft.eve_argus.application.scrapmetal import (
        ScrapmetalEvent,
        ScrapmetalPrepared,
        collect_scrapmetal_reports,
    )
    from pfmsoft.eve_argus.dynamic import read

    save_orders(environment)
    read_orders = Mock(wraps=read.market_orders)
    monkeypatch.setattr(read, "market_orders", read_orders)

    def preflight(event: ScrapmetalEvent) -> None:
        if isinstance(event, ScrapmetalPrepared):
            raise ValueError("preflight rejected")

    with pytest.raises(ValueError, match="preflight rejected"):
        collect_scrapmetal_reports(
            environment.settings,
            options=OPTIONS,
            on_event=preflight,
            argus_static=False,
        )
    read_orders.assert_not_called()
    with closing(sqlite3.connect(environment.dynamic_path, timeout=0)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.rollback()


def test_cli_registered_with_options() -> None:
    """The command is registered under reports and exposes calculation options."""
    runner = CliRunner()
    assert "scrapmetal" in runner.invoke(app, ["reports", "--help"]).output
    result = runner.invoke(app, ["reports", "scrapmetal", "--help"])
    assert result.exit_code == 0
    for option in (
        "--to",
        "--overwrite",
        "--quiet",
        "--yield-percent",
        "--reprocessing-tax",
        "--sales-tax",
        "--broker-fee",
        "--min-profit",
        "--min-margin",
        "--max-slippage",
    ):
        assert option in result.output


def test_cli_writes_all_outputs_without_history(
    environment: Environment, tmp_path: Path
) -> None:
    """Missing history warns and continues; options reach every output."""
    save_orders(environment)
    destination = tmp_path / "reports"
    result = invoke(
        environment, destination, "--quiet", "--sales-tax", "5", "--min-profit", "100"
    )
    assert result.exit_code == 0, result.output
    assert "Wrote" not in result.output
    assert "market history database not found" in result.output
    assert "eve-argus fetch market-history --hubs --scrapmetal" in result.output
    assert "order snapshot has expired" in result.output
    names = sorted(path.name for path in destination.iterdir())
    assert len(names) == 17
    stamp = file_safe_string(RECEIVED)
    for hub in MARKET_HUBS:
        for suffix in ("md", "csv", "json"):
            assert f"scrapmetal-deals-{hub.system_name}-{stamp}.{suffix}" in names
    assert sum(name.startswith("scrapmetal-price-points-") for name in names) == 2
    parsed = json.loads(
        (destination / f"scrapmetal-deals-Jita-{stamp}.json").read_text()
    )
    assert parsed["static_release_id"] == "20260101T000000Z"
    assert parsed["options"]["sales_tax"] == "5"
    assert parsed["history_newest_date"] is None
    gun = next(
        item
        for item in parsed["records"]
        if item["type_id"] == 100 and item["scenario"] == "sell_to_buy_orders"
    )
    assert gun["sales_tax"] == "11.45" and gun["status"] == "thin"
    points = next(destination.glob("scrapmetal-price-points-*.csv")).read_text()
    header = points.splitlines()[0].split(",")
    assert "rens_hist" in header and "amarr_orders_received_at" in header
    assert {row["static_release_id"] for row in csv.DictReader(StringIO(points))} == {
        "20260101T000000Z"
    }


def test_cli_rejects_stale_derived_data(
    environment: Environment, tmp_path: Path
) -> None:
    """Reject derived paths from another release before writing reports."""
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


@pytest.mark.parametrize("portion_size", [msgspec.UNSET, 0, -1])
def test_missing_or_invalid_portion_size_is_rejected(
    static: Static, portion_size: int | msgspec.UnsetType
) -> None:
    """Do not calculate reprocessing with an unknown or invalid denominator."""
    types = dict(static.types)
    types[100] = msgspec.structs.replace(types[100], portionSize=portion_size)
    with pytest.raises(ValueError, match=r"type 100.*portionSize.*roll back"):
        eligible_input_ids(
            types=types,
            type_materials=static.type_materials,
            market_groups=static.market_groups,
        )


def test_cli_reports_incompatible_material_records(
    tmp_path: Path,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
) -> None:
    """Report the affected dataset and release when conversion fails."""
    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(dynamic_util.load_table_definitions())
    datasets = static_datasets()
    datasets["typeMaterials"] = (
        "typeID",
        [{"typeID": 100, "materials": [{"materialTypeID": 34, "quantity": "bad"}]}],
    )
    make_report_sde(dynamic_path, datasets)
    settings = Mock(spec=EveArgusSettings)
    settings.application_directory = tmp_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.argus_dynamic_database = dynamic_path
    settings.market_history_database = tmp_path / "missing-history.sqlite"
    environment = Environment(
        settings=settings,
        dynamic_path=dynamic_path,
        history_path=settings.market_history_database,
    )
    save_orders(environment)
    destination = tmp_path / "invalid"
    result = invoke(environment, destination, "--quiet")
    assert result.exit_code == 1
    assert "typeMaterials" in result.stderr
    assert "20260101T000000Z" in result.stderr
    assert "Update to the latest SDE release" in result.stderr
    assert "eve-argus static sync" in result.stderr
    assert not destination.exists()


def test_cli_uses_history_when_available(
    environment: Environment, tmp_path: Path
) -> None:
    """History adds context to deals and price points for hubs that have it."""
    save_orders(environment)
    save_history(environment)
    destination = tmp_path / "reports"
    result = invoke(environment, destination)
    assert result.exit_code == 0, result.output
    assert "Wrote" in result.output
    assert "No market history for Amarr" in result.output
    assert "No market history for Jita" not in result.output
    stamp = file_safe_string(RECEIVED)
    parsed = json.loads(
        (destination / f"scrapmetal-deals-Jita-{stamp}.json").read_text()
    )
    assert parsed["history_newest_date"] == "2026-10-18"
    gun = next(item for item in parsed["records"] if item["type_id"] == 100)
    assert gun["input_history_average"] == "60.00"
    points = json.loads(
        next(destination.glob("scrapmetal-price-points-*.json")).read_text()
    )
    assert points["hubs"][0]["history_newest_date"] == "2026-10-18"
    assert points["hubs"][1]["history_newest_date"] is None


def test_cli_missing_orders_writes_nothing(
    environment: Environment, tmp_path: Path
) -> None:
    """Every hub snapshot is required before anything is written."""
    save_orders(environment, hubs=[JITA])
    destination = tmp_path / "reports"
    result = invoke(environment, destination)
    assert result.exit_code == 1
    assert "Amarr" in result.output
    assert "eve-argus fetch market-orders --hubs" in result.output
    assert not destination.exists()


def test_cli_existing_outputs_require_overwrite(
    environment: Environment, tmp_path: Path
) -> None:
    """Existing deal files are preserved unless --overwrite is passed."""
    save_orders(environment)
    destination = tmp_path / "reports"
    assert invoke(environment, destination, "--quiet").exit_code == 0
    path = destination / f"scrapmetal-deals-Jita-{file_safe_string(RECEIVED)}.csv"
    path.write_text("keep")
    result = invoke(environment, destination, "--quiet")
    assert result.exit_code == 1 and "--overwrite" in result.output
    assert path.read_text() == "keep"
    result = invoke(environment, destination, "--quiet", "--overwrite")
    assert result.exit_code == 0, result.output
    assert path.read_text() != "keep"


@pytest.mark.parametrize(
    "args",
    [
        ("--yield-percent", "101"),
        ("--sales-tax", "-1"),
        ("--min-profit", "-5"),
    ],
)
def test_cli_rejects_out_of_range_options(
    environment: Environment, tmp_path: Path, args: tuple[str, str]
) -> None:
    """Typer rejects invalid ranges before any database is read."""
    result = invoke(environment, tmp_path / "reports", *args)
    assert result.exit_code == 2
    assert not (tmp_path / "reports").exists()
