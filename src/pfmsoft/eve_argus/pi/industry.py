"""Steady-state PI supply and a separate, whole-cycle procurement illustration."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Literal

from pfmsoft.eve_argus.pi.catalog import get_material, load_catalog
from pfmsoft.eve_argus.pi.costing import export_tax, import_tax
from pfmsoft.eve_argus.pi.models import CostBoundary, Material, Tier, validate_tax_rate

D = Decimal
DEFAULT_FACTORY_TAX = D(".06")
Mode = Literal["mixed", "make"]
Profile = Literal["market", "p1-p2", "p2-p4"]


def _sum(values: Iterable[Decimal | None]) -> Decimal | None:
    """Retain unknown required values rather than reporting a partial quote."""
    total = D(0)
    for value in values:
        if value is None:
            return None
        total += value
    return total


@dataclass(frozen=True, slots=True, kw_only=True)
class FactoryConfig:
    """Effective customs fractions; no inferred locations, capacity, or extraction."""

    p1_p2_tax: Decimal = DEFAULT_FACTORY_TAX
    p2_p4_tax: Decimal = DEFAULT_FACTORY_TAX

    def __post_init__(self) -> None:
        """Validate both independently configured factory rates."""
        validate_tax_rate(self.p1_p2_tax)
        validate_tax_rate(self.p2_p4_tax)


@dataclass(frozen=True, slots=True, kw_only=True)
class PiInput:
    """Whole ingredient units per cycle, with the chosen upstream supply."""

    quantity: int
    source: PiSupply


@dataclass(frozen=True, slots=True, kw_only=True)
class PiSupply:
    """Unit costs at a declared boundary, never rounded to procurement batches.

    External input value excludes customs and internal transfer values. Inputs
    retain their own producing profile; customs rates need not match downstream.
    """

    type_id: int
    profile: Profile
    boundary: CostBoundary
    output_quantity: int
    unit_cost: Decimal | None
    external_input_value: Decimal | None
    customs_cost: Decimal = D(0)
    tax_rate: Decimal | None = None
    inputs: tuple[PiInput, ...] = ()
    reason: str = ""
    warnings: tuple[str, ...] = ()

    @property
    def built(self) -> bool:
        """Distinguish owned PI production from external market purchases."""
        return self.profile != "market"


@dataclass(frozen=True, slots=True, kw_only=True)
class PiAllocation:
    """Steady supply units consumed by one industry product/strategy."""

    source: PiSupply
    quantity: int

    def __post_init__(self) -> None:
        """Require positive whole quantities consumed by the industry operation."""
        if type(self.quantity) is not int or self.quantity <= 0:
            raise ValueError("PI allocation quantity must be a positive integer.")

    @property
    def cost(self) -> Decimal | None:
        """Allocated production cost, not rounded procurement expenditure."""
        return (
            None
            if self.source.unit_cost is None
            else self.source.unit_cost * self.quantity
        )

    @property
    def external_value(self) -> Decimal | None:
        """Jita purchase value attributed to consumed steady-state units."""
        return (
            None
            if self.source.external_input_value is None
            else self.source.external_input_value * self.quantity
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcurementStep:
    """Whole cycles and customs for one material/factory profile.

    Local and exported requirements share production on the same profile. Surplus
    stays local when there is local demand, otherwise it is exported as stock.
    """

    type_id: int
    profile: Profile
    required: int
    cycles: int
    produced: int
    leftover: int
    leftover_location: CostBoundary
    exported: int
    import_tax: Decimal
    export_tax: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class PiPurchase:
    """Whole external units to buy for the illustrated PI cycles."""

    type_id: int
    quantity: int
    unit_price: Decimal | None

    @property
    def cost(self) -> Decimal | None:
        """Missing quotes leave procurement expenditure unavailable."""
        return None if self.unit_price is None else self.unit_price * self.quantity


@dataclass(frozen=True, slots=True, kw_only=True)
class PiProcurement:
    """Illustrative procurement outlay; never an industry profitability input."""

    shopping: tuple[PiPurchase, ...]
    steps: tuple[ProcurementStep, ...]
    input_transport_cost: Decimal | None

    @property
    def total(self) -> Decimal | None:
        """Include purchases and actual whole-cycle customs, excluding hauling."""
        return _sum(
            (
                *(p.cost for p in self.shopping),
                *(s.import_tax + s.export_tax for s in self.steps),
            )
        )

    @property
    def total_with_transport(self) -> Decimal | None:
        """Procurement outlay including external inbound hauling only."""
        return _sum((self.total, self.input_transport_cost))


class PiPlanner:
    """Resolve linear PI supply once per profile, then illustrate integer cycles."""

    def __init__(
        self,
        *,
        config: FactoryConfig,
        prices: Mapping[int, Decimal],
        cutoff: Decimal,
        transportation: Decimal,
    ) -> None:
        """Use explicit stored prices and report assumptions without I/O."""
        validate_tax_rate(cutoff)
        if not transportation.is_finite() or transportation < 0:
            raise ValueError("PI transportation factor must be finite and nonnegative.")
        if any(not price.is_finite() or price < 0 for price in prices.values()):
            raise ValueError("PI prices must be finite and nonnegative.")
        self.config = config
        self.prices = prices
        self.cutoff = cutoff
        self.transportation = transportation
        self.catalog = load_catalog()
        self._cache: dict[tuple[int, Mode, bool], PiSupply] = {}

    def can_build(self, type_id: int) -> bool:
        """Only P2-P4 factory output is eligible; P1 is always purchased."""
        material = self.catalog.get(type_id)
        return material is not None and material.tier >= Tier.P2

    def _market(self, type_id: int) -> PiSupply:
        material = get_material(self.catalog, type_id=type_id)
        price = self.prices.get(type_id)
        return PiSupply(
            type_id=type_id,
            profile="market",
            boundary=CostBoundary.OFF_PLANET,
            output_quantity=1,
            unit_cost=price,
            external_input_value=price,
            reason="Buy at Jita sell 5%.",
            warnings=()
            if price is not None
            else (f"Missing Jita sell 5% price for PI {material.name} ({type_id}).",),
        )

    def _rate(self, material: Material) -> Decimal:
        return (
            self.config.p1_p2_tax if material.tier == Tier.P2 else self.config.p2_p4_tax
        )

    def _build(self, type_id: int, *, mode: Mode, exported: bool) -> PiSupply:
        material = get_material(self.catalog, type_id=type_id)
        rate = self._rate(material)
        inputs: list[PiInput] = []
        for ingredient in material.inputs:
            child = self.catalog[ingredient.type_id]
            match child.tier:
                case Tier.P1:
                    source = self._market(child.type_id)
                case Tier.P2:
                    source = self.supply(child.type_id, mode=mode, receiving=True)
                case Tier.P3:
                    source = self._build(child.type_id, mode=mode, exported=False)
                case _:
                    raise ValueError(
                        f"Unsupported PI factory ingredient tier: {child.tier}."
                    )
            inputs.append(PiInput(quantity=ingredient.quantity, source=source))
        imported = sum(
            (
                import_tax(
                    material=self.catalog[i.source.type_id],
                    quantity=i.quantity,
                    tax_rate=rate,
                )
                for i in inputs
                if i.source.boundary == CostBoundary.OFF_PLANET
            ),
            D(0),
        )
        exported_tax = (
            export_tax(
                material=material, quantity=material.output_quantity, tax_rate=rate
            )
            if exported
            else D(0)
        )
        acquisition = _sum(
            None if i.source.unit_cost is None else i.quantity * i.source.unit_cost
            for i in inputs
        )
        external = _sum(
            None
            if i.source.external_input_value is None
            else i.quantity * i.source.external_input_value
            for i in inputs
        )
        return PiSupply(
            type_id=type_id,
            profile="p1-p2" if material.tier == Tier.P2 else "p2-p4",
            boundary=CostBoundary.OFF_PLANET if exported else CostBoundary.ON_PLANET,
            output_quantity=material.output_quantity,
            unit_cost=None
            if acquisition is None
            else (acquisition + imported + exported_tax) / material.output_quantity,
            external_input_value=None
            if external is None
            else external / material.output_quantity,
            customs_cost=(
                sum((i.quantity * i.source.customs_cost for i in inputs), D(0))
                + imported
                + exported_tax
            )
            / material.output_quantity,
            tax_rate=rate,
            inputs=tuple(inputs),
            reason="Factory production.",
            warnings=tuple(dict.fromkeys(w for i in inputs for w in i.source.warnings)),
        )

    def supply(self, type_id: int, *, mode: Mode, receiving: bool = False) -> PiSupply:
        """Choose steady delivered supply; receiving P2 includes its common import."""
        if mode not in ("mixed", "make"):
            raise ValueError("Unknown PI sourcing mode.")
        key = (type_id, mode, receiving)
        if key in self._cache:
            return self._cache[key]
        market = self._market(type_id)
        if not self.can_build(type_id):
            return market
        build = self._build(type_id, mode=mode, exported=True)
        selected = build
        if mode == "mixed":
            material = self.catalog[type_id]
            common_import = (
                import_tax(
                    material=material, quantity=1, tax_rate=self.config.p2_p4_tax
                )
                if receiving
                else D(0)
            )
            buy_cost = (
                None
                if market.unit_cost is None
                else market.unit_cost * (1 + self.transportation) + common_import
            )
            build_cost = (
                None
                if build.unit_cost is None or build.external_input_value is None
                else build.unit_cost
                + build.external_input_value * self.transportation
                + common_import
            )
            if build_cost is None or (
                buy_cost is not None
                and (
                    build_cost > buy_cost * (1 - self.cutoff) or build_cost == buy_cost
                )
            ):
                selected = replace(
                    market,
                    reason="Buy selected: build unavailable."
                    if build_cost is None
                    else "Buy selected: steady build does not improve the cutoff-qualified cost.",
                    warnings=tuple(
                        dict.fromkeys(
                            market.warnings
                            + (build.warnings if build_cost is None else ())
                        )
                    ),
                )
            else:
                selected = replace(
                    build,
                    reason="Build selected: only priced alternative."
                    if buy_cost is None
                    else "Build selected: steady delivered cost meets the cutoff.",
                    warnings=build.warnings
                    + (
                        (f"PI {material.name}: Jita purchase reference unavailable.",)
                        if buy_cost is None
                        else ()
                    ),
                )
        self._cache[key] = selected
        return selected

    def procure(self, allocations: tuple[PiAllocation, ...]) -> PiProcurement:
        """Aggregate selected routes and round only this separate procurement view."""
        if any(not allocation.source.built for allocation in allocations):
            raise ValueError("PI procurement requires built supply allocations.")
        sources: dict[tuple[int, Profile], PiSupply] = {}
        order: list[tuple[int, Profile]] = []

        def visit(source: PiSupply) -> None:
            key = (source.type_id, source.profile)
            if not source.built or key in sources:
                return
            if source.tax_rate != self._rate(self.catalog[source.type_id]):
                raise ValueError(
                    "PI procurement source and factory profile rates disagree."
                )
            sources[key] = source
            for ingredient in source.inputs:
                visit(ingredient.source)
            order.append(key)

        required: dict[tuple[int, Profile], int] = defaultdict(int)
        local: dict[tuple[int, Profile], int] = defaultdict(int)
        for allocation in allocations:
            visit(allocation.source)
            key = (allocation.source.type_id, allocation.source.profile)
            required[key] += allocation.quantity
        shopping: dict[int, int] = defaultdict(int)
        steps: list[ProcurementStep] = []
        for key in reversed(order):
            source = sources[key]
            material = self.catalog[source.type_id]
            demand = required[key]
            cycles = (demand + source.output_quantity - 1) // source.output_quantity
            produced = cycles * source.output_quantity
            leftover = produced - demand
            exports = demand - local[key] + (leftover if not local[key] else 0)
            customs = D(0)
            rate = self._rate(material)
            for ingredient in source.inputs:
                quantity = ingredient.quantity * cycles
                child = ingredient.source
                if child.built:
                    child_key = (child.type_id, child.profile)
                    required[child_key] += quantity
                    if child.boundary == CostBoundary.ON_PLANET:
                        local[child_key] += quantity
                else:
                    shopping[child.type_id] += quantity
                if child.boundary == CostBoundary.OFF_PLANET:
                    customs += import_tax(
                        material=self.catalog[child.type_id],
                        quantity=quantity,
                        tax_rate=rate,
                    )
            steps.append(
                ProcurementStep(
                    type_id=source.type_id,
                    profile=source.profile,
                    required=demand,
                    cycles=cycles,
                    produced=produced,
                    leftover=leftover,
                    leftover_location=CostBoundary.ON_PLANET
                    if local[key]
                    else CostBoundary.OFF_PLANET,
                    exported=exports,
                    import_tax=customs,
                    export_tax=export_tax(
                        material=material, quantity=exports, tax_rate=rate
                    ),
                )
            )
        purchases = tuple(
            PiPurchase(type_id=t, quantity=q, unit_price=self.prices.get(t))
            for t, q in sorted(shopping.items())
        )
        value = _sum(p.cost for p in purchases)
        return PiProcurement(
            shopping=purchases,
            steps=tuple(steps),
            input_transport_cost=D(0)
            if self.transportation == 0
            else None
            if value is None
            else value * self.transportation,
        )
