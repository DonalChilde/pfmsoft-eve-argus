"""Render the canonical industry result to comparison CSV and detailed companions."""

import csv
import io
import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Literal

from jinja2 import Environment, PackageLoader, StrictUndefined

from pfmsoft.eve_argus.helpers.markdown import format_markdown, markdown_cell
from pfmsoft.eve_argus.helpers.timing import log_timing_block
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.pi.industry import PiSupply
from pfmsoft.eve_argus.reports.industry import Outcome, Plan, Report, known_sum

logger = logging.getLogger(__name__)


def number(value: object) -> str:
    """Display unknowns explicitly; retain full precision in the CSV instead."""
    if value is None:
        return "Unavailable"
    if isinstance(value, Decimal):
        return f"{value:,.2f}"
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}"
    return str(value)


def item_name(report: Report, type_id: int) -> str:
    """Resolve static identity, explicitly identifying missing names."""
    item = report.data.items.get(type_id) or report.pi_catalog.get(type_id)
    return f"UNKNOWN {type_id}" if item is None else item.name


def product_sort_key(report: Report, *, type_id: int) -> tuple[str, int]:
    """Sort products alphabetically without case bias, using IDs to break ties."""
    return item_name(report, type_id).casefold(), type_id


def render_csv(report: Report) -> str:
    """Export one row per product/strategy with fixed major-hub column groups."""
    rows: list[dict[str, object]] = []
    for plan in report.plans:
        item = report.data.items[plan.type_id]
        bp = report.data.blueprints[plan.nodes[0].blueprint_id] if plan.nodes else None
        row: dict[str, object] = {
            "static_release_id": report.data.static_release_id,
            "type_id": plan.type_id,
            "name": item.name,
            "production_strategy": plan.strategy,
            "profile_id": f"{report.data.system_id}-npc-omega-skills5",
            "system_id": report.data.system_id,
            "system_name": report.data.system_name,
            "portion_size": item.portion_size,
            "output_units_per_run": None if bp is None else bp.output,
            "reference_manufacturing_runs": plan.reference_runs,
            "requested_units": None if bp is None else bp.output * plan.reference_runs,
            "produced_units": plan.produced or None,
            "surplus_units": None
            if bp is None or not plan.produced
            else plan.produced - bp.output * plan.reference_runs,
            "allocated_cost": plan.total,
            "unit_cost": plan.unit_cost,
            "status": plan.status,
            "detail_anchor": plan.anchor,
            "sales_tax_rate": report.sales_tax_rate,
            "broker_fee_rate": report.broker_fee_rate,
            "transportation_factor": report.transportation_factor,
            "build_cutoff_pct": report.build_cutoff * 100,
            "input_transport_cost": plan.input_transport_cost,
            "output_transport_cost": plan.output_transport_cost,
            "transportation_cost": plan.transportation_cost,
            "allocated_cost_with_transport": plan.total_with_transport,
            "unit_cost_with_transport": plan.unit_cost_with_transport,
            "invention_cost_basis": "ceil(1/p) attempts per required BPC",
        }
        if report.pi_config is not None:
            row.update(
                {
                    "build_pi": True,
                    "pi_p1_p2_tax_rate": report.pi_config.p1_p2_tax,
                    "pi_p2_p4_tax_rate": report.pi_config.p2_p4_tax,
                    "allocated_pi_cost": plan.pi_cost,
                    "allocated_pi_customs": plan.pi_customs_cost,
                    "allocated_pi_external_input_value": plan.pi_external_value,
                }
            )
        for hub in MARKET_HUBS:
            prefix = hub.system_name.casefold()
            market = report.data.markets.get((hub.station_id, plan.type_id))
            row.update(
                {
                    f"{prefix}_region_id": hub.region_id,
                    f"{prefix}_station_id": hub.station_id,
                    f"{prefix}_avg_daily_sales": None
                    if market is None
                    else market.daily_sales,
                    f"{prefix}_history_start": None
                    if market is None
                    else market.history_start,
                    f"{prefix}_history_end": None
                    if market is None
                    else market.history_end,
                    f"{prefix}_history_days_present": None
                    if market is None
                    else market.days_present,
                    f"{prefix}_history_days_requested": 10,
                }
            )
            for outcome in plan.outcomes:
                if outcome.station_id != hub.station_id:
                    continue
                p = f"{prefix}_{outcome.basis}"
                row.update(
                    {
                        f"{p}_sale_price": outcome.price,
                        f"{p}_net_proceeds_per_unit": outcome.net_per_unit,
                        f"{p}_profit_per_unit": outcome.profit_per_unit,
                        f"{p}_total_profit": outcome.total_profit,
                        f"{p}_return_pct": outcome.return_pct,
                        f"{p}_status": outcome.status,
                        f"{p}_five_percent_depth": outcome.depth,
                    }
                )
        rows.append(row)
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def render_pi_procurement_csv(report: Report) -> str:
    """Export whole-cycle purchases/stock separately from steady profitability."""
    fields: tuple[str, ...] = (
        "static_release_id",
        "product_type_id",
        "product_name",
        "production_strategy",
        "detail_anchor",
        "pi_p1_p2_tax_rate",
        "pi_p2_p4_tax_rate",
        "row_kind",
        "pi_type_id",
        "pi_name",
        "factory_profile",
        "purchase_units",
        "unit_price",
        "value",
        "volume_m3",
        "required_units",
        "cycles",
        "produced_units",
        "leftover_units",
        "leftover_location",
        "exported_units",
        "import_tax",
        "export_tax",
        "allocated_pi_cost",
        "procurement_cost",
        "procurement_inbound_transport",
        "procurement_total_with_transport",
    )
    stream = io.StringIO(newline="")
    writer: csv.DictWriter[str] = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for plan in report.plans:
        procurement = plan.pi_procurement
        if procurement is None:
            continue
        config = report.pi_config
        if config is None:
            raise ValueError("PI procurement requires factory configuration.")
        base: dict[str, object] = {
            "static_release_id": report.data.static_release_id,
            "product_type_id": plan.type_id,
            "product_name": item_name(report, plan.type_id),
            "production_strategy": plan.strategy,
            "detail_anchor": f"{plan.anchor}-pi-shopping",
            "pi_p1_p2_tax_rate": config.p1_p2_tax,
            "pi_p2_p4_tax_rate": config.p2_p4_tax,
        }
        for purchase in procurement.shopping:
            writer.writerow(
                {
                    **base,
                    "row_kind": "purchase",
                    "pi_type_id": purchase.type_id,
                    "pi_name": item_name(report, purchase.type_id),
                    "purchase_units": purchase.quantity,
                    "unit_price": purchase.unit_price,
                    "value": purchase.cost,
                    "volume_m3": report.pi_catalog[purchase.type_id].volume
                    * purchase.quantity,
                }
            )
        for step in procurement.steps:
            writer.writerow(
                {
                    **base,
                    "row_kind": "production",
                    "pi_type_id": step.type_id,
                    "pi_name": item_name(report, step.type_id),
                    "factory_profile": step.profile,
                    "required_units": step.required,
                    "cycles": step.cycles,
                    "produced_units": step.produced,
                    "leftover_units": step.leftover,
                    "leftover_location": step.leftover_location.value,
                    "exported_units": step.exported,
                    "import_tax": step.import_tax,
                    "export_tax": step.export_tax,
                }
            )
        writer.writerow(
            {
                **base,
                "row_kind": "summary",
                "allocated_pi_cost": plan.pi_cost,
                "procurement_cost": procurement.total,
                "procurement_inbound_transport": procurement.input_transport_cost,
                "procurement_total_with_transport": procurement.total_with_transport,
            }
        )
    return stream.getvalue()


@dataclass(slots=True, kw_only=True, frozen=True)
class SortKey:
    """Unformatted cell value and its comparison category for HTML sorting."""

    kind: Literal["number", "text", "missing"]
    value: str


def sort_key(value: object) -> SortKey:
    """Preserve numeric precision and distinguish missing cells from text."""
    if value is None or (isinstance(value, str) and not value):
        return SortKey(kind="missing", value="")
    if isinstance(value, (Decimal, int)) and not isinstance(value, bool):
        return SortKey(
            kind="number",
            value=format(value, "f") if isinstance(value, Decimal) else str(value),
        )
    return SortKey(kind="text", value=str(value))


@dataclass(slots=True, kw_only=True, frozen=True)
class Table:
    """A presentation table shared by Markdown and autoescaped HTML."""

    headings: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    sort_keys: tuple[tuple[SortKey, ...], ...]
    caption: str = ""
    anchor: str = ""
    cell_links: dict[tuple[int, int], str] = field(
        default_factory=dict[tuple[int, int], str]
    )
    cell_anchors: dict[tuple[int, int], str] = field(
        default_factory=dict[tuple[int, int], str]
    )

    @property
    def numeric_columns(self) -> frozenset[int]:
        """Identify numeric columns while ignoring missing cells, not mixed text."""
        return frozenset(
            col
            for col in range(len(self.headings))
            if any(row[col].kind == "number" for row in self.sort_keys)
            and all(row[col].kind != "text" for row in self.sort_keys)
        )


@dataclass(slots=True, kw_only=True, frozen=True)
class Section:
    """Precomputed presentation content; templates contain no economic logic."""

    title: str
    anchor: str
    title_link: str = ""
    level: int = 2
    paragraphs: tuple[str, ...] = ()
    tables: tuple[Table, ...] = ()
    tree: str = ""
    raw_text: str = ""
    index_anchor: str = ""
    summary_anchor: str = ""
    category_id: int | None = None
    category_name: str = "Unknown category"


def table(
    headings: tuple[str, ...],
    rows: Iterable[Iterable[object]],
    *,
    caption: str = "",
    anchor: str = "",
    cell_links: dict[tuple[int, int], str] | None = None,
    cell_anchors: dict[tuple[int, int], str] | None = None,
) -> Table:
    """Normalize cells once without applying format-specific escaping."""
    raw_rows = tuple(tuple(row) for row in rows)
    return Table(
        headings=headings,
        rows=tuple(tuple(number(cell) for cell in row) for row in raw_rows),
        sort_keys=tuple(tuple(sort_key(cell) for cell in row) for row in raw_rows),
        caption=caption,
        anchor=anchor,
        cell_links=cell_links or {},
        cell_anchors=cell_anchors or {},
    )


def dependency_tree(report: Report, plan: Plan) -> str:
    """Show shared manufacturing nodes as references, not duplicate jobs."""
    nodes = {node.type_id: node for node in plan.nodes}
    pi_sources = {
        allocation.source.type_id: allocation.source for allocation in plan.pi_inputs
    }
    shown: set[int] = set()
    lines: list[str] = []
    shown_pi: set[tuple[int, str, str]] = set()

    def walk_pi(source: PiSupply, indent: str) -> None:
        name = item_name(report, source.type_id).replace("\n", " ").replace("\r", " ")
        key = (source.type_id, source.profile, source.boundary.value)
        if key in shown_pi:
            lines.append(
                f"{indent}PI REFERENCE {name} [{source.type_id}] ({source.profile})"
            )
            return
        shown_pi.add(key)
        lines.append(
            f"{indent}PI {'MAKE' if source.built else 'BUY'} {name} [{source.type_id}]: "
            f"{source.profile}, {source.boundary.value}; steady unit cost {number(source.unit_cost)}"
        )
        for ingredient in source.inputs:
            lines.append(
                f"{indent}  Recipe input: {ingredient.quantity} units per cycle"
            )
            walk_pi(ingredient.source, indent + "    ")

    def walk(type_id: int, indent: str) -> None:
        name = item_name(report, type_id)
        name = name.replace("\n", " ").replace("\r", " ").replace("`", "'")
        if type_id not in nodes:
            if type_id in pi_sources:
                walk_pi(pi_sources[type_id], indent)
                return
            reason = (
                " (reaction; buy only)"
                if type_id in report.data.reaction_products
                else ""
            )
            lines.append(f"{indent}BUY {name} [{type_id}]{reason}")
            return
        node = nodes[type_id]
        if type_id in shown:
            lines.append(f"{indent}REFERENCE {name} -> {', '.join(node.job_ids)}")
            return
        shown.add(type_id)
        lines.append(
            f"{indent}MAKE {name} [{type_id}]: need {node.required}, "
            f"produce {node.produced}; jobs {', '.join(node.job_ids)}"
        )
        lines.append(
            f"{indent}  BPC {item_name(report, node.blueprint_id)}: "
            f"{node.bpcs} copies, ME{node.me}/TE{node.te}; "
            + (
                "source BPO copying + invention"
                if node.probability
                else "source BPO copying"
            )
        )
        for material in node.materials:
            lines.append(f"{indent}  Required: {material.quantity} units")
            walk(material.type_id, indent + "    ")

    if plan.nodes:
        walk(plan.type_id, "")
    return "\n".join(lines)


SALES_HEADINGS = (
    "Hub",
    "Sale basis",
    "Price/unit",
    "Sales tax/batch",
    "Broker fee/batch",
    "Inbound transport/batch",
    "Outbound transport/batch",
    "Total transport/batch",
    "Net/unit",
    "Profit/unit",
    "Profit/batch",
    "Return %",
    "5% depth",
    "Status",
)


def sales_row(outcome: Outcome, *, plan: Plan) -> tuple[object, ...]:
    """Share sale fees and batch transport costs across all sales tables."""
    hub = next(h for h in MARKET_HUBS if h.station_id == outcome.station_id)
    return (
        hub.system_name,
        outcome.basis,
        outcome.price,
        outcome.sales_tax,
        outcome.broker_fee,
        plan.input_transport_cost,
        plan.output_transport_cost,
        plan.transportation_cost,
        outcome.net_per_unit,
        outcome.profit_per_unit,
        outcome.total_profit,
        outcome.return_pct,
        outcome.depth,
        outcome.status,
    )


def group_sales_summary(report: Report, *, plans: Iterable[Plan]) -> Table:
    """Compare alphabetically ordered group plans using Jita sell-order outcomes."""
    jita = next(hub for hub in MARKET_HUBS if hub.system_name == "Jita")
    candidates = [
        (plan, outcome)
        for plan in plans
        for outcome in plan.outcomes
        if outcome.station_id == jita.station_id and outcome.basis == "sell_5pct"
    ]
    return table(
        ("Product", "Strategy", *SALES_HEADINGS[:-1], "Avg traded units/day", "Status"),
        (
            (
                item_name(report, plan.type_id),
                plan.strategy,
                *sales_row(outcome, plan=plan)[:-1],
                None if market is None else market.daily_sales,
                outcome.status,
            )
            for plan, outcome in candidates
            for market in (report.data.markets.get((jita.station_id, plan.type_id)),)
        ),
        caption="Sales Data Summary — Jita sell_5pct",
        cell_links={
            (row, column): f"item-{plan.type_id}" if column == 0 else plan.anchor
            for row, (plan, _) in enumerate(candidates)
            for column in (0, 1)
        },
    )


def profit_opportunities(report: Report) -> Section:
    """List sell 5% returns >=20% with daily traded volume above the produced batch."""
    candidates = [
        (outcome.return_pct, plan, outcome)
        for plan in report.plans
        for outcome in plan.outcomes
        for market in (report.data.markets.get((outcome.station_id, plan.type_id)),)
        if outcome.basis == "sell_5pct"
        and outcome.return_pct is not None
        and outcome.return_pct >= Decimal(20)
        and market is not None
        and market.daily_sales is not None
        and market.daily_sales > plan.produced
    ]
    candidates.sort(
        key=lambda row: (
            -row[0],
            report.data.items[row[1].type_id].name,
            row[1].type_id,
            row[1].strategy,
            row[2].station_id,
            row[2].basis,
        )
    )
    profit_start = SALES_HEADINGS.index("Profit/unit")
    return_column = SALES_HEADINGS.index("Return %")
    rows: list[tuple[object, ...]] = []
    row_groups: dict[bool, list[int]] = {False: [], True: []}
    for row, (_, plan, outcome) in enumerate(candidates):
        needs_invention = any(
            node.type_id == plan.type_id and node.probability is not None
            for node in plan.nodes
        )
        row_groups[needs_invention].append(row)
        market = report.data.markets.get((outcome.station_id, plan.type_id))
        sale = sales_row(outcome, plan=plan)
        daily_market_profit = (
            None
            if market is None
            or market.daily_sales is None
            or outcome.profit_per_unit is None
            else outcome.profit_per_unit * market.daily_sales
        )
        status = ""
        if (
            market is not None
            and market.history_price is not None
            and outcome.price is not None
        ):
            if outcome.price > market.history_price * Decimal("1.2"):
                status = "Sell 5% price more than 20% above history average"
            elif outcome.price < market.history_price:
                status = "Sell 5% price below history average"
        rows.append(
            (
                item_name(report, plan.type_id),
                report.data.items[plan.type_id].group_name,
                plan.strategy,
                sale[0],
                None if market is None else market.daily_sales,
                *sale[profit_start:return_column],
                daily_market_profit,
                *sale[return_column:-2],
                plan.unit_cost_with_transport,
                None if market is None else market.history_price,
                None if market is None else market.sell,
                None if market is None else market.sell_depth,
                *sale[3:profit_start],
                status,
            )
        )
    return Section(
        title="Profit Opportunities",
        anchor="profit-opportunities",
        paragraphs=(
            "Scenarios with at least 20% return against sell_5pct prices "
            "after sale fees and both transport legs, highest return first. "
            "Average traded units/day must strictly exceed the batch quantity "
            "produced; missing sales volume does not qualify. "
            "Tables separate final products requiring invention from those that "
            "do not; invention for intermediate inputs does not change the grouping. "
            "Average traded units/day is regional, not hub-local. "
            "Profit in market/day ISK is unrounded profit/unit times average "
            "traded units/day, assuming the entire day's demand is supplied "
            "without production-capacity or price-impact constraints. "
            "Sell 5% price and depth describe current stored sell orders; profit "
            "and return use sell_5pct, including sale fees based on that price. "
            "Outbound transportation remains valued at Jita history_average. "
            "Status warns when sell 5% is below history average or strictly more "
            "than 20% above it, using unrounded prices. Stored prices and regional "
            "demand remain indicative, not guaranteed fills.",
            *(
                ("No scenarios meet the return and sales-volume requirements.",)
                if not rows
                else ()
            ),
        ),
        tables=tuple(
            table(
                (
                    "Product",
                    "Product group",
                    "Strategy",
                    "Hub",
                    "Avg traded Units/day",
                    *SALES_HEADINGS[profit_start:return_column],
                    "Profit in market/day ISK",
                    *SALES_HEADINGS[return_column:-2],
                    "Unit cost incl. transport ISK",
                    "History avg Price/unit",
                    "Sell 5% Price/unit",
                    "5% depth",
                    *SALES_HEADINGS[3:profit_start],
                    "Status",
                ),
                (rows[row] for row in indexes),
                caption="Invention required"
                if needs_invention
                else "No invention required",
                anchor="opportunities-invention"
                if needs_invention
                else "opportunities-no-invention",
                cell_links={
                    (new, column): f"item-{candidates[old][1].type_id}"
                    if column == 0
                    else candidates[old][1].anchor
                    for new, old in enumerate(indexes)
                    for column in (0, 2)
                },
            )
            for needs_invention, indexes in row_groups.items()
        ),
    )


def sections(report: Report) -> list[Section]:
    """Build decision-first detail sections and audit tables from the same model."""
    data = report.data
    result = [
        Section(
            title="Assumptions and limitations",
            anchor="assumptions",
            paragraphs=(
                f"Scope: {data.scope}. Generated: {report.generated_at.isoformat()}.",
                f"Production system: {data.system_name} ({data.system_id}); assumed NPC station, "
                "Omega, relevant skills 5; no implants, structure bonuses, rigs, or decryptors. "
                "The user must verify station service availability. BPO ownership does not imply free BPCs.",
                "All purchased inputs use Jita primary-station sell 5% (outlier filter factor 100). "
                "Reaction outputs are purchased: this facility cannot make reactions.",
                f"Sales tax: {number(report.sales_tax_rate * 100)}%; broker fee: "
                f"{number(report.broker_fee_rate * 100)}%. "
                "NPC job tax 0.25%, SCC 4%, Alpha surcharge 0%; selected-system activity-specific indices.",
                "Sales tax applies to all sale bases. Broker fees apply to sell_5pct "
                "and history_average, but not sales to buy orders (buy_5pct).",
                f"Transportation factor per leg: {report.transportation_factor} "
                f"({number(report.transportation_factor * 100)}%). Inbound uses "
                "external purchased inputs at Jita sell 5%, including copying/invention "
                "consumables; internal transfers and installation fees are not transported. "
                "Outbound uses the full produced output at Jita regional historical "
                "average, never a spot price or another hub's history. Both legs apply "
                "to every sale scenario. Zero disables transportation. Missing Jita "
                "history leaves production cost available but transport-inclusive "
                "cost, profit and return unavailable.",
                f"Buy/build strategy: minimum build saving {number(report.build_cutoff * 100)}% "
                "against Jita sell 5% for each input's aggregated required quantity. "
                "Compare whole-batch costs including BPC preparation, installation fees, "
                "and inbound transport on external inputs; no component outbound transport. "
                "Evaluate nested combinations, keeping shared manufacturing inputs together. "
                "Every built input must meet the cutoff; lowest combined cost wins. "
                "Equal-cost combinations prefer fewer builds. Use a known alternative "
                "when the other is unavailable; unknowns never become free inputs.",
                *(
                    (
                        f"PI factory supply enabled: P1-to-P2 customs "
                        f"{number(report.pi_config.p1_p2_tax * 100)}%; upper-tier customs "
                        f"{number(report.pi_config.p2_p4_tax * 100)}%. Rates are effective "
                        "user assumptions, including applicable owner/NPC and skill effects. "
                        "Import uses fixed taxable base × rate / 2; export uses base × rate. "
                        "Buy P1; produce/export P2 on the producing profile. Upper-tier "
                        "factories import P2 and direct P1, retain P3 locally for P4, and "
                        "export supplied P3/P4. No extraction, blueprint charges, capacity, "
                        "factory setup, or scheduling is priced. Profit uses steady unit "
                        "supply; the separate whole-cycle PI shopping/stock illustration "
                        "is not added to profit. Internal hauling is excluded. PI recipes, "
                        "volumes and customs bases use the packaged reviewed transcription "
                        "pi/markdown_docs/pi-stats.md, not live SDE schematics.",
                    )
                    if report.pi_config is not None
                    else ()
                ),
                "Rounded-up expected-attempt costing: ceil(1/p) per required successful BPC. "
                "All budgeted attempts consume inputs and incur fees/time. Success is not guaranteed.",
                "Invented BPC licensed runs come from the static invention product quantity. "
                "Ten-run reference batches, except T2 ships/rigs use those licensed runs. Combine component "
                "demand per product/strategy; charge whole batches without surplus credit.",
                "Ignore existing BPCs/inventory. Exclude historical BPO purchase/research, "
                "relisting and scheduling. Job-hours are not elapsed completion time.",
                "History: ten calendar days ending at each region/type's latest available completed "
                "day. Missing days stay visible; observed volume is divided by ten. "
                "Zero-volume history has no usable sale price.",
                "Prices are indicative, not execution quotes. Regional history is not hub-local. "
                "Return is profit / total cost including transportation; "
                "assume the entire reference output sells.",
                "Monetary calculations use unrounded Decimal amounts. Display uses two decimals; "
                "CSV retains calculation precision. Client whole-ISK rounding can differ. "
                "Durations use reference float formulas converted via str, never float currency.",
                *data.warnings,
            ),
            tables=(
                table(
                    ("Activity", "System cost index %", "NPC facility", "SCC"),
                    (
                        (
                            a,
                            None
                            if data.indices.get(a) is None
                            else data.indices[a] * 100,
                            "0.25%",
                            "4%",
                        )
                        for a in ("copying", "invention", "manufacturing")
                    ),
                ),
            ),
        )
    ]
    result.append(profit_opportunities(report))
    index_plans = sorted(
        report.plans,
        key=lambda plan: product_sort_key(report, type_id=plan.type_id),
    )
    plans_by_product: dict[int, list[Plan]] = defaultdict(list)
    for plan in index_plans:
        plans_by_product[plan.type_id].append(plan)
    index_links: dict[tuple[int, int], str] = {}
    index_anchors: dict[tuple[int, int], str] = {}
    indexed_products: set[int] = set()
    for row, plan in enumerate(index_plans):
        index_links[row, 0] = f"item-{plan.type_id}"
        if plan.type_id not in indexed_products:
            index_anchors[row, 0] = f"index-item-{plan.type_id}"
            indexed_products.add(plan.type_id)
    result.append(
        Section(
            title="Item index",
            anchor="item-index",
            tables=(
                table(
                    (
                        "Product",
                        "Strategy",
                        "Units",
                        "m3",
                        "Batch cost ISK",
                        "Unit cost ISK",
                        "Transport ISK",
                        "Total cost incl. transport ISK",
                        "Unit cost incl. transport ISK",
                        "Job-hours",
                        "Status",
                    ),
                    (
                        (
                            data.items[p.type_id].name,
                            p.strategy,
                            p.produced or None,
                            None
                            if (volume := data.items[p.type_id].volume) is None
                            or not p.produced
                            else volume * p.produced,
                            p.total,
                            p.unit_cost,
                            p.transportation_cost,
                            p.total_with_transport,
                            p.unit_cost_with_transport,
                            sum((j.duration for j in p.jobs), Decimal(0)) / 3600,
                            p.status,
                        )
                        for p in index_plans
                    ),
                    cell_links=index_links,
                    cell_anchors=index_anchors,
                ),
            ),
        )
    )
    for type_id, plans in plans_by_product.items():
        item = data.items[type_id]
        result.append(
            Section(
                title=item.name,
                anchor=f"item-{type_id}",
                index_anchor=f"index-item-{type_id}",
                tables=(
                    table(
                        (
                            "Strategy",
                            "Reference runs",
                            "Portion Size",
                            "Units",
                            "m3",
                            "Batch cost ISK",
                            "Unit cost ISK",
                            "Transport ISK",
                            "Total cost incl. transport ISK",
                            "Unit cost incl. transport ISK",
                            "Job-hours",
                            "Status",
                        ),
                        (
                            (
                                p.strategy,
                                p.reference_runs,
                                item.portion_size,
                                p.produced or None,
                                None
                                if item.volume is None or not p.produced
                                else item.volume * p.produced,
                                p.total,
                                p.unit_cost,
                                p.transportation_cost,
                                p.total_with_transport,
                                p.unit_cost_with_transport,
                                sum((j.duration for j in p.jobs), Decimal(0)) / 3600,
                                p.status,
                            )
                            for p in plans
                        ),
                        caption="Strategy Summaries",
                        cell_links={(row, 0): p.anchor for row, p in enumerate(plans)},
                        cell_anchors={
                            (row, 0): f"summary-{p.anchor}"
                            for row, p in enumerate(plans)
                        },
                    ),
                ),
            )
        )
        result.append(
            Section(
                title="Regional demand and history coverage",
                anchor=f"history-{type_id}",
                level=3,
                tables=(
                    table(
                        (
                            "Hub",
                            "Regional proxy",
                            "Oldest day",
                            "Newest day",
                            "Days present / 10",
                            "Avg traded units/day",
                            "Status",
                        ),
                        (
                            (
                                h.system_name,
                                h.region_name,
                                None if m is None else m.history_start,
                                None if m is None else m.history_end,
                                0 if m is None else m.days_present,
                                None if m is None else m.daily_sales,
                                "missing"
                                if m is None or m.daily_sales is None
                                else "complete"
                                if m.days_present == 10
                                else "incomplete coverage",
                            )
                            for h in MARKET_HUBS
                            for m in (data.markets.get((h.station_id, type_id)),)
                        ),
                    ),
                ),
            )
        )
        for plan in plans:
            result.extend(plan_sections(report, plan))
    result.append(
        Section(
            title="Source provenance and freshness",
            anchor="sources",
            paragraphs=(
                "Sources are selected independently. Stale data warns and renders; "
                "no fetching or refresh occurs. History provenance lists each receipt "
                "used in its window; the history table does not retain response IDs.",
            ),
            tables=(
                table(
                    (
                        "Source",
                        "Reference",
                        "Received / version",
                        "Source expiry",
                        "Argus expiry",
                        "Freshness",
                    ),
                    (
                        (
                            s.label,
                            s.reference,
                            s.received_at,
                            s.expires_at,
                            s.argus_expires_at,
                            s.freshness(now=report.generated_at),
                        )
                        for s in data.sources
                    ),
                ),
            ),
        )
    )
    return result


def plan_sections(report: Report, plan: Plan) -> list[Section]:
    """Expose the full production story without charging internal transfers twice."""
    data = report.data
    by_job = {job.job_id: job for job in plan.jobs}
    nodes = {n.type_id: n for n in plan.nodes}
    pi_sources = {a.source.type_id: a.source for a in plan.pi_inputs}

    def input_unit_price(*, type_id: int, activity: str) -> Decimal | None:
        child = nodes.get(type_id) if activity == "manufacturing" else None
        if child is not None:
            return None if child.cost is None else child.cost / child.required
        if type_id in pi_sources:
            return pi_sources[type_id].unit_cost
        return data.input_prices.get(type_id)

    outcomes: dict[int, list[Outcome]] = {o.station_id: [] for o in plan.outcomes}
    for outcome in plan.outcomes:
        outcomes[outcome.station_id].append(outcome)
    result = [
        Section(
            title=plan.strategy,
            anchor=plan.anchor,
            summary_anchor=f"summary-{plan.anchor}",
            level=3,
            paragraphs=(
                f"Production estimate status: {plan.status}. "
                "Blueprints and manufactured inputs below are internal transfers, "
                "not extra shopping-list purchases.",
                *plan.warnings,
            ),
            tree=dependency_tree(report, plan),
            tables=(
                table(
                    (*SALES_HEADINGS[:-1], "Avg traded units/day", "Status"),
                    (
                        (
                            *sales_row(o, plan=plan)[:-1],
                            None if market is None else market.daily_sales,
                            o.status,
                        )
                        for h in MARKET_HUBS
                        for market in (data.markets.get((h.station_id, plan.type_id)),)
                        for o in outcomes[h.station_id]
                    ),
                    caption="Sales Data",
                ),
            ),
        )
    ]
    if plan.input_decisions:
        result.append(
            Section(
                title="Input sourcing decisions",
                anchor=f"{plan.anchor}-sourcing",
                level=4,
                paragraphs=(
                    "Costs cover the aggregated required input quantity and include inbound "
                    "transport. Build costs include whole batches without surplus credit. "
                    "Final-product outbound transport does not affect input selection.",
                ),
                tables=(
                    table(
                        (
                            "Input",
                            "Required units",
                            "Source",
                            "Buy reference incl. inbound ISK",
                            "Chosen cost incl. inbound ISK",
                            "Saving %",
                            "Reason",
                        ),
                        (
                            (
                                item_name(report, decision.type_id),
                                decision.quantity,
                                decision.choice,
                                decision.buy_cost,
                                decision.chosen_cost,
                                decision.savings_pct,
                                decision.reason,
                            )
                            for decision in sorted(
                                plan.input_decisions,
                                key=lambda decision: product_sort_key(
                                    report, type_id=decision.type_id
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    result.extend(pi_sections(report, plan))
    activity_groups = [
        (activity, [j for j in plan.jobs if j.activity == activity])
        for activity in ("copying", "invention", "manufacturing")
    ]
    activity_sections: dict[str, Section] = {}
    invention_results = {
        dependency: node
        for node in plan.nodes
        for job_id in node.job_ids
        for dependency in by_job[job_id].dependencies
        if by_job[dependency].activity == "invention"
    }
    for activity, jobs in activity_groups:
        headings = (
            "Job",
            "Blueprint",
            "Attempts" if activity == "invention" else "Runs/attempts",
            *(("Licensed runs/BPC",) if activity != "invention" else ()),
            *(("Remaining runs",) if activity == "manufacturing" else ()),
            *(("Success Probability", "Result") if activity == "invention" else ()),
            *(("Licensed runs/BPC",) if activity == "invention" else ()),
            "ME / TE",
            "Job-hours",
            f"{activity.capitalize()} Cost ISK",
            "Depends on",
        )
        job_rows: list[tuple[object, ...]] = []
        for job in jobs:
            invention_cells: tuple[object, ...] = ()
            if activity == "invention":
                node = invention_results[job.job_id]
                invention_cells = (
                    "Unavailable"
                    if node.probability is None
                    else f"{number(node.probability * 100)}%",
                    item_name(report, node.blueprint_id),
                )
            input_costs: list[Decimal | None] = [job.total_fee]
            for material in job.inputs:
                price = input_unit_price(type_id=material.type_id, activity=activity)
                input_costs.append(None if price is None else price * material.quantity)
            job_rows.append(
                (
                    job.job_id,
                    item_name(report, job.blueprint_id),
                    job.runs,
                    *((job.licensed_runs,) if activity != "invention" else ()),
                    *((job.remaining_runs,) if activity == "manufacturing" else ()),
                    *invention_cells,
                    *((job.licensed_runs,) if activity == "invention" else ()),
                    f"{job.me} / {job.te}",
                    job.duration / 3600,
                    known_sum(input_costs),
                    ", ".join(job.dependencies) or "—",
                )
            )
        activity_sections[activity] = Section(
            title=activity.capitalize(),
            anchor=f"{plan.anchor}-{activity}",
            level=4,
            paragraphs=() if jobs else ("No jobs required for this activity.",),
            tables=(
                table(
                    headings,
                    job_rows,
                    caption=f"{activity.capitalize()} jobs",
                ),
            ),
        )
    result.extend(activity_sections[activity] for activity, _ in activity_groups)
    result.append(
        Section(
            title="Installation Costs",
            anchor=f"{plan.anchor}-installation-costs",
            level=4,
            paragraphs=(
                "Costs below are installation charges only; material and BPC transfer "
                "values are not added here. Job-hours are summed work, not elapsed time.",
                *(
                    ("The plan is incomplete; only known jobs are listed.",)
                    if plan.status == "incomplete"
                    else ()
                ),
            ),
            tables=(
                table(
                    (
                        "Activity",
                        "Job",
                        "EIV ISK",
                        "PTV ISK",
                        "Index charge",
                        "Facility charge",
                        "SCC charge",
                        "Alpha charge",
                        "Total installation ISK",
                        "Job-hours",
                    ),
                    (
                        (
                            activity.capitalize(),
                            j.job_id,
                            j.charges.eiv,
                            j.charges.ptv,
                            j.charges.index,
                            j.charges.facility,
                            j.charges.scc,
                            0,
                            j.total_fee,
                            j.duration / 3600,
                        )
                        for activity, jobs in activity_groups
                        for j in jobs
                    ),
                    caption="Installation charge breakdown",
                ),
            ),
        )
    )
    input_rows: list[tuple[object, ...]] = []
    input_volumes: list[Decimal | None] = []
    input_values: list[Decimal | None] = []
    for job in plan.jobs:
        for m in job.inputs:
            child = nodes.get(m.type_id) if job.activity == "manufacturing" else None
            price = input_unit_price(type_id=m.type_id, activity=job.activity)
            item = data.items.get(m.type_id)
            volume = (
                None
                if item is None or item.volume is None
                else item.volume * m.quantity
            )
            value = None if price is None else price * m.quantity
            input_volumes.append(volume)
            input_values.append(value)
            input_rows.append(
                (
                    job.job_id,
                    item_name(report, m.type_id),
                    m.quantity,
                    volume,
                    "steady-state PI supply"
                    if m.type_id in pi_sources
                    else "internal production transfer"
                    if child
                    else "Jita sell 5%",
                    price,
                    value,
                )
            )
    result.append(
        Section(
            title="Per-job material inputs",
            anchor=f"{plan.anchor}-inputs",
            level=4,
            paragraphs=(
                f"Total m3: {number(known_sum(input_volumes))}. "
                f"Total Cost: {number(known_sum(input_values))} ISK.",
            ),
            tables=(
                table(
                    (
                        "Job",
                        "Material",
                        "Quantity",
                        "m3",
                        "Valuation",
                        "ISK/unit",
                        "Value ISK",
                    ),
                    [
                        *input_rows,
                        (
                            "Total",
                            "",
                            "",
                            known_sum(input_volumes),
                            "",
                            "",
                            known_sum(input_values),
                        ),
                    ],
                ),
            ),
        )
    )
    shopping_quantities: dict[int, int] = defaultdict(int)
    for purchase in plan.shopping:
        shopping_quantities[purchase.type_id] += purchase.quantity
    shopping_rows = [
        (
            " ".join(data.items[type_id].name.split())
            if type_id in data.items
            else f"UNKNOWN {type_id}",
            str(quantity),
        )
        for type_id, quantity in sorted(shopping_quantities.items())
    ]
    name_width = max(len(name) for name, _ in [("Name", "Quantity"), *shopping_rows])
    quantity_width = max(
        len(quantity) for _, quantity in [("Name", "Quantity"), *shopping_rows]
    )
    shopping_text = "\n".join(
        f"{name:<{name_width}}  {quantity:>{quantity_width}}"
        for name, quantity in [("Name", "Quantity"), *shopping_rows]
    )
    result.append(
        Section(
            title="External Shopping List",
            anchor=f"{plan.anchor}-shopping",
            level=4,
            raw_text=shopping_text,
        )
    )
    external = known_sum(p.cost for p in plan.shopping)
    job_fees = known_sum(j.total_fee for j in plan.jobs)
    result.append(
        Section(
            title="Cost reconciliation",
            anchor=f"{plan.anchor}-costs",
            level=4,
            paragraphs=(
                "No BPC/component transfer value is added again. Unknown required "
                "inputs invalidate the total rather than producing a partial quote.",
                (
                    "Inbound transportation = (ordinary external shopping-list value "
                    "+ allocated steady PI external Jita input value) × transportation "
                    "factor, not the rounded PI procurement bill. PI customs are "
                    "included in PI supply cost; internal PI hauling is excluded. "
                    if report.pi_config is not None
                    else "Inbound transportation = external shopping-list value at Jita "
                    "sell 5% × transportation factor. "
                )
                + "Outbound transportation = produced "
                "units × Jita regional historical average × transportation factor. "
                "Production cost excludes transportation; profit and return use "
                "the total cost including both legs.",
            ),
            tables=(
                table(
                    ("Category", "Value"),
                    (
                        (
                            "External materials and blueprint preparation consumables ISK",
                            external,
                        ),
                        ("Installation charges across all jobs ISK", job_fees),
                        *(
                            (
                                ("Steady-state PI allocated cost ISK", plan.pi_cost),
                                (
                                    "PI customs included in steady cost ISK",
                                    plan.pi_customs_cost,
                                ),
                                (
                                    "Attributed PI external Jita input value ISK",
                                    plan.pi_external_value,
                                ),
                            )
                            if report.pi_config is not None
                            else ()
                        ),
                        ("Allocated production cost ISK", plan.total),
                        ("Attributed produced units", plan.produced or None),
                        ("Unit cost ISK", plan.unit_cost),
                        ("Inbound transportation ISK", plan.input_transport_cost),
                        ("Outbound transportation ISK", plan.output_transport_cost),
                        ("Total transportation ISK", plan.transportation_cost),
                        (
                            "Total cost incl. transportation ISK",
                            plan.total_with_transport,
                        ),
                        (
                            "Unit cost incl. transportation ISK",
                            plan.unit_cost_with_transport,
                        ),
                    ),
                ),
            ),
        )
    )
    return result


def pi_sections(report: Report, plan: Plan) -> list[Section]:
    """Present attributed unit supply separately from illustrative purchases/stock."""
    result: list[Section] = []
    if plan.pi_decisions:
        result.append(
            Section(
                title="PI steady-state sourcing",
                anchor=f"{plan.anchor}-pi-sourcing",
                level=4,
                paragraphs=(
                    "Unit costs include upstream purchases and customs. External inbound "
                    "transport is allocated separately. Procurement rounding does not "
                    "change these costs or the buy/build decision.",
                ),
                tables=(
                    table(
                        (
                            "Material",
                            "Consumed units",
                            "Source",
                            "Steady unit cost ISK",
                            "Allocated production ISK",
                            "Reason",
                        ),
                        (
                            (
                                item_name(report, a.source.type_id),
                                a.quantity,
                                a.source.profile,
                                a.source.unit_cost,
                                a.cost,
                                a.source.reason,
                            )
                            for a in sorted(
                                plan.pi_decisions,
                                key=lambda a: product_sort_key(
                                    report, type_id=a.source.type_id
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    procurement = plan.pi_procurement
    if procurement is None:
        return result
    result.append(
        Section(
            title="PI External Shopping List",
            anchor=f"{plan.anchor}-pi-shopping",
            level=4,
            paragraphs=(
                "Illustrative whole-cycle procurement for this product/strategy only. "
                "Do not add this expenditure to steady-state profitability or sum "
                "alternative strategy lists. No inventory, capacity, scheduling, or "
                "internal transportation is assumed.",
                f"Procurement purchases plus customs: {number(procurement.total)} ISK. "
                f"External inbound transport: {number(procurement.input_transport_cost)} ISK. "
                f"Total illustrative outlay: {number(procurement.total_with_transport)} ISK.",
            ),
            tables=(
                table(
                    (
                        "Material",
                        "Whole units to buy",
                        "m3",
                        "Jita sell 5% / unit",
                        "Purchase ISK",
                    ),
                    (
                        (
                            item_name(report, p.type_id),
                            p.quantity,
                            report.pi_catalog[p.type_id].volume * p.quantity,
                            p.unit_price,
                            p.cost,
                        )
                        for p in sorted(
                            procurement.shopping,
                            key=lambda p: product_sort_key(report, type_id=p.type_id),
                        )
                    ),
                ),
            ),
            raw_text="\n".join(
                f"{item_name(report, p.type_id)}  {p.quantity}"
                for p in sorted(
                    procurement.shopping,
                    key=lambda p: product_sort_key(report, type_id=p.type_id),
                )
            ),
        )
    )
    result.append(
        Section(
            title="PI production and leftovers",
            anchor=f"{plan.anchor}-pi-stock",
            level=4,
            paragraphs=(
                "Required units are consumed by this illustration; excess output is "
                "stock for other operations, not waste or an immediate profit credit. "
                "Same-profile demands share whole cycles. Surplus stays on-planet when "
                "there is local demand; otherwise the produced stock is exported.",
            ),
            tables=(
                table(
                    (
                        "Material",
                        "Factory profile",
                        "Required / consumed",
                        "Whole cycles",
                        "Produced",
                        "Left over",
                        "Stock boundary",
                        "Exported",
                        "Import ISK",
                        "Export ISK",
                    ),
                    (
                        (
                            item_name(report, s.type_id),
                            s.profile,
                            s.required,
                            s.cycles,
                            s.produced,
                            s.leftover,
                            s.leftover_location.value,
                            s.exported,
                            s.import_tax,
                            s.export_tax,
                        )
                        for s in sorted(
                            procurement.steps,
                            key=lambda s: (
                                product_sort_key(report, type_id=s.type_id),
                                s.profile,
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    return result


def environment() -> Environment:
    """Load packaged templates with strict context and HTML autoescaping."""
    env = Environment(
        loader=PackageLoader("pfmsoft.eve_argus", "templates/industry"),
        undefined=StrictUndefined,
        autoescape=lambda name: bool(name and ".html." in name),
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["md"] = markdown_cell  # type: ignore[reportUnknownMemberType]
    env.filters["href"] = lambda anchor: f"#{anchor}"  # type: ignore[reportUnknownMemberType]
    return env


def render_markdown(report: Report) -> str:
    """Format generated Markdown through the shared project helper."""
    text = (
        environment().get_template("report.md.jinja2").render(sections=sections(report))
    )
    return format_markdown(text)


def render_html(report: Report) -> str:
    """Render a self-contained accessible HTML document from the same sections."""
    return (
        environment()
        .get_template("report.html.jinja2")
        .render(sections=sections(report))
    )


def report_pages(report: Report) -> dict[str, list[Section]]:
    """Partition presentation sections by static group, preserving each story."""
    plans_by_group: dict[int | None, list[Plan]] = defaultdict(list)
    for plan in sorted(
        report.plans,
        key=lambda plan: product_sort_key(report, type_id=plan.type_id),
    ):
        plans_by_group[report.data.items[plan.type_id].group_id].append(plan)
    pages: dict[str, list[Section]] = {
        "index": [],
        "profit-opportunities": [],
        "assumptions": [],
        "sources": [],
    }
    fixed = {
        "item-index": "index",
        "profit-opportunities": "profit-opportunities",
        "assumptions": "assumptions",
        "sources": "sources",
    }
    current = ""
    for section in sections(report):
        if section.anchor == "profit-opportunities":
            pages["profit-opportunities"].append(replace(section, tables=()))
            for hub in MARKET_HUBS:
                hub_tables: list[Table] = []
                for entry in section.tables:
                    hub_column = entry.headings.index("Hub")
                    columns = tuple(
                        col for col in range(len(entry.headings)) if col != hub_column
                    )
                    rows = [
                        row
                        for row, values in enumerate(entry.rows)
                        if values[hub_column] == hub.system_name
                    ]
                    hub_tables.append(
                        replace(
                            entry,
                            anchor=f"opportunities-hub-{hub.station_id}-"
                            f"{entry.anchor.removeprefix('opportunities-')}",
                            headings=tuple(entry.headings[col] for col in columns),
                            rows=tuple(
                                tuple(entry.rows[row][col] for col in columns)
                                for row in rows
                            ),
                            sort_keys=tuple(
                                tuple(entry.sort_keys[row][col] for col in columns)
                                for row in rows
                            ),
                            cell_links={
                                (new, col): entry.cell_links[old, original]
                                for new, old in enumerate(rows)
                                for col, original in enumerate(columns)
                                if (old, original) in entry.cell_links
                            },
                        )
                    )
                pages["profit-opportunities"].append(
                    Section(
                        title=hub.system_name,
                        anchor=f"opportunities-hub-{hub.station_id}",
                        level=3,
                        paragraphs=()
                        if any(entry.rows for entry in hub_tables)
                        else (
                            "No scenarios meet the return and sales-volume requirements "
                            "for this hub.",
                        ),
                        tables=tuple(hub_tables),
                    )
                )
            continue
        if section.anchor == "item-index":
            pages["index"].append(replace(section, tables=()))
            entry = section.tables[0]
            grouped_rows: dict[int | None, list[int]] = defaultdict(list)
            group_names: dict[int | None, str] = {}
            group_categories: dict[int | None, tuple[int | None, str]] = {}
            for row in range(len(entry.rows)):
                type_id = int(entry.cell_links[row, 0].removeprefix("item-"))
                item = report.data.items[type_id]
                grouped_rows[item.group_id].append(row)
                group_names[item.group_id] = item.group_name
                group_categories[item.group_id] = (item.category_id, item.category_name)
            for group_id, rows in sorted(
                grouped_rows.items(),
                key=lambda pair: (
                    pair[0] is None,
                    group_names[pair[0]].casefold(),
                    pair[0] or 0,
                ),
            ):
                pages["index"].append(
                    Section(
                        title=f"{group_names[group_id]} products",
                        anchor=f"index-group-{group_id if group_id is not None else 'unknown'}",
                        title_link=f"group-{group_id if group_id is not None else 'unknown'}",
                        level=3,
                        category_id=group_categories[group_id][0],
                        category_name=group_categories[group_id][1],
                        tables=(
                            replace(
                                entry,
                                rows=tuple(entry.rows[row] for row in rows),
                                sort_keys=tuple(entry.sort_keys[row] for row in rows),
                                cell_links={
                                    (new, col): entry.cell_links[old, col]
                                    for new, old in enumerate(rows)
                                    for col in range(len(entry.headings))
                                    if (old, col) in entry.cell_links
                                },
                                cell_anchors={
                                    (new, col): entry.cell_anchors[old, col]
                                    for new, old in enumerate(rows)
                                    for col in range(len(entry.headings))
                                    if (old, col) in entry.cell_anchors
                                },
                            ),
                        ),
                    )
                )
            continue
        if section.anchor in fixed:
            pages[fixed[section.anchor]].append(section)
            continue
        if section.index_anchor:
            type_id = int(section.anchor.removeprefix("item-"))
            item = report.data.items[type_id]
            current = (
                f"group-{item.group_id}"
                if item.group_id is not None
                else "group-unknown"
            )
            if current not in pages:
                pages[current] = [
                    Section(
                        title=f"{item.group_name} products",
                        anchor=current,
                        tables=(
                            group_sales_summary(
                                report, plans=plans_by_group[item.group_id]
                            ),
                        ),
                    )
                ]
        if not current:
            raise ValueError(f"Product section has no group: {section.anchor}")
        pages[current].append(section)
    return pages


def render_pages(pages: dict[str, list[Section]], *, extension: str) -> dict[str, str]:
    """Render linked documents with validated relative anchor destinations."""
    owners: dict[str, str] = {}
    for stem, content in pages.items():
        for section in content:
            anchors = [section.anchor]
            for entry in section.tables:
                if entry.anchor:
                    anchors.append(entry.anchor)
                anchors.extend(entry.cell_anchors.values())
            for anchor in anchors:
                if anchor in owners:
                    raise ValueError(f"Duplicate report anchor: {anchor}")
                owners[anchor] = stem
    navigation = tuple(
        (content[0].title, f"{stem}.{extension}") for stem, content in pages.items()
    )
    rendered: dict[str, str] = {}
    env = environment()
    template = env.get_template(f"report.{extension}.jinja2")
    for stem, content in pages.items():

        def href(anchor: str, *, current: str = stem) -> str:
            target = owners.get(anchor)
            if target is None:
                raise ValueError(f"Unknown report link: {anchor}")
            return (
                f"#{anchor}" if target == current else f"{target}.{extension}#{anchor}"
            )

        env.filters["href"] = href  # type: ignore[reportUnknownMemberType]
        grouped_navigation: dict[tuple[int | None, str], list[tuple[str, str]]] = (
            defaultdict(list)
        )
        for section in content:
            if section.anchor.startswith("index-group-"):
                grouped_navigation[section.category_id, section.category_name].append(
                    (section.title, f"#{section.anchor}")
                )
        text = template.render(
            sections=content,
            page_title=content[0].title,
            navigation=tuple(
                (title, link)
                for title, link in navigation
                if link != f"{stem}.{extension}"
                and (stem == "index" or not link.startswith("group-"))
            ),
            split_page=True,
            index_sidebar=stem == "index" and extension == "html",
            product_sidebar=stem.startswith("group-") and extension == "html",
            hub_sidebar=stem == "profit-opportunities" and extension == "html",
            hub_navigation=tuple(
                (
                    section.title,
                    section.anchor,
                    tuple(
                        (entry.caption, entry.anchor)
                        for entry in section.tables
                        if entry.anchor
                    ),
                )
                for section in content
                if section.anchor.startswith("opportunities-hub-")
            ),
            product_navigation=tuple(
                (section.title, f"#{section.anchor}")
                for section in content
                if section.index_anchor
            ),
            group_navigation=tuple(
                (category[1], links)
                for category, links in sorted(
                    grouped_navigation.items(),
                    key=lambda pair: (
                        pair[0][0] is None,
                        pair[0][1].casefold(),
                        pair[0][0] or 0,
                    ),
                )
            ),
        )
        rendered[f"{stem}.{extension}"] = (
            format_markdown(text) if extension == "md" else text
        )
    return rendered


def write_reports(
    report: Report,
    *,
    destination: Path,
    overwrite: bool = False,
    markdown: bool = False,
) -> tuple[Path, ...]:
    """Write CSV/HTML and optional Markdown after rendering/preflighting all files."""
    if destination.is_symlink() or destination.exists() and not destination.is_dir():
        raise ValueError(f"Destination is not a directory: {destination}")
    for parent in destination.parents:
        if parent.exists() and not parent.is_dir():
            raise ValueError(f"Destination parent is not a directory: {parent}")
    with log_timing_block(
        logger=logger, label="industry.presentation", level=logging.INFO
    ):
        pages = report_pages(report)
    formats = (
        (("markdown", "md"), ("html", "html")) if markdown else (("html", "html"),)
    )
    paths = (
        destination / "industry-report.csv",
        *(
            (destination / "pi-procurement.csv",)
            if report.pi_config is not None
            else ()
        ),
        *(
            destination / folder / f"{stem}.{extension}"
            for folder, extension in formats
            for stem in pages
        ),
    )
    for folder, _ in formats:
        directory = destination / folder
        if directory.is_symlink() or directory.exists() and not directory.is_dir():
            raise ValueError(f"Destination is not a directory: {directory}")
    for path in paths:
        if path.is_symlink() or path.exists() and (not overwrite or not path.is_file()):
            raise FileExistsError(f"Report exists: {path}; use --overwrite.")
    with log_timing_block(logger=logger, label="industry.csv", level=logging.INFO):
        rendered = {destination / "industry-report.csv": render_csv(report)}
        if report.pi_config is not None:
            rendered[destination / "pi-procurement.csv"] = render_pi_procurement_csv(
                report
            )
    for folder, extension in formats:
        with log_timing_block(
            logger=logger, label=f"industry.{folder}", level=logging.INFO
        ):
            rendered.update(
                (destination / folder / name, text)
                for name, text in render_pages(pages, extension=extension).items()
            )
    with log_timing_block(logger=logger, label="industry.write", level=logging.INFO):
        for path, text in rendered.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open(
                "w" if overwrite else "x", encoding="utf-8", newline=""
            ) as stream:
                stream.write(text)
    return paths
