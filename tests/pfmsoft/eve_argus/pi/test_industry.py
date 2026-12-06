"""Verify steady PI supply costs separately from whole-cycle procurement."""

from decimal import Decimal
from unittest.mock import Mock

import pytest

from pfmsoft.eve_argus.pi import industry as pi_industry
from pfmsoft.eve_argus.pi.catalog import load_catalog
from pfmsoft.eve_argus.pi.industry import FactoryConfig, PiAllocation, PiPlanner
from pfmsoft.eve_argus.pi.models import Tier

D = Decimal


def test_steady_supply_and_rounded_shopping_are_separate() -> None:
    """Seven P2 consume seven unit costs but require two procurement cycles."""
    planner = PiPlanner(
        config=FactoryConfig(),
        prices={2396: D(100), 2399: D(100), 2329: D(3000)},
        cutoff=D(".08"),
        transportation=D(".033"),
    )
    supply = planner.supply(2329, mode="mixed")
    assert supply.unit_cost == D(2224)
    assert supply.external_input_value == D(1600)
    for required, produced in ((7, 10), (12, 15)):
        allocation = PiAllocation(source=supply, quantity=required)
        assert allocation.cost == D(2224) * required
        procurement = planner.procure((allocation,))
        assert {p.type_id: p.quantity for p in procurement.shopping} == {
            2396: produced * 8,
            2399: produced * 8,
        }
        step = procurement.steps[0]
        assert step.required == required
        assert step.produced == produced
        assert step.leftover == produced - required
    procurement = planner.procure((PiAllocation(source=supply, quantity=7),))
    assert procurement.total == D(22240)
    assert procurement.input_transport_cost == D(528)
    assert procurement.total_with_transport == D(22768)


def test_separate_factory_rates_and_shared_whole_cycle_demand() -> None:
    """P2 exports use the producer rate; P3 imports use the receiving rate."""
    catalog = load_catalog()
    prices = {t: D(100) if m.tier == Tier.P1 else D(100000) for t, m in catalog.items()}
    planner = PiPlanner(
        config=FactoryConfig(p1_p2_tax=D(".06"), p2_p4_tax=D(".10")),
        prices=prices,
        cutoff=D(".08"),
        transportation=D(0),
    )
    robotics = planner.supply(9848, mode="make")
    parts = planner.supply(3689, mode="make")
    assert robotics.unit_cost == D(69680) / 3
    procurement = planner.procure(
        (
            PiAllocation(source=robotics, quantity=2),
            PiAllocation(source=parts, quantity=7),
        )
    )
    part_step = next(s for s in procurement.steps if s.type_id == 3689)
    assert part_step.required == 17
    assert part_step.produced == 20
    assert part_step.leftover == 3
    robot_step = next(s for s in procurement.steps if s.type_id == 9848)
    assert robot_step.import_tax == D(7200)
    assert robot_step.export_tax == D(18000)


def test_p4_local_p3_and_direct_p1() -> None:
    """Local P3 stages have no export/reimport; direct Water is still purchased."""
    catalog = load_catalog()
    planner = PiPlanner(
        config=FactoryConfig(p1_p2_tax=D(".06"), p2_p4_tax=D(".10")),
        prices={t: D(100) for t in catalog},
        cutoff=D(".08"),
        transportation=D(0),
    )
    source = planner.supply(2875, mode="make")
    assert source.unit_cost == D(331520)
    assert source.external_input_value == D(132000)
    procurement = planner.procure((PiAllocation(source=source, quantity=1),))
    root = next(s for s in procurement.steps if s.type_id == 2875)
    assert root.import_tax == D(800)
    local = [s for s in procurement.steps if catalog[s.type_id].tier == Tier.P3]
    assert local
    assert all(s.export_tax == 0 for s in local)
    assert next(p for p in procurement.shopping if p.type_id == 3645).quantity == 40


@pytest.mark.parametrize(
    ("price", "choice"),
    [(D(2400), "market"), (D(2224) / D(".92"), "p1-p2"), (None, "p1-p2")],
)
def test_cutoff_and_available_alternatives(price: Decimal | None, choice: str) -> None:
    """Compare steady delivered costs, never rounded procurement expenditure."""
    prices = {2396: D(100), 2399: D(100)}
    if price is not None:
        prices[2329] = price
    planner = PiPlanner(
        config=FactoryConfig(),
        prices=prices,
        cutoff=D(".08"),
        transportation=D(0),
    )
    assert planner.supply(2329, mode="mixed").profile == choice
    prices.pop(2396)
    unavailable = PiPlanner(
        config=FactoryConfig(),
        prices=prices,
        cutoff=D(".08"),
        transportation=D(0),
    )
    selected = unavailable.supply(2329, mode="mixed")
    assert selected.profile == "market"
    assert (selected.unit_cost is None) == (price is None)
    assert selected.warnings


@pytest.mark.parametrize("rate", [D("-1"), D("1.01"), D("NaN")])
def test_factory_rates_are_validated(rate: Decimal) -> None:
    """Reject invalid customs assumptions before calculating quotes."""
    with pytest.raises(ValueError):
        FactoryConfig(p1_p2_tax=rate)


def test_local_and_exported_p3_share_cycles_but_not_export_charges() -> None:
    """Stock retained beside P4 production is not exported with direct P3 supply."""
    planner = PiPlanner(
        config=FactoryConfig(),
        prices={t: D(100) for t in load_catalog()},
        cutoff=D(".08"),
        transportation=D(0),
    )
    allocations = (
        PiAllocation(source=planner.supply(2351, mode="make"), quantity=2),
        PiAllocation(source=planner.supply(2875, mode="make"), quantity=1),
    )
    for roots in (allocations, tuple(reversed(allocations))):
        procurement = planner.procure(roots)
        stage = next(s for s in procurement.steps if s.type_id == 2351)
        assert (stage.required, stage.produced, stage.leftover) == (8, 9, 1)
        assert stage.exported == 2
        assert stage.export_tax == D(7200)
        assert stage.leftover_location.value == "on-planet"


def test_missing_price_preserves_whole_quantities_and_known_customs() -> None:
    """Unknown outlay is not confused with known taxes or zero disabled hauling."""
    planner = PiPlanner(
        config=FactoryConfig(),
        prices={2399: D(100)},
        cutoff=D(".08"),
        transportation=D(0),
    )
    source = planner.supply(2329, mode="make")
    assert source.unit_cost is None
    assert source.customs_cost == D(624)
    procurement = planner.procure((PiAllocation(source=source, quantity=7),))
    assert {p.quantity for p in procurement.shopping} == {80}
    assert procurement.total is None
    assert procurement.input_transport_cost == 0
    assert procurement.steps[0].import_tax == D(1920)
    assert procurement.steps[0].export_tax == D(4320)


def test_all_pi_routes_resolve_without_combination_enumeration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A PI-heavy dependency set remains a cached linear supply calculation."""
    planner = PiPlanner(
        config=FactoryConfig(),
        prices={t: D(100) for t in load_catalog()},
        cutoff=D(".08"),
        transportation=D(".033"),
    )
    customs = Mock(wraps=pi_industry.import_tax)
    monkeypatch.setattr(pi_industry, "import_tax", customs)
    for type_id in planner.catalog:
        if planner.can_build(type_id):
            planner.supply(type_id, mode="make")
    calls = customs.call_count
    for type_id in planner.catalog:
        if planner.can_build(type_id):
            planner.supply(type_id, mode="make")
    assert customs.call_count == calls
    assert calls < 400
