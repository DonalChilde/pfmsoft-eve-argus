"""BPC-only production planning and Decimal report economics.

NPC station, Omega, skills 5, no implants or decryptors. Source-backed mechanics
are imported from the project; composition and economic policy stay in this report.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import combinations
from typing import Literal

from pfmsoft.eve_argus.calculations import industry_formulas as formulas
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.pi.industry import (
    DEFAULT_FACTORY_TAX,
    FactoryConfig,
    PiAllocation,
    PiPlanner,
    PiProcurement,
    PiSupply,
)
from pfmsoft.eve_argus.pi.models import Material as PiMaterial

D = Decimal
ZERO = D(0)
DEFAULT_SALES_TAX_RATE = D("0.036")
DEFAULT_BROKER_FEE_RATE = D("0.01")
DEFAULT_TRANSPORTATION_FACTOR = D("0.033")
DEFAULT_BUILD_CUTOFF = D("0.08")
Strategy = Literal["buy-all-inputs", "make-all-inputs", "buy-build-inputs"]


@dataclass(slots=True, kw_only=True, frozen=True)
class Item:
    """Product or material identity; family comes from static classification."""

    type_id: int
    name: str
    portion_size: int | None = 1
    family: Literal["ordinary", "t2", "t2-ship-rig", "unsupported"] = "ordinary"
    meta_level: int | None = None
    market_path: str | None = None
    volume: Decimal | None = None
    group_id: int | None = None
    group_name: str = "Unknown group"
    category_id: int | None = None
    category_name: str = "Unknown category"


@dataclass(slots=True, kw_only=True, frozen=True)
class Material:
    """Unmodified static recipe quantity."""

    type_id: int
    quantity: int


@dataclass(slots=True, kw_only=True, frozen=True)
class Blueprint:
    """Single-output manufacturing recipe with optional source invention route."""

    blueprint_id: int
    product_id: int
    output: int
    max_runs: int
    materials: tuple[Material, ...]
    manufacturing_seconds: int
    copying_seconds: int | None
    science_skills: int = 0
    copying_materials: tuple[Material, ...] = ()


@dataclass(slots=True, kw_only=True, frozen=True)
class Invention:
    """Source BPO route to one successful invented BPC."""

    source_blueprint_id: int
    target_blueprint_id: int
    base_probability: Decimal
    licensed_runs: int
    seconds: int
    materials: tuple[Material, ...]


@dataclass(slots=True, kw_only=True, frozen=True)
class Original:
    """Real or hypothetical BPO access; hypothetical access has no item ID."""

    blueprint_id: int
    item_id: int | None
    me: int
    te: int
    quantity: int = -1


@dataclass(slots=True, kw_only=True, frozen=True)
class Source:
    """Source receipt/freshness, without implying cross-source alignment."""

    label: str
    reference: str
    received_at: str
    expires_at: str | None = None
    argus_expires_at: str | None = None
    history_stale_days: int | None = None

    def freshness(self, *, now: datetime) -> str:
        """Use history receipt age, otherwise prefer Argus expiry."""
        if self.history_stale_days is not None:
            if self.history_stale_days < 0:
                raise ValueError("History stale days must be nonnegative.")
            received = datetime.fromisoformat(self.received_at.replace("Z", "+00:00"))
            if received.tzinfo is None:
                raise ValueError(f"Receipt lacks timezone: {self.label}")
            return (
                "stale"
                if now - received > timedelta(days=self.history_stale_days)
                else "fresh"
            )
        expiry = self.argus_expires_at or self.expires_at
        if expiry is None:
            return "unknown"
        instant = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
        if instant.tzinfo is None:
            raise ValueError(f"Expiry lacks timezone: {self.label}")
        return "stale" if instant <= now else "fresh"


@dataclass(slots=True, kw_only=True, frozen=True)
class Market:
    """Station order prices/depth plus regional history; missing values stay None."""

    station_id: int
    type_id: int
    buy: Decimal | None = None
    sell: Decimal | None = None
    buy_depth: int | None = None
    sell_depth: int | None = None
    history_price: Decimal | None = None
    daily_sales: Decimal | None = None
    history_start: str | None = None
    history_end: str | None = None
    days_present: int = 0


@dataclass(slots=True, kw_only=True)
class Inputs:
    """Normalized explicit inputs shared by synthetic and read-only adapters."""

    items: dict[int, Item]
    blueprints: dict[int, Blueprint]
    inventions: tuple[Invention, ...]
    originals: tuple[Original, ...]
    reaction_products: set[int]
    adjusted_prices: dict[int, Decimal]
    input_prices: dict[int, Decimal]
    indices: dict[str, Decimal]
    markets: dict[tuple[int, int], Market]
    sources: list[Source]
    scope: str
    system_id: int
    system_name: str
    static_release_id: str | None = None
    warnings: list[str] = field(default_factory=list[str])


@dataclass(slots=True, kw_only=True, frozen=True)
class Charges:
    """Unrounded monetary components, each applied to activity PTV."""

    eiv: Decimal | None
    ptv: Decimal | None
    index: Decimal | None
    facility: Decimal | None
    scc: Decimal | None

    @property
    def total(self) -> Decimal | None:
        """Do not present a partial fee as a complete charge."""
        return known_sum((self.index, self.facility, self.scc))


@dataclass(slots=True, kw_only=True, frozen=True)
class Job:
    """Copy, invention, or manufacturing step with input blueprint references."""

    job_id: str
    activity: str
    blueprint_id: int
    runs: int
    me: int
    te: int
    duration: Decimal
    charges: Charges
    dependencies: tuple[str, ...] = ()
    original_item_id: int | None = None
    licensed_runs: int | None = None
    remaining_runs: int = 0
    inputs: tuple[Material, ...] = ()

    @property
    def total_fee(self) -> Decimal | None:
        """Installation fee only; input values are counted in the shopping list."""
        return self.charges.total


@dataclass(slots=True, kw_only=True)
class Node:
    """Aggregated manufacturing demand; surplus has no residual-value credit."""

    type_id: int
    blueprint_id: int
    required: int
    produced: int
    me: int
    te: int
    materials: tuple[Material, ...]
    job_ids: tuple[str, ...]
    cost: Decimal | None = None
    probability: Decimal | None = None
    attempts_per_bpc: int = 0
    bpcs: int = 0
    preparation_cost: Decimal | None = None
    external_input_value: Decimal | None = None

    def cost_with_inbound_transport(self, *, factor: Decimal) -> Decimal | None:
        """Include transport of external inputs, not internal transfers or fees."""
        transport = (
            ZERO
            if factor == 0
            else None
            if self.external_input_value is None
            else self.external_input_value * factor
        )
        return known_sum((self.cost, transport))


@dataclass(slots=True, kw_only=True, frozen=True)
class Purchase:
    """External input, valued only at Jita station sell 5%."""

    type_id: int
    quantity: int
    unit_price: Decimal | None
    reason: str

    @property
    def cost(self) -> Decimal | None:
        """Unknown prices invalidate the total rather than becoming free."""
        return None if self.unit_price is None else self.unit_price * self.quantity


@dataclass(slots=True, kw_only=True, frozen=True)
class Outcome:
    """One station sale-price basis, with fixed production and transport costs."""

    station_id: int
    basis: str
    price: Decimal | None
    depth: int | None
    gross: Decimal | None
    fees: Decimal | None
    sales_tax: Decimal | None
    broker_fee: Decimal | None
    net_per_unit: Decimal | None
    profit_per_unit: Decimal | None
    total_profit: Decimal | None
    return_pct: Decimal | None
    status: str


@dataclass(slots=True, kw_only=True, frozen=True)
class InputDecision:
    """One aggregated manufacturing input's selected source and landed costs."""

    type_id: int
    quantity: int
    choice: Literal["buy", "build"]
    buy_cost: Decimal | None
    chosen_cost: Decimal | None
    savings_pct: Decimal | None
    reason: str


@dataclass(slots=True, kw_only=True)
class Plan:
    """One product/strategy reference batch, retained even if incomplete."""

    type_id: int
    strategy: Strategy
    reference_runs: int
    produced: int = 0
    nodes: list[Node] = field(default_factory=list[Node])
    jobs: list[Job] = field(default_factory=list[Job])
    shopping: list[Purchase] = field(default_factory=list[Purchase])
    warnings: list[str] = field(default_factory=list[str])
    outcomes: list[Outcome] = field(default_factory=list[Outcome])
    total: Decimal | None = None
    unit_cost: Decimal | None = None
    input_transport_cost: Decimal | None = None
    output_transport_cost: Decimal | None = None
    input_decisions: list[InputDecision] = field(default_factory=list[InputDecision])
    pi_inputs: list[PiAllocation] = field(default_factory=list[PiAllocation])
    pi_decisions: list[PiAllocation] = field(default_factory=list[PiAllocation])
    pi_procurement: PiProcurement | None = None

    @property
    def pi_cost(self) -> Decimal | None:
        """Steady-state production attributed to PI consumed by this plan."""
        return known_sum(allocation.cost for allocation in self.pi_inputs)

    @property
    def pi_external_value(self) -> Decimal | None:
        """Attributed Jita inputs, not the full PI procurement illustration."""
        return known_sum(allocation.external_value for allocation in self.pi_inputs)

    @property
    def pi_customs_cost(self) -> Decimal:
        """Known steady-state customs included in allocated PI production cost."""
        return sum(
            (
                allocation.source.customs_cost * allocation.quantity
                for allocation in self.pi_inputs
            ),
            ZERO,
        )

    @property
    def transportation_cost(self) -> Decimal | None:
        """Require both transportation legs before presenting their total."""
        return known_sum((self.input_transport_cost, self.output_transport_cost))

    @property
    def total_with_transport(self) -> Decimal | None:
        """Include transport without replacing the underlying production cost."""
        return known_sum((self.total, self.transportation_cost))

    @property
    def unit_cost_with_transport(self) -> Decimal | None:
        """Allocate both transport legs across the entire produced output."""
        total = self.total_with_transport
        return None if total is None or not self.produced else total / self.produced

    @property
    def status(self) -> str:
        """Only complete production costs qualify for profit calculations."""
        return "complete" if self.total is not None else "incomplete"

    @property
    def anchor(self) -> str:
        """Stable cross-format and CSV detail link."""
        return f"production-{self.type_id}-{self.strategy}"


@dataclass(slots=True, kw_only=True, frozen=True)
class Report:
    """Canonical model rendered into CSV, HTML, and optional Markdown."""

    data: Inputs
    plans: tuple[Plan, ...]
    generated_at: datetime
    sales_tax_rate: Decimal = DEFAULT_SALES_TAX_RATE
    broker_fee_rate: Decimal = DEFAULT_BROKER_FEE_RATE
    transportation_factor: Decimal = DEFAULT_TRANSPORTATION_FACTOR
    build_cutoff: Decimal = DEFAULT_BUILD_CUTOFF
    pi_config: FactoryConfig | None = None
    pi_catalog: dict[int, PiMaterial] = field(default_factory=dict[int, PiMaterial])


class Unavailable(ValueError):
    """Known missing or unsupported route; keep an explicitly incomplete row."""


def known_sum(values: Iterable[Decimal | None]) -> Decimal | None:
    """Sum monetary components only when every required value is known."""
    result = D(0)
    for value in values:
        if value is None:
            return None
        result += value
    return result


def rounded_attempts(probability: Decimal | Fraction) -> int:
    """Budget ceil(1/p) per successful BPC, without a confidence guarantee."""
    if isinstance(probability, Decimal) and not probability.is_finite():
        raise ValueError("Invention probability must be finite and in (0, 1].")
    if not 0 < probability <= 1:
        raise ValueError("Invention probability must be finite and in (0, 1].")
    return (Fraction(1) / Fraction(probability)).__ceil__()


def split_runs(*, runs: int, limit: int) -> tuple[int, ...]:
    """Split licensed runs into positive whole jobs, leaving no phantom runs."""
    if runs < 1 or limit < 1:
        raise ValueError("Runs and BPC limits must be positive.")
    full, remainder = divmod(runs, limit)
    return (limit,) * full + ((remainder,) if remainder else ())


class Planner:
    """Compose the production DAG without fetching, writing, or changing sources."""

    def __init__(
        self,
        data: Inputs,
        *,
        pi_config: FactoryConfig | None = None,
        build_cutoff: Decimal = DEFAULT_BUILD_CUTOFF,
        transportation_factor: Decimal = DEFAULT_TRANSPORTATION_FACTOR,
    ) -> None:
        """Index all routes and select actual original instances."""
        self.data = data
        self.pi = (
            None
            if pi_config is None
            else PiPlanner(
                config=pi_config,
                prices=data.input_prices,
                cutoff=build_cutoff,
                transportation=transportation_factor,
            )
        )
        self.routes: dict[int, list[Blueprint]] = defaultdict(list)
        for bp in data.blueprints.values():
            if bp.output < 1 or bp.max_runs < 1:
                raise ValueError(
                    f"Invalid recipe output/copy limit: {self.identity(bp.blueprint_id)}"
                )
            self.routes[bp.product_id].append(bp)
        self.inventions_by_target: dict[int, list[Invention]] = defaultdict(list)
        for invention in data.inventions:
            self.inventions_by_target[invention.target_blueprint_id].append(invention)
        self.originals: dict[int, Original] = {}
        for original in sorted(
            data.originals, key=lambda o: (-o.me, -o.te, -o.quantity, o.item_id or 0)
        ):
            self.originals.setdefault(original.blueprint_id, original)

    def identity(self, type_id: int) -> str:
        """Label diagnostic identities with both name and ID, even if unknown."""
        item = self.data.items.get(type_id)
        return f"{item.name if item is not None else 'UNKNOWN'} ({type_id})"

    def route(self, type_id: int) -> Blueprint:
        """Require one supported manufacturing route instead of guessing."""
        item = self.data.items.get(type_id)
        if item is None:
            raise Unavailable(f"Missing static type {self.identity(type_id)}.")
        if item.family == "unsupported" or type_id in self.data.reaction_products:
            raise Unavailable(
                f"Unsupported manufacturing family for {self.identity(type_id)}."
            )
        candidates = self.routes.get(type_id, [])
        if len(candidates) != 1:
            raise Unavailable(
                f"Missing or ambiguous manufacturing route for {self.identity(type_id)}."
            )
        return candidates[0]

    def blueprint_access(
        self, bp: Blueprint
    ) -> tuple[Original, Invention | None, int, int]:
        """Resolve BPO copying or a unique owned-BPO invention route."""
        item = self.data.items[bp.product_id]
        if item.family.startswith("t2"):
            routes = [
                route
                for route in self.inventions_by_target.get(bp.blueprint_id, ())
                if route.source_blueprint_id in self.originals
            ]
            if len(routes) != 1:
                raise Unavailable(
                    f"Missing BPO or ambiguous invention route for {self.identity(bp.product_id)}."
                )
            route = routes[0]
            if route.licensed_runs < 1:
                raise Unavailable(
                    f"Invalid invented BPC runs for {self.identity(bp.product_id)}: "
                    f"{route.licensed_runs}; invention product quantity must be positive."
                )
            return self.originals[route.source_blueprint_id], route, 2, 4
        original = self.originals.get(bp.blueprint_id)
        if original is None:
            raise Unavailable(f"Missing owned BPO for {self.identity(bp.product_id)}.")
        return original, None, original.me, original.te

    def charges(
        self, bp: Blueprint, *, activity: str, runs: int, plan: Plan
    ) -> Charges:
        """Use Decimal for EIV/PTV/fees; no binary-float currency conversion."""
        components: list[Decimal] = []
        for material in bp.materials:
            adjusted = self.data.adjusted_prices.get(material.type_id)
            if adjusted is None:
                plan.warnings.append(
                    f"Missing adjusted price for {self.identity(material.type_id)} "
                    f"(EIV {self.identity(bp.blueprint_id)})."
                )
            else:
                components.append(adjusted * material.quantity)
        eiv = sum(components, D(0)) if len(components) == len(bp.materials) else None
        index = self.data.indices.get(activity)
        if index is None:
            plan.warnings.append(
                f"Missing {self.data.system_name} ({self.data.system_id}) {activity} cost index."
            )
        multiplier = D(1) if activity == "manufacturing" else D("0.02")
        ptv = None if eiv is None else eiv * runs * multiplier
        return Charges(
            eiv=eiv,
            ptv=ptv,
            index=None if ptv is None or index is None else ptv * index,
            facility=None if ptv is None else ptv * D("0.0025"),
            scc=None if ptv is None else ptv * D("0.04"),
        )

    def copy_jobs(
        self,
        bp: Blueprint,
        *,
        original: Original,
        runs: int,
        prefix: str,
        plan: Plan,
    ) -> list[Job]:
        """Size copies and consume copying materials per licensed BPC run."""
        if bp.copying_seconds is None:
            raise Unavailable(
                f"No copying activity for BPO {self.identity(bp.blueprint_id)}."
            )
        if bp.copying_seconds <= 0:
            raise Unavailable(
                f"Invalid copying duration for {self.identity(bp.blueprint_id)}: "
                f"{bp.copying_seconds}; base seconds must be positive."
            )
        jobs: list[Job] = []
        for i, count in enumerate(split_runs(runs=runs, limit=bp.max_runs), 1):
            job = Job(
                job_id=f"{prefix}-copy-{i}",
                activity="copying",
                blueprint_id=bp.blueprint_id,
                original_item_id=original.item_id,
                runs=count,
                licensed_runs=count,
                inputs=tuple(
                    Material(type_id=m.type_id, quantity=m.quantity * count)
                    for m in bp.copying_materials
                    if m.quantity
                ),
                me=original.me,
                te=original.te,
                charges=self.charges(bp, activity="copying", runs=count, plan=plan),
                duration=D(
                    str(
                        formulas.copying_duration_seconds(
                            base_seconds=bp.copying_seconds,
                            runs_per_copy=count,
                            copies=1,
                            time_factors=(
                                formulas.science_copy_time_factor(level=5),
                                formulas.advanced_industry_time_factor(level=5),
                            ),
                        )
                    )
                ),
            )
            jobs.append(job)
        return jobs

    def node(
        self, *, type_id: int, required: int, plan: Plan
    ) -> tuple[Node, list[Job], dict[int, int]]:
        """Size one aggregated product demand and all BPC preparation."""
        bp = self.route(type_id)
        if bp.manufacturing_seconds <= 0:
            raise Unavailable(
                f"Invalid manufacturing duration for {self.identity(bp.blueprint_id)}: "
                f"{bp.manufacturing_seconds}; base seconds must be positive."
            )
        original, invention, me, te = self.blueprint_access(bp)
        runs = (required + bp.output - 1) // bp.output
        limit = min(bp.max_runs, invention.licensed_runs) if invention else bp.max_runs
        batches = split_runs(runs=runs, limit=limit)
        jobs: list[Job] = []
        extras: dict[int, int] = defaultdict(int)
        probability: Decimal | None = None
        attempts_per_bpc = 0
        if invention:
            if invention.seconds <= 0:
                raise Unavailable(
                    f"Invalid invention duration for "
                    f"{self.identity(invention.source_blueprint_id)}: "
                    f"{invention.seconds}; base seconds must be positive."
                )
            if not invention.base_probability.is_finite() or not (
                0 < invention.base_probability <= 1
            ):
                raise Unavailable(
                    f"Unavailable invention probability for {self.identity(type_id)}."
                )
            # Exact rational skill multiplier avoids ceil errors near integer ratios.
            chance = min(
                Fraction(1), Fraction(invention.base_probability) * Fraction(35, 24)
            )
            probability = D(chance.numerator) / D(chance.denominator)
            attempts_per_bpc = rounded_attempts(chance)
            attempts = len(batches) * attempts_per_bpc
            source = self.data.blueprints.get(invention.source_blueprint_id)
            if source is None:
                raise Unavailable(
                    f"No source manufacturing recipe for {self.identity(type_id)}."
                )
            copies = self.copy_jobs(
                source,
                original=original,
                runs=attempts,
                prefix=f"bpc-{type_id}",
                plan=plan,
            )
            jobs.extend(copies)
            for i, copy in enumerate(copies, 1):
                consumed = tuple(
                    Material(type_id=m.type_id, quantity=m.quantity * copy.runs)
                    for m in invention.materials
                )
                jobs.append(
                    Job(
                        job_id=f"invent-{type_id}-{i}",
                        activity="invention",
                        blueprint_id=source.blueprint_id,
                        runs=copy.runs,
                        me=2,
                        te=4,
                        licensed_runs=invention.licensed_runs,
                        dependencies=(copy.job_id,),
                        inputs=consumed,
                        charges=self.charges(
                            bp, activity="invention", runs=copy.runs, plan=plan
                        ),
                        duration=D(
                            str(
                                formulas.invention_duration_seconds(
                                    base_seconds=invention.seconds,
                                    attempts=copy.runs,
                                    time_factors=(
                                        formulas.advanced_industry_time_factor(level=5),
                                    ),
                                )
                            )
                        ),
                    )
                )
            bpc_dependencies = tuple(
                job.job_id for job in jobs if job.activity == "invention"
            )
        else:
            jobs.extend(
                self.copy_jobs(
                    bp, original=original, runs=runs, prefix=f"bpc-{type_id}", plan=plan
                )
            )
            bpc_dependencies = ()
        prep_ids = {job.job_id for job in jobs}
        for job in jobs:
            for material in job.inputs:
                extras[material.type_id] += material.quantity
        materials: dict[int, int] = defaultdict(int)
        manufacturing_ids: list[str] = []
        for i, count in enumerate(batches, 1):
            consumed = tuple(
                Material(
                    type_id=m.type_id,
                    quantity=formulas.manufacturing_material_quantity(
                        base_quantity=m.quantity,
                        runs=count,
                        material_efficiency=me,
                    ),
                )
                for m in bp.materials
                if m.quantity
            )
            for material in consumed:
                materials[material.type_id] += material.quantity
            job_id = f"make-{type_id}-{i}"
            manufacturing_ids.append(job_id)
            jobs.append(
                Job(
                    job_id=job_id,
                    activity="manufacturing",
                    blueprint_id=bp.blueprint_id,
                    runs=count,
                    licensed_runs=invention.licensed_runs if invention else count,
                    remaining_runs=(invention.licensed_runs - count)
                    if invention
                    else 0,
                    me=me,
                    te=te,
                    inputs=consumed,
                    dependencies=bpc_dependencies
                    if invention
                    else (f"bpc-{type_id}-copy-{i}",),
                    charges=self.charges(
                        bp, activity="manufacturing", runs=count, plan=plan
                    ),
                    duration=D(
                        str(
                            formulas.manufacturing_duration_seconds(
                                base_seconds=bp.manufacturing_seconds,
                                runs=count,
                                time_efficiency=te,
                                time_factors=(
                                    formulas.industry_time_factor(level=5),
                                    formulas.advanced_industry_time_factor(level=5),
                                    *(
                                        formulas.science_skill_manufacturing_time_factor(
                                            level=5
                                        )
                                        for _ in range(bp.science_skills)
                                    ),
                                ),
                            )
                        )
                    ),
                )
            )
        preparation_cost = known_sum(
            [job.total_fee for job in jobs if job.job_id in prep_ids]
            + [
                self.purchase(t, q, reason="blueprint preparation").cost
                for t, q in extras.items()
            ]
        )
        node = Node(
            type_id=type_id,
            blueprint_id=bp.blueprint_id,
            required=required,
            produced=runs * bp.output,
            me=me,
            te=te,
            probability=probability,
            attempts_per_bpc=attempts_per_bpc,
            bpcs=len(batches),
            materials=tuple(
                Material(type_id=t, quantity=q) for t, q in sorted(materials.items())
            ),
            job_ids=tuple(manufacturing_ids),
            preparation_cost=preparation_cost,
        )
        return node, jobs, extras

    def purchase(self, type_id: int, quantity: int, *, reason: str) -> Purchase:
        """Never substitute another market when the Jita sell side is missing."""
        return Purchase(
            type_id=type_id,
            quantity=quantity,
            unit_price=self.data.input_prices.get(type_id),
            reason=reason,
        )

    def is_subassembly(self, material: Material) -> bool:
        """Identify expandable manufacturing inputs independently of BPO access."""
        item = self.data.items.get(material.type_id)
        return (
            material.quantity > 0
            and material.type_id in self.routes
            and material.type_id not in self.data.reaction_products
            and (item is None or item.family != "unsupported")
        )

    def has_subassemblies(self, type_id: int) -> bool:
        """Suppress alternative strategies when a recipe has no expandable inputs."""
        routes = self.routes.get(type_id, [])
        if len(routes) != 1:
            return True
        return any(
            self.is_subassembly(material)
            or (self.pi is not None and self.pi.can_build(material.type_id))
            for material in routes[0].materials
        )

    def graph(
        self,
        root: int,
        strategy: Strategy,
        *,
        build_types: frozenset[int] = frozenset(),
    ) -> list[int]:
        """Return parent-before-child topological order, combining shared nodes."""
        visited: set[int] = set()
        active: set[int] = set()
        ordered: list[int] = []

        def visit(type_id: int) -> None:
            if type_id in active:
                raise Unavailable(
                    f"Production dependency cycle at type {self.identity(type_id)}."
                )
            if type_id in visited:
                return
            active.add(type_id)
            bp = self.route(type_id)
            self.blueprint_access(bp)
            if strategy in ("make-all-inputs", "buy-build-inputs"):
                for material in bp.materials:
                    if self.is_subassembly(material) and (
                        strategy == "make-all-inputs" or material.type_id in build_types
                    ):
                        visit(material.type_id)
            active.remove(type_id)
            visited.add(type_id)
            ordered.append(type_id)

        visit(root)
        return list(reversed(ordered))

    def plan(
        self,
        type_id: int,
        *,
        strategy: Strategy,
        build_types: frozenset[int] = frozenset(),
    ) -> Plan:
        """Plan a reference batch; preserve known-data failures as incomplete."""
        item = self.data.items[type_id]
        plan = Plan(type_id=type_id, strategy=strategy, reference_runs=10)
        try:
            if item.family == "t2-ship-rig":
                _, invention, _, _ = self.blueprint_access(self.route(type_id))
                if invention is None:
                    raise Unavailable(
                        f"Missing invention route for {self.identity(type_id)}."
                    )
                plan.reference_runs = invention.licensed_runs
            order = self.graph(type_id, strategy, build_types=build_types)
            required: dict[int, int] = defaultdict(int)
            required[type_id] = plan.reference_runs * self.route(type_id).output
            purchases: dict[tuple[int, str], int] = defaultdict(int)
            node_jobs: dict[int, list[Job]] = {}
            for product in order:
                node, jobs, extras = self.node(
                    type_id=product, required=required[product], plan=plan
                )
                plan.nodes.append(node)
                node_jobs[product] = jobs
                for t, q in extras.items():
                    purchases[t, "blueprint preparation consumable"] += q
                for material in node.materials:
                    if material.type_id in order:
                        required[material.type_id] += material.quantity
                    else:
                        reason = (
                            "reaction unavailable at NPC station"
                            if material.type_id in self.data.reaction_products
                            else "external recipe input"
                        )
                        purchases[material.type_id, reason] += material.quantity
            nodes = {node.type_id: node for node in plan.nodes}
            pi_sources: dict[int, PiSupply] = {}
            if self.pi is not None and strategy != "buy-all-inputs":
                quantities: dict[int, int] = defaultdict(int)
                for (t, _), quantity in purchases.items():
                    if self.pi.can_build(t):
                        quantities[t] += quantity
                for t, quantity in sorted(quantities.items()):
                    source = self.pi.supply(
                        t, mode="make" if strategy == "make-all-inputs" else "mixed"
                    )
                    pi_sources[t] = source
                    allocation = PiAllocation(source=source, quantity=quantity)
                    plan.pi_decisions.append(allocation)
                    if source.built:
                        plan.pi_inputs.append(allocation)
                    plan.warnings.extend(source.warnings)

            def external_cost(
                t: int, quantity: int
            ) -> tuple[Decimal | None, Decimal | None]:
                """Separate consumed input cost from its transportable Jita value."""
                source = pi_sources.get(t)
                if source is not None and source.built:
                    allocation = PiAllocation(source=source, quantity=quantity)
                    return allocation.cost, allocation.external_value
                value = self.purchase(t, quantity, reason="input").cost
                return value, value

            for node in reversed(plan.nodes):
                for job in node_jobs[node.type_id]:
                    dependencies = list(job.dependencies)
                    for material in job.inputs:
                        if (
                            job.activity == "manufacturing"
                            and material.type_id in nodes
                        ):
                            dependencies.extend(nodes[material.type_id].job_ids)
                    plan.jobs.append(
                        replace(job, dependencies=tuple(dict.fromkeys(dependencies)))
                    )
                components: list[Decimal | None] = [
                    job.total_fee for job in node_jobs[node.type_id]
                ]
                external_values: list[Decimal | None] = []
                for material in node.materials:
                    child = nodes.get(material.type_id)
                    if child is None:
                        value, external_value = external_cost(
                            material.type_id, material.quantity
                        )
                        components.append(value)
                        external_values.append(external_value)
                    else:
                        components.append(
                            None
                            if child.cost is None
                            else child.cost * material.quantity / child.required
                        )
                        external_values.append(
                            None
                            if child.external_input_value is None
                            else child.external_input_value
                            * material.quantity
                            / child.required
                        )
                for job in node_jobs[node.type_id]:
                    if job.activity in ("copying", "invention"):
                        for material in job.inputs:
                            value, external_value = external_cost(
                                material.type_id, material.quantity
                            )
                            components.append(value)
                            external_values.append(external_value)
                node.cost = known_sum(components)
                node.external_input_value = known_sum(external_values)
            plan.shopping = [
                self.purchase(t, q, reason=reason)
                for (t, reason), q in sorted(purchases.items())
                if t not in pi_sources or not pi_sources[t].built
            ]
            for line in plan.shopping:
                if line.type_id not in self.data.items:
                    plan.warnings.append(
                        f"Missing static identity for input {self.identity(line.type_id)}; retained by ID."
                    )
                if line.unit_price is None:
                    plan.warnings.append(
                        f"Missing Jita sell 5% price: {self.identity(line.type_id)}."
                    )
            plan.produced = plan.nodes[0].produced
            plan.total = known_sum(
                [line.cost for line in plan.shopping]
                + [job.total_fee for job in plan.jobs]
                + [allocation.cost for allocation in plan.pi_inputs]
            )
            plan.unit_cost = None if plan.total is None else plan.total / plan.produced
        except Unavailable as error:
            plan.warnings.append(str(error))
        plan.warnings = list(dict.fromkeys(plan.warnings))
        return plan

    def build_groups(
        self, root: int
    ) -> tuple[tuple[frozenset[int], ...], dict[int, str]]:
        """Separate independent branches, keeping shared manufacturable types together."""
        edges: dict[int, set[int]] = {}
        unavailable: dict[int, str] = {}
        pending = [
            m.type_id
            for m in self.route(root).materials
            if self.is_subassembly(m) and m.type_id != root
        ]
        inspected: set[int] = set()
        while pending:
            type_id = pending.pop()
            if type_id in inspected:
                continue
            inspected.add(type_id)
            edges.setdefault(type_id, set())
            probe = Plan(type_id=type_id, strategy="buy-build-inputs", reference_runs=1)
            try:
                self.node(type_id=type_id, required=1, plan=probe)
                blueprint = self.route(type_id)
            except Unavailable as error:
                unavailable[type_id] = str(error)
                continue
            for material in blueprint.materials:
                child = material.type_id
                if child == root or not self.is_subassembly(material):
                    continue
                edges[type_id].add(child)
                edges.setdefault(child, set()).add(type_id)
                pending.append(child)
        groups: list[frozenset[int]] = []
        remaining = set(edges)
        while remaining:
            group: set[int] = set()
            pending = [min(remaining)]
            while pending:
                type_id = pending.pop()
                if type_id in group:
                    continue
                group.add(type_id)
                pending.extend(edges[type_id] - group)
            remaining.difference_update(group)
            groups.append(frozenset(group))
        return tuple(groups), unavailable

    def group_score(
        self, plan: Plan, *, group: frozenset[int], factor: Decimal
    ) -> tuple[int, Decimal]:
        """Rank complete costs first; never expose an incomplete subtotal as a quote."""
        nodes = {node.type_id: node for node in plan.nodes}
        values: list[Decimal | None] = []
        for material in plan.nodes[0].materials:
            if material.type_id not in group:
                continue
            child = nodes.get(material.type_id)
            if child is None:
                price = self.purchase(
                    material.type_id, material.quantity, reason="input comparison"
                ).cost
                values.append(None if price is None else price * (1 + factor))
            else:
                cost = child.cost_with_inbound_transport(factor=factor)
                values.append(
                    None if cost is None else cost * material.quantity / child.required
                )
        return (
            sum(value is None for value in values),
            sum((value for value in values if value is not None), ZERO),
        )

    def builds_meet_cutoff(
        self, plan: Plan, *, group: frozenset[int], cutoff: Decimal, factor: Decimal
    ) -> bool:
        """Check each built input against buying its full aggregated required quantity."""
        for node in plan.nodes:
            if node.type_id not in group:
                continue
            cost = node.cost_with_inbound_transport(factor=factor)
            buy = self.purchase(
                node.type_id, node.required, reason="input comparison"
            ).cost
            if cost is None:
                return False
            if buy is not None and cost > buy * (1 + factor) * (1 - cutoff):
                return False
        return True

    def buy_build_plan(
        self, type_id: int, *, build_cutoff: Decimal, transportation_factor: Decimal
    ) -> Plan:
        """Select the cheapest cutoff-qualified nested combination per independent group."""
        selected: frozenset[int] = frozenset((type_id,))
        baseline = self.plan(type_id, strategy="buy-build-inputs", build_types=selected)
        if not baseline.produced:
            return baseline
        groups, unavailable = self.build_groups(type_id)
        known_builds: set[int] = set()
        for group in groups:
            best_types: frozenset[int] = frozenset()
            best_score = self.group_score(
                baseline, group=group, factor=transportation_factor
            )
            seen = {frozenset(node.type_id for node in baseline.nodes)}
            for size in range(1, len(group) + 1):
                for subset in combinations(sorted(group), size):
                    build_types = selected | frozenset(subset)
                    try:
                        reachable = frozenset(
                            self.graph(
                                type_id, "buy-build-inputs", build_types=build_types
                            )
                        )
                    except Unavailable as error:
                        if len(subset) == 1:
                            unavailable[subset[0]] = str(error)
                        continue
                    if reachable in seen:
                        continue
                    seen.add(reachable)
                    candidate = self.plan(
                        type_id, strategy="buy-build-inputs", build_types=build_types
                    )
                    if not candidate.produced:
                        continue
                    known_builds.update(
                        node.type_id
                        for node in candidate.nodes
                        if node.type_id in group
                        and node.cost_with_inbound_transport(
                            factor=transportation_factor
                        )
                        is not None
                    )
                    if not self.builds_meet_cutoff(
                        candidate,
                        group=group,
                        cutoff=build_cutoff,
                        factor=transportation_factor,
                    ):
                        continue
                    score = self.group_score(
                        candidate, group=group, factor=transportation_factor
                    )
                    if score < best_score:
                        best_score = score
                        best_types = reachable.intersection(group)
            selected = selected | best_types
            baseline = self.plan(
                type_id, strategy="buy-build-inputs", build_types=selected
            )
        requirements: dict[int, int] = defaultdict(int)
        nodes = {node.type_id: node for node in baseline.nodes}
        for node in baseline.nodes:
            for material in node.materials:
                if self.is_subassembly(material):
                    requirements[material.type_id] += material.quantity
        for material_id, quantity in sorted(requirements.items()):
            purchase = self.purchase(
                material_id, quantity, reason="input comparison"
            ).cost
            buy = None if purchase is None else purchase * (1 + transportation_factor)
            node = nodes.get(material_id)
            chosen = (
                buy
                if node is None
                else node.cost_with_inbound_transport(factor=transportation_factor)
            )
            savings = (
                None
                if chosen is None or buy is None or buy == 0
                else 100 * (buy - chosen) / buy
            )
            reason = "Lowest-cost combination meeting the build cutoff."
            if buy is None:
                reason = (
                    "Build selected: Jita purchase reference unavailable."
                    if node is not None
                    else "No complete buy/build alternative available."
                )
                baseline.warnings.append(f"{self.identity(material_id)}: {reason}")
            elif node is None and material_id not in known_builds:
                reason = "Buy selected: " + unavailable.get(
                    material_id, "no complete build estimate available."
                )
                baseline.warnings.append(f"{self.identity(material_id)}: {reason}")
            baseline.input_decisions.append(
                InputDecision(
                    type_id=material_id,
                    quantity=quantity,
                    choice="buy" if node is None else "build",
                    buy_cost=buy,
                    chosen_cost=chosen,
                    savings_pct=savings,
                    reason=reason,
                )
            )
        baseline.warnings = list(dict.fromkeys(baseline.warnings))
        return baseline


def add_transportation_costs(plan: Plan, *, data: Inputs, factor: Decimal) -> None:
    """Value external inputs at sell 5% and produced output at Jita history."""
    if factor == 0:
        plan.input_transport_cost = plan.output_transport_cost = ZERO
        return
    if not plan.produced:
        return
    external = known_sum(
        (
            *(purchase.cost for purchase in plan.shopping),
            plan.pi_external_value,
        )
    )
    plan.input_transport_cost = None if external is None else external * factor
    jita = next(hub for hub in MARKET_HUBS if hub.system_name == "Jita")
    market = data.markets.get((jita.station_id, plan.type_id))
    price = None if market is None else market.history_price
    if price is None:
        plan.warnings.append(
            "Missing Jita historical average for outbound transportation: "
            f"{data.items[plan.type_id].name} ({plan.type_id}). "
            "Transport-inclusive profit is unavailable."
        )
        return
    if not price.is_finite() or price < 0:
        raise ValueError("Jita historical average must be finite and nonnegative.")
    plan.output_transport_cost = price * plan.produced * factor


def build_report(
    data: Inputs,
    *,
    product_ids: tuple[int, ...],
    sales_tax_rate: Decimal = DEFAULT_SALES_TAX_RATE,
    broker_fee_rate: Decimal = DEFAULT_BROKER_FEE_RATE,
    transportation_factor: Decimal = DEFAULT_TRANSPORTATION_FACTOR,
    build_cutoff: Decimal = DEFAULT_BUILD_CUTOFF,
    build_pi: bool = False,
    pi_p1_p2_tax: Decimal = DEFAULT_FACTORY_TAX,
    pi_p2_p4_tax: Decimal = DEFAULT_FACTORY_TAX,
    generated_at: datetime | None = None,
) -> Report:
    """Collect fixed and mixed-input strategies with all hub sale outcomes."""
    for rate in (sales_tax_rate, broker_fee_rate):
        if not rate.is_finite() or not 0 <= rate <= 1:
            raise ValueError("Sale fee fractions must be finite and in [0, 1].")
    if not transportation_factor.is_finite() or transportation_factor < 0:
        raise ValueError("Transportation factor must be finite and nonnegative.")
    if not build_cutoff.is_finite() or not 0 <= build_cutoff <= 1:
        raise ValueError("Build cutoff must be finite and in [0, 1].")
    if not product_ids or any(t not in data.items for t in product_ids):
        raise ValueError("Select known product type IDs.")
    for value in (
        *data.input_prices.values(),
        *data.adjusted_prices.values(),
        *data.indices.values(),
    ):
        if not value.is_finite() or value < 0:
            raise ValueError("Prices and indices must be finite and nonnegative.")
    config = FactoryConfig(p1_p2_tax=pi_p1_p2_tax, p2_p4_tax=pi_p2_p4_tax)
    planner = Planner(
        data,
        pi_config=config if build_pi else None,
        build_cutoff=build_cutoff,
        transportation_factor=transportation_factor,
    )
    plans: list[Plan] = []
    for type_id in sorted(set(product_ids)):
        for strategy in ("buy-all-inputs", "make-all-inputs", "buy-build-inputs"):
            if strategy != "buy-all-inputs" and not planner.has_subassemblies(type_id):
                continue
            plan = (
                planner.buy_build_plan(
                    type_id,
                    build_cutoff=build_cutoff,
                    transportation_factor=transportation_factor,
                )
                if strategy == "buy-build-inputs"
                else planner.plan(type_id, strategy=strategy)
            )
            if plan.pi_inputs and planner.pi is not None:
                plan.pi_procurement = planner.pi.procure(tuple(plan.pi_inputs))
            add_transportation_costs(plan, data=data, factor=transportation_factor)
            unit_cost = plan.unit_cost_with_transport
            total_cost = plan.total_with_transport
            for hub in MARKET_HUBS:
                market = data.markets.get((hub.station_id, type_id))
                for basis in ("buy_5pct", "sell_5pct", "history_average"):
                    price = None
                    depth = None
                    if market is not None:
                        match basis:
                            case "buy_5pct":
                                price, depth = market.buy, market.buy_depth
                            case "sell_5pct":
                                price, depth = market.sell, market.sell_depth
                            case _:
                                price = market.history_price
                    fee_rate = sales_tax_rate + (
                        broker_fee_rate if basis != "buy_5pct" else D(0)
                    )
                    net = None if price is None else price * (1 - fee_rate)
                    profit = (
                        None if net is None or unit_cost is None else net - unit_cost
                    )
                    total_profit = None if profit is None else profit * plan.produced
                    status = "available"
                    if price is None:
                        status = "missing price"
                    elif plan.total is None:
                        status = "incomplete production cost"
                    elif total_cost is None:
                        status = "missing transportation estimate"
                    elif depth is not None and depth < plan.produced:
                        status = "indicative; insufficient 5% depth"
                    elif basis == "history_average":
                        status = "regional proxy; no fill guarantee"
                    plan.outcomes.append(
                        Outcome(
                            station_id=hub.station_id,
                            basis=basis,
                            price=price,
                            depth=depth,
                            gross=None if price is None else price * plan.produced,
                            fees=None
                            if price is None
                            else price * plan.produced * fee_rate,
                            sales_tax=None
                            if price is None
                            else price * plan.produced * sales_tax_rate,
                            broker_fee=None
                            if price is None
                            else price
                            * plan.produced
                            * (broker_fee_rate if basis != "buy_5pct" else ZERO),
                            net_per_unit=net,
                            profit_per_unit=profit,
                            total_profit=total_profit,
                            return_pct=None
                            if total_profit is None or not total_cost
                            else 100 * total_profit / total_cost,
                            status=status,
                        )
                    )
            plans.append(plan)
    return Report(
        data=data,
        plans=tuple(plans),
        generated_at=generated_at if generated_at is not None else datetime.now(UTC),
        sales_tax_rate=sales_tax_rate,
        broker_fee_rate=broker_fee_rate,
        transportation_factor=transportation_factor,
        build_cutoff=build_cutoff,
        pi_config=config if build_pi else None,
        pi_catalog={} if planner.pi is None else planner.pi.catalog,
    )
