"""Verify the industry report command's production integration."""

import csv
import io
import logging
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest
from markdown_it import MarkdownIt
from typer.testing import CliRunner

from pfmsoft.eve_argus.application import industry as industry_application
from pfmsoft.eve_argus.application._industry_inputs import select_bpo_products
from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.pi.catalog import load_catalog
from pfmsoft.eve_argus.pi.models import Tier
from pfmsoft.eve_argus.reports import industry_render
from pfmsoft.eve_argus.reports.industry import (
    Blueprint,
    Inputs,
    Invention,
    Item,
    Market,
    Material,
    Original,
    Planner,
    Unavailable,
    build_report,
    rounded_attempts,
)
from pfmsoft.eve_argus.reports.industry_render import (
    profit_opportunities,
    render_csv,
    render_html,
    render_markdown,
    write_reports,
)
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings


@pytest.mark.parametrize(
    "command",
    [
        "corporation-jobs",
        "corporation-blueprints",
        "industry",
        "scrapmetal",
        "station-trades",
        "hub-trades",
        "price-summaries",
        "planetary-operations",
        "history-summary",
    ],
)
def test_report_commands_do_not_advertise_static_selectors(command: str) -> None:
    """Report commands select native static data without source flags."""
    result = CliRunner().invoke(app, ["reports", command, "--help"])

    assert result.exit_code == 0, result.output
    assert "--legacy-static" not in result.output
    assert "--argus-static" not in result.output


@pytest.fixture
def inputs() -> Inputs:
    """Provide one fictional owned BPO and its purchased input."""
    return Inputs(
        items={
            1: Item(type_id=1, name="Input"),
            2: Item(type_id=2, name="Product", group_id=9, group_name="Group"),
            3: Item(type_id=3, name="Blueprint"),
        },
        blueprints={
            3: Blueprint(
                blueprint_id=3,
                product_id=2,
                output=1,
                max_runs=100,
                materials=(Material(type_id=1, quantity=2),),
                manufacturing_seconds=600,
                copying_seconds=60,
            )
        },
        inventions=(),
        originals=(Original(blueprint_id=3, item_id=42, me=10, te=20),),
        reaction_products=set(),
        adjusted_prices={1: Decimal("10")},
        input_prices={1: Decimal("20")},
        indices={"copying": Decimal("0.02"), "manufacturing": Decimal("0.04")},
        markets={},
        sources=[],
        scope="Synthetic",
        system_id=30000142,
        system_name="Jita",
    )


@pytest.fixture
def mixed_inputs(inputs: Inputs) -> Inputs:
    """Provide zero-fee recipes with an exact 8-percent buy/build boundary."""
    inputs.items[4] = Item(type_id=4, name="Component")
    inputs.items[5] = Item(type_id=5, name="Component blueprint")
    inputs.blueprints[3] = replace(
        inputs.blueprints[3], materials=(Material(type_id=4, quantity=1),)
    )
    inputs.blueprints[5] = replace(
        inputs.blueprints[3],
        blueprint_id=5,
        product_id=4,
        materials=(Material(type_id=1, quantity=1),),
    )
    inputs.originals = (
        Original(blueprint_id=3, item_id=3, me=0, te=0),
        Original(blueprint_id=5, item_id=5, me=0, te=0),
    )
    inputs.adjusted_prices = {1: Decimal(0), 4: Decimal(0)}
    inputs.input_prices = {1: Decimal("23"), 4: Decimal("25")}
    return inputs


@pytest.mark.parametrize(
    ("buy_price", "cutoff", "built"),
    [
        (Decimal("25"), Decimal("0.08"), True),
        (Decimal("24.999999"), Decimal("0.08"), False),
        (Decimal("24"), Decimal("0.04"), True),
        (Decimal("24"), Decimal("0.08"), False),
        (Decimal("23"), Decimal(0), False),
    ],
)
def test_mixed_cutoff_uses_exact_landed_batch_cost(
    mixed_inputs: Inputs, *, buy_price: Decimal, cutoff: Decimal, built: bool
) -> None:
    """Apply the inclusive cutoff and prefer buying equal-cost alternatives."""
    mixed_inputs.input_prices[4] = buy_price
    report = build_report(mixed_inputs, product_ids=(2,), build_cutoff=cutoff)
    assert [plan.strategy for plan in report.plans] == [
        "buy-all-inputs",
        "make-all-inputs",
        "buy-build-inputs",
    ]
    plan = report.plans[2]
    assert {node.type_id for node in plan.nodes} == ({2, 4} if built else {2})
    decision = plan.input_decisions[0]
    assert decision.choice == ("build" if built else "buy")
    assert decision.quantity == 10
    assert decision.buy_cost == buy_price * 10 * Decimal("1.033")
    assert decision.chosen_cost == (Decimal("237.59") if built else decision.buy_cost)
    if built:
        assert decision.savings_pct is not None
        assert decision.savings_pct >= cutoff * 100
    assert plan.nodes[0].cost == plan.total


def test_mixed_search_evaluates_nested_build_combinations(mixed_inputs: Inputs) -> None:
    """Build an input that is economical only when its own ingredient is built."""
    mixed_inputs.items[6] = Item(type_id=6, name="Nested component")
    mixed_inputs.items[7] = Item(type_id=7, name="Nested blueprint")
    mixed_inputs.blueprints[5] = replace(
        mixed_inputs.blueprints[5], materials=(Material(type_id=6, quantity=1),)
    )
    mixed_inputs.blueprints[7] = replace(
        mixed_inputs.blueprints[5],
        blueprint_id=7,
        product_id=6,
        materials=(Material(type_id=1, quantity=1),),
    )
    mixed_inputs.originals += (Original(blueprint_id=7, item_id=7, me=0, te=0),)
    mixed_inputs.adjusted_prices[6] = Decimal(0)
    mixed_inputs.input_prices.update(
        {1: Decimal("1"), 4: Decimal("100"), 6: Decimal("120")}
    )
    report = build_report(
        mixed_inputs, product_ids=(2,), transportation_factor=Decimal(0)
    )
    mixed = report.plans[2]
    assert mixed.total == Decimal("10")
    assert {node.type_id for node in mixed.nodes} == {2, 4, 6}
    assert {purchase.type_id for purchase in mixed.shopping} == {1}
    assert all(decision.choice == "build" for decision in mixed.input_decisions)
    for text in (render_html(report), render_markdown(report)):
        assert "Input sourcing decisions" in text
        assert "Nested component" in text
        assert "buy-build-inputs" in text
    rows = list(csv.DictReader(io.StringIO(render_csv(report))))
    assert rows[2]["production_strategy"] == "buy-build-inputs"
    assert rows[2]["build_cutoff_pct"] == "8.00"


def test_mixed_shared_demand_uses_whole_batches(mixed_inputs: Inputs) -> None:
    """Do not build a shared component whose combined batch cost fails the cutoff."""
    mixed_inputs.items.update(
        {
            6: Item(type_id=6, name="Second component"),
            7: Item(type_id=7, name="Second blueprint"),
            8: Item(type_id=8, name="Shared component"),
            9: Item(type_id=9, name="Shared blueprint"),
        }
    )
    mixed_inputs.blueprints[3] = replace(
        mixed_inputs.blueprints[3],
        materials=(Material(type_id=4, quantity=1), Material(type_id=6, quantity=1)),
    )
    mixed_inputs.blueprints[5] = replace(
        mixed_inputs.blueprints[5], materials=(Material(type_id=8, quantity=1),)
    )
    mixed_inputs.blueprints[7] = replace(
        mixed_inputs.blueprints[5], blueprint_id=7, product_id=6, output=10
    )
    mixed_inputs.blueprints[9] = replace(
        mixed_inputs.blueprints[5],
        blueprint_id=9,
        product_id=8,
        output=10,
        materials=(Material(type_id=1, quantity=1),),
    )
    mixed_inputs.originals += tuple(
        Original(blueprint_id=bp, item_id=bp, me=0, te=0) for bp in (7, 9)
    )
    mixed_inputs.adjusted_prices.update({6: Decimal(0), 8: Decimal(0)})
    mixed_inputs.input_prices = {
        1: Decimal("72"),
        4: Decimal("30"),
        6: Decimal("20"),
        8: Decimal("10"),
    }
    report = build_report(
        mixed_inputs, product_ids=(2,), transportation_factor=Decimal(0)
    )
    mixed = report.plans[2]
    assert {node.type_id for node in mixed.nodes} == {2, 4, 6}
    assert mixed.total == Decimal("110")
    assert [(p.type_id, p.quantity) for p in mixed.shopping] == [(8, 11)]
    assert all(
        decision.savings_pct is not None and decision.savings_pct >= 8
        for decision in mixed.input_decisions
        if decision.choice == "build"
    )


@pytest.mark.parametrize("missing", ["buy", "build", "both"])
def test_mixed_uses_available_alternatives_and_explains(
    mixed_inputs: Inputs, *, missing: str
) -> None:
    """Missing comparisons use a known alternative rather than inventing a price."""
    if missing in ("buy", "both"):
        del mixed_inputs.input_prices[4]
    if missing in ("build", "both"):
        mixed_inputs.originals = mixed_inputs.originals[:1]
    plan = build_report(mixed_inputs, product_ids=(2,)).plans[2]
    assert plan.input_decisions[0].choice == ("build" if missing == "buy" else "buy")
    assert (plan.total is None) == (missing == "both")
    assert plan.input_decisions[0].reason
    assert plan.warnings


def test_mixed_search_separates_independent_branches(
    mixed_inputs: Inputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Independent inputs must not trigger an exponential cross-product search."""
    materials: list[Material] = []
    for type_id in range(20, 35):
        bp_id = type_id + 100
        mixed_inputs.items[type_id] = Item(type_id=type_id, name=f"Input {type_id}")
        mixed_inputs.items[bp_id] = Item(type_id=bp_id, name=f"Blueprint {bp_id}")
        mixed_inputs.blueprints[bp_id] = replace(
            mixed_inputs.blueprints[5], blueprint_id=bp_id, product_id=type_id
        )
        mixed_inputs.originals += (
            Original(blueprint_id=bp_id, item_id=bp_id, me=0, te=0),
        )
        mixed_inputs.input_prices[type_id] = Decimal("25")
        mixed_inputs.adjusted_prices[type_id] = Decimal(0)
        materials.append(Material(type_id=type_id, quantity=1))
    mixed_inputs.blueprints[3] = replace(
        mixed_inputs.blueprints[3], materials=tuple(materials)
    )
    planner = Planner(mixed_inputs)
    quotes = Mock(wraps=planner.plan)
    monkeypatch.setattr(planner, "plan", quotes)
    plan = planner.buy_build_plan(
        2, build_cutoff=Decimal("0.08"), transportation_factor=Decimal("0.033")
    )
    assert len(plan.nodes) == 16
    assert quotes.call_count < 100


def test_mixed_transport_comparison_does_not_transport_job_fees(
    mixed_inputs: Inputs,
) -> None:
    """Including both inbound legs can qualify a build with fixed installation fees."""
    mixed_inputs.input_prices.update({1: Decimal("20"), 4: Decimal("26.2")})
    mixed_inputs.adjusted_prices[1] = Decimal("50")
    without = build_report(
        mixed_inputs, product_ids=(2,), transportation_factor=Decimal(0)
    ).plans[2]
    with_transport = build_report(mixed_inputs, product_ids=(2,)).plans[2]
    assert without.input_decisions[0].choice == "buy"
    decision = with_transport.input_decisions[0]
    assert decision.choice == "build"
    assert decision.chosen_cost == Decimal("248.475")
    assert decision.buy_cost == Decimal("270.646")
    assert with_transport.total == Decimal("241.875")
    assert with_transport.input_transport_cost == Decimal("6.6")


def test_mixed_build_includes_copy_consumables_and_fees(mixed_inputs: Inputs) -> None:
    """Copy inputs travel inbound along with manufacturing inputs."""
    mixed_inputs.input_prices[1] = Decimal("10")
    mixed_inputs.adjusted_prices[1] = Decimal("10")
    mixed_inputs.blueprints[5] = replace(
        mixed_inputs.blueprints[5],
        copying_materials=(Material(type_id=1, quantity=1),),
    )
    plan = build_report(mixed_inputs, product_ids=(2,)).plans[2]
    assert plan.input_decisions[0].choice == "build"
    assert plan.total == Decimal("208.375")
    assert plan.input_transport_cost == Decimal("6.6")
    assert plan.input_decisions[0].chosen_cost == Decimal("214.975")
    assert plan.nodes[0].external_input_value == Decimal("200")


def test_mixed_invention_consumables_can_disqualify_build(mixed_inputs: Inputs) -> None:
    """Expected invention attempts must not be omitted from the cutoff comparison."""
    mixed_inputs.items[4] = replace(mixed_inputs.items[4], family="t2-ship-rig")
    mixed_inputs.blueprints[5] = replace(
        mixed_inputs.blueprints[5], copying_seconds=None
    )
    mixed_inputs.inventions = (
        Invention(
            source_blueprint_id=3,
            target_blueprint_id=5,
            base_probability=Decimal("0.3"),
            licensed_runs=5,
            seconds=60,
            materials=(Material(type_id=1, quantity=1),),
        ),
    )
    mixed_inputs.indices["invention"] = Decimal(0)
    report = build_report(mixed_inputs, product_ids=(2,))
    assert report.plans[1].total == Decimal("368")
    assert report.plans[2].input_decisions[0].choice == "buy"


def test_mixed_optional_cycle_retains_valid_buy(mixed_inputs: Inputs) -> None:
    """An invalid nested build must not invalidate manufacturing with bought inputs."""
    mixed_inputs.blueprints[5] = replace(
        mixed_inputs.blueprints[5], materials=(Material(type_id=2, quantity=1),)
    )
    mixed_inputs.adjusted_prices[2] = Decimal(0)
    plan = build_report(mixed_inputs, product_ids=(2,)).plans[2]
    assert plan.total == Decimal("250")
    assert plan.input_decisions[0].choice == "buy"
    assert "cycle" in plan.input_decisions[0].reason
    assert any("cycle" in warning for warning in plan.warnings)


def test_mixed_known_branch_is_optimized_despite_unrelated_missing_price(
    mixed_inputs: Inputs,
) -> None:
    """Keep valid sourcing decisions without claiming an incomplete total is known."""
    mixed_inputs.items[8] = Item(type_id=8, name="Unpriced terminal input")
    mixed_inputs.adjusted_prices[8] = Decimal(0)
    mixed_inputs.blueprints[3] = replace(
        mixed_inputs.blueprints[3],
        materials=(Material(type_id=4, quantity=1), Material(type_id=8, quantity=1)),
    )
    plan = build_report(mixed_inputs, product_ids=(2,)).plans[2]
    assert plan.input_decisions[0].choice == "build"
    assert plan.input_decisions[0].chosen_cost == Decimal("237.59")
    assert plan.total is None
    assert plan.status == "incomplete"
    assert all(outcome.total_profit is None for outcome in plan.outcomes)
    assert any("Unpriced terminal input" in warning for warning in plan.warnings)


@pytest.fixture
def pi_inputs(inputs: Inputs) -> Inputs:
    """Provide a manufactured product supplied with bulk-produced Robotics."""
    for type_id, material in load_catalog().items():
        inputs.items[type_id] = Item(
            type_id=type_id,
            name=material.name,
            volume=material.volume,
        )
        inputs.input_prices[type_id] = (
            Decimal(100) if material.tier == Tier.P1 else Decimal(100000)
        )
    inputs.blueprints[3] = replace(
        inputs.blueprints[3], materials=(Material(type_id=9848, quantity=1),)
    )
    inputs.originals = (Original(blueprint_id=3, item_id=3, me=0, te=0),)
    inputs.adjusted_prices[9848] = Decimal(0)
    inputs.markets[60003760, 2] = Market(
        station_id=60003760, type_id=2, history_price=Decimal(100)
    )
    return inputs


def test_pi_industry_costs_do_not_include_surplus_procurement(
    pi_inputs: Inputs,
) -> None:
    """Steady Robotics costs reach manufacturing, while the cash illustration rounds."""
    disabled = build_report(pi_inputs, product_ids=(2,))
    assert len(disabled.plans) == 1
    assert disabled.plans[0].total == Decimal(1000000)
    report = build_report(pi_inputs, product_ids=(2,), build_pi=True)
    buy, make, mixed = report.plans
    assert buy.total == disabled.plans[0].total
    assert not buy.pi_inputs
    assert not make.shopping
    assert make.total == mixed.total == Decimal(59600) / 3 * 10
    assert make.nodes[0].cost == make.total
    assert make.input_transport_cost == pytest.approx(Decimal(3520))
    assert make.output_transport_cost == Decimal(33)
    assert make.pi_procurement is not None
    assert make.pi_procurement.total == Decimal(238400)
    assert make.pi_procurement.input_transport_cost == Decimal(4224)
    robotics = next(s for s in make.pi_procurement.steps if s.type_id == 9848)
    assert (robotics.required, robotics.produced, robotics.leftover) == (10, 12, 2)
    allocated = mixed.total_with_transport
    outlay = make.pi_procurement.total_with_transport
    assert allocated is not None and outlay is not None
    assert allocated < outlay


def test_pi_outputs_and_procurement_csv(
    pi_inputs: Inputs,
    tmp_path: Path,
) -> None:
    """Both presentation formats and distinct CSV grains describe the same ledgers."""
    report = build_report(pi_inputs, product_ids=(2,), build_pi=True)
    for text in (render_html(report), render_markdown(report)):
        assert "PI External Shopping List" in text
        assert "PI production and leftovers" in text
        assert "Steady-state PI allocated cost" in text
        assert "Illustrative" in text
    paths = write_reports(report, destination=tmp_path)
    assert tmp_path / "pi-procurement.csv" in paths
    rows = list(
        csv.DictReader(
            io.StringIO((tmp_path / "pi-procurement.csv").read_text(encoding="utf-8"))
        )
    )
    production = [
        row
        for row in rows
        if row["row_kind"] == "production" and row["pi_type_id"] == "9848"
    ]
    assert len(production) == 2
    assert all(row["produced_units"] == "12" for row in production)
    assert all(row["leftover_units"] == "2" for row in production)
    summary = list(csv.DictReader(io.StringIO(render_csv(report))))
    assert summary[1]["build_pi"] == "True"
    assert Decimal(summary[1]["pi_p1_p2_tax_rate"]) == Decimal(".06")


def test_pi_procurement_collision_is_preflighted(
    pi_inputs: Inputs, tmp_path: Path
) -> None:
    """A procurement collision must not leave newly written report companions."""
    target = tmp_path / "pi-procurement.csv"
    target.write_text("existing", encoding="utf-8")
    report = build_report(pi_inputs, product_ids=(2,), build_pi=True)
    with pytest.raises(FileExistsError):
        write_reports(report, destination=tmp_path)
    assert target.read_text(encoding="utf-8") == "existing"
    assert not (tmp_path / "industry-report.csv").exists()
    assert not (tmp_path / "html").exists()
    disabled = build_report(pi_inputs, product_ids=(2,))
    paths = write_reports(disabled, destination=tmp_path)
    assert target not in paths
    assert target.read_text(encoding="utf-8") == "existing"
    assert "allocated_pi_cost" not in render_csv(disabled)


def test_pi_cli_enables_supply_and_passes_factory_rates(
    pi_inputs: Inputs,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The CLI must pass opt-in collection and both independent rate settings."""
    pi_inputs.static_release_id = "20260101T000000Z"
    read = Mock(return_value=(pi_inputs, (2,)))
    monkeypatch.setattr(industry_application, "read_inputs", read)
    settings = Mock(spec=EveArgusSettings)
    settings.corporation_id = 7
    settings.argus_dynamic_database = tmp_path / "dynamic"
    settings.market_history_database = tmp_path / "history"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "industry",
            "--system-id",
            "30000142",
            "--to",
            str(tmp_path),
            "--type-id",
            "2",
            "--build-pi",
            "--pi-p2-p4-tax",
            "10",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert read.call_args.kwargs["build_pi"] is True
    directory = next(tmp_path.glob("industry-*"))
    assert (directory / "pi-procurement.csv").is_file()
    pi_rows = list(
        csv.DictReader(
            io.StringIO((directory / "pi-procurement.csv").read_text(encoding="utf-8"))
        )
    )
    assert pi_rows
    assert {row["static_release_id"] for row in pi_rows} == {"20260101T000000Z"}
    assert not (directory / "markdown").exists()
    rows = list(
        csv.DictReader(
            io.StringIO((directory / "industry-report.csv").read_text(encoding="utf-8"))
        )
    )
    assert Decimal(rows[1]["pi_p1_p2_tax_rate"]) == Decimal(".06")
    assert Decimal(rows[1]["pi_p2_p4_tax_rate"]) == Decimal(".10")
    assert Decimal(rows[1]["allocated_pi_cost"]) == Decimal(69680) / 3 * 10


def test_cli_requires_system_and_valid_rates(tmp_path: Path) -> None:
    """Require a system and reject invalid percentages and conflicting selections."""
    runner = CliRunner()
    common = ["reports", "industry", "--to", str(tmp_path)]
    assert runner.invoke(app, [*common, "--help"]).exit_code == 0
    assert runner.invoke(app, common).exit_code == 2
    for flags in (
        ["--system-id", "0"],
        ["--system-id", "123", "--sales-tax", "-1"],
        ["--system-id", "123", "--broker-fee", "101"],
        ["--system-id", "123", "--transportation", "-0.01"],
        ["--system-id", "123", "--transportation", "nan"],
        ["--system-id", "123", "--transportation", "inf"],
        ["--system-id", "123", "--build-cutoff", "-1"],
        ["--system-id", "123", "--build-cutoff", "101"],
        ["--system-id", "123", "--build-cutoff", "nan"],
        ["--system-id", "123", "--pi-p1-p2-tax", "nan"],
        ["--system-id", "123", "--pi-p2-p4-tax", "101"],
        ["--system-id", "123", "--owned", "--sample"],
    ):
        assert runner.invoke(app, [*common, *flags]).exit_code == 2


@pytest.mark.parametrize(
    ("markdown", "transportation"), [(False, None), (True, "0.05"), (False, "0")]
)
def test_cli_generates_linked_outputs_and_keeps_warnings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mixed_inputs: Inputs,
    caplog: pytest.LogCaptureFixture,
    *,
    markdown: bool,
    transportation: str | None,
) -> None:
    """Use selected settings and options to render one timestamped artifact set."""
    mixed_inputs.warnings.append("Synthetic warning")
    read = Mock(return_value=(mixed_inputs, (2,)))
    monkeypatch.setattr(industry_application, "read_inputs", read)
    formatter = Mock(wraps=industry_render.format_markdown)
    monkeypatch.setattr(industry_render, "format_markdown", formatter)
    caplog.set_level(logging.INFO)
    settings = Mock(spec=EveArgusSettings)
    settings.corporation_id = 7
    settings.argus_dynamic_database = tmp_path / "dynamic"
    settings.market_history_database = tmp_path / "history"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "industry",
            "--system-id",
            "30000142",
            "--to",
            str(tmp_path),
            "--type-id",
            "2",
            "--sales-tax",
            "5",
            "--broker-fee",
            "2",
            "--quiet",
            *(["--markdown"] if markdown else []),
            *(["--build-cutoff", "4"] if markdown else []),
            *(
                ["--transportation", transportation]
                if transportation is not None
                else []
            ),
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert "Synthetic warning" in result.output
    assert "Wrote" not in result.output
    assert read.call_args.kwargs["system_id"] == 30000142
    assert read.call_args.kwargs["corporation_id"] == 7
    directory = next(tmp_path.glob("industry-*"))
    with (directory / "industry-report.csv").open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 3
    assert rows[2]["production_strategy"] == "buy-build-inputs"
    assert rows[0]["sales_tax_rate"] == "0.05"
    assert rows[0]["broker_fee_rate"] == "0.02"
    assert Decimal(rows[0]["build_cutoff_pct"]) == (4 if markdown else 8)
    assert Decimal(rows[0]["transportation_factor"]) == Decimal(
        transportation or "0.033"
    )
    if transportation != "0":
        assert "Missing Jita historical average" in result.output
    html = (directory / "html" / "index.html").read_text(encoding="utf-8")
    assert "group-9.html" in html
    assert (directory / "html" / "group-9.html").is_file()
    detail = (directory / "html" / "group-9.html").read_text(encoding="utf-8")
    assert "Input sourcing decisions" in detail
    assert "production-2-buy-build-inputs" in detail
    assert (directory / "markdown" / "index.md").is_file() == markdown
    assert (directory / "markdown").exists() == markdown
    assert bool(formatter.call_count) == markdown
    phase_timings = {
        message.split()[1].removeprefix("label="): float(
            message.split()[2].removeprefix("elapsed=")
        )
        for record in caplog.records
        if (message := record.getMessage()).startswith("timing label=industry.")
    }
    assert set(phase_timings) == {
        "industry.read_inputs",
        "industry.build_report",
        "industry.presentation",
        "industry.csv",
        "industry.html",
        "industry.write",
        *(("industry.markdown",) if markdown else ()),
    }
    assert all(elapsed >= 0 for elapsed in phase_timings.values())
    assumptions = (directory / "html" / "assumptions.html").read_text(encoding="utf-8")
    assert "Jita" in assumptions
    assert "station service" in assumptions.lower()


@pytest.mark.parametrize("extension", ["html", "md"])
def test_page_rendering_reuses_compiled_template(
    inputs: Inputs, monkeypatch: pytest.MonkeyPatch, *, extension: str
) -> None:
    """Compile each template once across pages, preserving local and remote links."""
    pages = industry_render.report_pages(build_report(inputs, product_ids=(2,)))
    env = industry_render.environment()
    compile_template = Mock(wraps=env.compile)
    monkeypatch.setattr(env, "compile", compile_template)
    factory = Mock(return_value=env)
    monkeypatch.setattr(industry_render, "environment", factory)
    rendered = industry_render.render_pages(pages, extension=extension)
    factory.assert_called_once_with()
    assert compile_template.call_count == (2 if extension == "html" else 1)
    assert f"group-9.{extension}#item-2" in rendered[f"index.{extension}"]
    assert f"index.{extension}#index-item-2" in rendered[f"group-9.{extension}"]
    assert "#production-2-buy-all-inputs" in rendered[f"group-9.{extension}"]


def test_disabled_markdown_does_not_preflight_existing_markdown_path(
    tmp_path: Path, inputs: Inputs
) -> None:
    """Only check requested formats, leaving previous Markdown artifacts intact."""
    markdown_path = tmp_path / "markdown"
    markdown_path.write_text("Existing artifact", encoding="utf-8")
    report = build_report(inputs, product_ids=(2,))
    paths = write_reports(report, destination=tmp_path)
    assert all(path.suffix != ".md" for path in paths)
    assert markdown_path.read_text(encoding="utf-8") == "Existing artifact"
    with pytest.raises(ValueError, match="Destination is not a directory"):
        write_reports(report, destination=tmp_path, markdown=True, overwrite=True)


def test_history_staleness_boundary(inputs: Inputs) -> None:
    """History receipt age is stale only when greater than the configured duration."""
    from pfmsoft.eve_argus.reports.industry import Source

    received = datetime(2026, 1, 1, tzinfo=UTC)
    source = Source(
        label="History",
        reference="fixture",
        received_at=received.isoformat(),
        history_stale_days=7,
    )
    assert source.freshness(now=received + timedelta(days=7)) == "fresh"
    assert source.freshness(now=received + timedelta(days=7, seconds=1)) == "stale"


def test_fees_and_missing_prices(inputs: Inputs) -> None:
    """Keep cost and sale scenarios precise and leave unknown costs unknown."""
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        buy=Decimal("1000"),
        sell=Decimal("1000"),
        history_price=Decimal("1000"),
    )
    report = build_report(inputs, product_ids=(2,), transportation_factor=Decimal(0))
    plan = report.plans[0]
    buy, sell, history = plan.outcomes[:3]
    assert buy.net_per_unit == Decimal("964")
    assert sell.net_per_unit == history.net_per_unit == Decimal("954")
    assert plan.total is not None
    assert plan.total == sum(p.cost for p in plan.shopping) + sum(
        j.total_fee for j in plan.jobs
    )
    assert plan.unit_cost == plan.total / 10
    assert buy.total_profit == (Decimal("964") - plan.unit_cost) * 10
    inputs.input_prices.clear()
    incomplete = build_report(inputs, product_ids=(2,)).plans[0]
    assert incomplete.total is None
    assert incomplete.input_transport_cost is None
    assert incomplete.transportation_cost is None
    assert all(outcome.total_profit is None for outcome in incomplete.outcomes)
    assert any("Missing Jita" in warning for warning in incomplete.warnings)


def test_transportation_uses_external_inputs_and_jita_history(inputs: Inputs) -> None:
    """Charge each leg once, irrespective of sale hub or spot-price movements."""
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        buy=Decimal("200"),
        sell=Decimal("1000"),
        history_price=Decimal("100"),
    )
    inputs.markets[60008494, 2] = Market(
        station_id=60008494,
        type_id=2,
        sell=Decimal("2000"),
        history_price=Decimal("300"),
    )
    report = build_report(
        inputs, product_ids=(2,), sales_tax_rate=Decimal(0), broker_fee_rate=Decimal(0)
    )
    plan = report.plans[0]
    assert plan.total == Decimal("376.75")
    assert plan.input_transport_cost == Decimal("11.880")
    assert plan.output_transport_cost == Decimal("33.000")
    assert plan.transportation_cost == Decimal("44.880")
    assert plan.total_with_transport == Decimal("421.630")
    assert plan.unit_cost_with_transport == Decimal("42.163")
    for outcome in plan.outcomes:
        if outcome.price is None:
            continue
        assert outcome.profit_per_unit == outcome.price - Decimal("42.163")
        assert outcome.total_profit == (outcome.price - Decimal("42.163")) * 10
        assert outcome.return_pct == (
            100 * (outcome.price - Decimal("42.163")) * 10 / Decimal("421.630")
        )
    row = next(csv.DictReader(io.StringIO(render_csv(report))))
    assert Decimal(row["input_transport_cost"]) == Decimal("11.880")
    assert Decimal(row["output_transport_cost"]) == Decimal("33.000")
    assert Decimal(row["allocated_cost_with_transport"]) == Decimal("421.630")
    assert Decimal(row["unit_cost_with_transport"]) == Decimal("42.163")
    for text in (render_html(report), render_markdown(report)):
        assert "Inbound transportation ISK" in text
        assert "Outbound transportation ISK" in text
        assert "Total cost incl. transportation ISK" in text
        assert "421.63" in text
    inputs.markets[60003760, 2] = replace(
        inputs.markets[60003760, 2], sell=Decimal("1")
    )
    repriced = build_report(inputs, product_ids=(2,)).plans[0]
    assert repriced.output_transport_cost == plan.output_transport_cost
    assert repriced.total_with_transport == plan.total_with_transport


@pytest.mark.parametrize(
    ("factor", "history_price", "expected"),
    [
        (Decimal("0.033"), Decimal("100"), ("11.88", "33.00", "44.88")),
        (Decimal("0.033"), None, ("11.88", "Unavailable", "Unavailable")),
        (Decimal(0), None, ("0.00", "0.00", "0.00")),
    ],
)
def test_sales_tables_show_transport_costs_beside_fees(
    inputs: Inputs,
    *,
    factor: Decimal,
    history_price: Decimal | None,
    expected: tuple[str, str, str],
) -> None:
    """Include both transport legs and their total in every fee-bearing table."""
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        sell=Decimal("1000"),
        history_price=history_price,
    )
    report = build_report(inputs, product_ids=(2,), transportation_factor=factor)
    pages = industry_render.report_pages(report)
    headings = (
        "Inbound transport/batch",
        "Outbound transport/batch",
        "Total transport/batch",
    )
    fee_tables = [
        table
        for content in pages.values()
        for section in content
        for table in section.tables
        if "Sales tax/batch" in table.headings
    ]
    assert len(fee_tables) > 1
    for table in fee_tables:
        broker_column = table.headings.index("Broker fee/batch")
        assert table.headings[broker_column + 1 : broker_column + 4] == headings
        for row in table.rows:
            assert len(row) == len(table.headings)
            assert row[broker_column + 1 : broker_column + 4] == expected
    for extension in ("html", "md"):
        rendered = industry_render.render_pages(pages, extension=extension)
        for text in rendered.values():
            if "Sales tax/batch" in text:
                assert all(heading in text for heading in headings)


@pytest.mark.parametrize("factor", [Decimal("0.033"), Decimal(0)])
def test_missing_transport_history_preserves_production_cost(
    inputs: Inputs, *, factor: Decimal
) -> None:
    """Missing outbound valuation is unknown unless transportation is disabled."""
    inputs.markets[60003760, 2] = Market(
        station_id=60003760, type_id=2, sell=Decimal("1000")
    )
    inputs.markets[60008494, 2] = Market(
        station_id=60008494,
        type_id=2,
        sell=Decimal("2000"),
        history_price=Decimal("300"),
    )
    report = build_report(inputs, product_ids=(2,), transportation_factor=factor)
    plan = report.plans[0]
    assert plan.total == Decimal("376.75")
    assert plan.status == "complete"
    sell = next(outcome for outcome in plan.outcomes if outcome.basis == "sell_5pct")
    if factor:
        assert plan.input_transport_cost == Decimal("11.880")
        assert plan.output_transport_cost is None
        assert plan.total_with_transport is None
        assert sell.profit_per_unit is None
        assert sell.total_profit is None
        assert sell.return_pct is None
        assert all(outcome.total_profit is None for outcome in plan.outcomes)
        assert sell.status == "missing transportation estimate"
        assert any("Missing Jita historical average" in w for w in plan.warnings)
        assert not profit_opportunities(report).tables[0].rows
        row = next(csv.DictReader(io.StringIO(render_csv(report))))
        assert Decimal(row["allocated_cost"]) == Decimal("376.75")
        assert row["allocated_cost_with_transport"] == ""
        assert row["jita_sell_5pct_profit_per_unit"] == ""
    else:
        assert plan.input_transport_cost == plan.output_transport_cost == 0
        assert plan.total_with_transport == plan.total
        assert sell.profit_per_unit == Decimal("954") - Decimal("37.675")
        assert not any("transportation" in w for w in plan.warnings)


@pytest.mark.parametrize(
    "factor", [Decimal("-0.01"), Decimal("NaN"), Decimal("Infinity")]
)
def test_invalid_transportation_factors(inputs: Inputs, *, factor: Decimal) -> None:
    """Reject invalid fractions before performing report calculations."""
    with pytest.raises(ValueError, match="Transportation factor"):
        build_report(inputs, product_ids=(2,), transportation_factor=factor)


@pytest.mark.parametrize("price", [Decimal("-1"), Decimal("NaN"), Decimal("Infinity")])
def test_invalid_transport_history_prices(inputs: Inputs, *, price: Decimal) -> None:
    """Reject invalid outbound valuation instead of producing a transport quote."""
    inputs.markets[60003760, 2] = Market(
        station_id=60003760, type_id=2, history_price=price
    )
    with pytest.raises(ValueError, match="Jita historical average must"):
        build_report(inputs, product_ids=(2,))


def test_blueprint_ties_and_output_safety(tmp_path: Path, inputs: Inputs) -> None:
    """Select one real BPO and preflight all linked files before writing."""
    inputs.originals = (
        Original(blueprint_id=3, item_id=8, me=10, te=4),
        Original(blueprint_id=3, item_id=7, me=10, te=4, quantity=2),
        Original(blueprint_id=3, item_id=9, me=9, te=20),
    )
    report = build_report(inputs, product_ids=(2,))
    copying = next(job for job in report.plans[0].jobs if job.activity == "copying")
    assert (copying.original_item_id, copying.me, copying.te) == (7, 10, 4)
    paths = write_reports(report, destination=tmp_path)
    old = paths[0].read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_reports(report, destination=tmp_path)
    assert paths[0].read_text(encoding="utf-8") == old
    assert write_reports(report, destination=tmp_path, overwrite=True) == paths


def test_cross_format_escape_and_agreement(inputs: Inputs) -> None:
    """Render one model without unescaped HTML or inconsistent CSV amounts."""
    inputs.items[2] = replace(inputs.items[2], name="<script>alert(1)</script>|Product")
    report = build_report(inputs, product_ids=(2,))
    row = next(csv.DictReader(io.StringIO(render_csv(report))))
    assert row["name"] == inputs.items[2].name
    assert Decimal(row["unit_cost"]) == report.plans[0].unit_cost
    html = render_html(report)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    markdown = render_markdown(report)
    assert "\\|" in markdown
    from pfmsoft.eve_argus.helpers.markdown import format_markdown

    assert format_markdown(markdown) == markdown


@pytest.mark.parametrize("missing_market", [False, True])
def test_group_sales_summary(inputs: Inputs, *, missing_market: bool) -> None:
    """Summarize only this group's Jita sell scenarios before linked details."""
    inputs.items[2] = replace(inputs.items[2], name="<Product>")
    inputs.items[4] = Item(type_id=4, name="Other product", group_id=None)
    inputs.blueprints[5] = replace(inputs.blueprints[3], blueprint_id=5, product_id=4)
    inputs.originals += (Original(blueprint_id=5, item_id=43, me=10, te=20),)
    if not missing_market:
        inputs.markets[60003760, 2] = Market(
            station_id=60003760,
            type_id=2,
            buy=Decimal("500"),
            sell=Decimal("1000"),
            sell_depth=123,
            history_price=Decimal("1500"),
            daily_sales=Decimal("12.5"),
        )
    inputs.markets[60008494, 2] = Market(
        station_id=60008494, type_id=2, sell=Decimal("2000")
    )
    report = build_report(inputs, product_ids=(2, 4))
    plan = report.plans[0]
    report = replace(
        report,
        plans=(plan, replace(plan, strategy="make-all-inputs"), report.plans[1]),
    )
    pages = industry_render.report_pages(report)
    summary = pages["group-9"][0].tables[0]
    for section in pages["index"]:
        for entry in section.tables:
            assert [row[0].value for row in entry.sort_keys] == [
                row[0] for row in entry.rows
            ]
    assert summary.caption == "Sales Data Summary — Jita sell_5pct"
    assert len(summary.rows) == 2
    assert [row[:4] for row in summary.rows] == [
        ("<Product>", strategy, "Jita", "sell_5pct")
        for strategy in ("buy-all-inputs", "make-all-inputs")
    ]
    assert all(
        row[4] == ("Unavailable" if missing_market else "1,000.00")
        for row in summary.rows
    )
    assert all(
        row[-3:-1]
        == (("Unavailable", "Unavailable") if missing_market else ("123", "12.50"))
        for row in summary.rows
    )
    for row, strategy in enumerate(("buy-all-inputs", "make-all-inputs")):
        assert summary.cell_links[row, 0] == "item-2"
        assert summary.cell_links[row, 1] == f"production-2-{strategy}"
        detail = next(
            section
            for section in pages["group-9"]
            if section.anchor == f"production-2-{strategy}"
        ).tables[0]
        assert summary.rows[row][2:] == next(
            values for values in detail.rows if values[:2] == ("Jita", "sell_5pct")
        )
        assert any(values[:2] == ("Amarr", "sell_5pct") for values in detail.rows)
    assert pages["group-unknown"][0].tables[0].rows[0][0] == "Other product"
    html = industry_render.render_pages(pages, extension="html")["group-9.html"]
    assert html.index(summary.caption) < html.index('<section id="item-2">')
    assert '<a href="#item-2">&lt;Product&gt;</a>' in html
    assert '<a href="#production-2-make-all-inputs">make-all-inputs</a>' in html
    markdown = industry_render.render_pages(pages, extension="md")["group-9.md"]
    assert markdown.index(summary.caption) < markdown.index('id="item-2"')


@pytest.mark.parametrize("group_id", [9, None])
def test_alphabetical_products_and_linked_index_headings(
    inputs: Inputs, *, group_id: int | None
) -> None:
    """Use names, not IDs or market paths, consistently across product views."""
    inputs.items[2] = replace(
        inputs.items[2], name="Zebra", group_id=group_id, market_path="A"
    )
    for type_id, name, path in (
        (4, "alpha", "Z"),
        (6, "Beta", "B"),
        (8, "ALPHA", None),
    ):
        inputs.items[type_id] = replace(
            inputs.items[2], type_id=type_id, name=name, market_path=path
        )
    report = build_report(inputs, product_ids=(2,))
    plan = report.plans[0]
    report = replace(
        report,
        plans=(
            plan,
            replace(plan, type_id=8),
            replace(plan, type_id=6),
            replace(plan, type_id=4, strategy="make-all-inputs"),
            replace(plan, type_id=4),
        ),
    )
    pages = industry_render.report_pages(report)
    group = f"group-{group_id if group_id is not None else 'unknown'}"
    expected_ids = [4, 8, 6, 2]
    expected_rows = ["alpha", "alpha", "ALPHA", "Beta", "Zebra"]
    assert [section.anchor for section in pages[group] if section.index_anchor] == [
        f"item-{type_id}" for type_id in expected_ids
    ]
    summary = pages[group][0].tables[0]
    assert [row[0] for row in summary.rows] == expected_rows
    index = next(
        section for section in pages["index"] if section.anchor == f"index-{group}"
    )
    assert [row[0] for row in index.tables[0].rows] == expected_rows
    assert [row[0].value for row in index.tables[0].sort_keys] == expected_rows
    assert [index.tables[0].cell_links[row, 0] for row in range(5)] == [
        "item-4",
        "item-4",
        "item-8",
        "item-6",
        "item-2",
    ]
    assert index.tables[0].cell_anchors == {
        (row, 0): f"index-item-{type_id}"
        for row, type_id in zip((0, 2, 3, 4), expected_ids, strict=True)
    }
    html = industry_render.render_pages(pages, extension="html")
    detail = html[f"{group}.html"]
    sidebar = detail.split('aria-label="Products on this page">', 1)[1].split(
        "</nav>", 1
    )[0]
    assert [
        sidebar.index(f'href="#item-{type_id}"') for type_id in expected_ids
    ] == sorted(sidebar.index(f'href="#item-{type_id}"') for type_id in expected_ids)
    assert [
        detail.index(f'<section id="item-{type_id}">') for type_id in expected_ids
    ] == sorted(
        detail.index(f'<section id="item-{type_id}">') for type_id in expected_ids
    )
    link = f'<a href="{group}.html#{group}">Group products</a>'
    assert f"<h3>{link}</h3>" in html["index.html"]
    assert f"<caption>{link}</caption>" in html["index.html"]
    markdown = industry_render.render_pages(pages, extension="md")
    assert f"### [Group products]({group}.md#{group})" in markdown["index.md"]


def test_make_or_buy_component_and_copy_splitting(inputs: Inputs) -> None:
    """Make combines component demand, while buy values it at the Jita boundary."""
    inputs.items[4] = Item(type_id=4, name="Component")
    inputs.items[5] = Item(type_id=5, name="Component blueprint")
    inputs.blueprints[3] = replace(
        inputs.blueprints[3],
        materials=(Material(type_id=4, quantity=2),),
        copying_materials=(Material(type_id=1, quantity=1),),
    )
    inputs.blueprints[5] = Blueprint(
        blueprint_id=5,
        product_id=4,
        output=4,
        max_runs=2,
        materials=(Material(type_id=1, quantity=3),),
        manufacturing_seconds=600,
        copying_seconds=60,
    )
    inputs.originals += (Original(blueprint_id=5, item_id=10, me=0, te=0),)
    inputs.adjusted_prices[4] = Decimal("15")
    inputs.input_prices[4] = Decimal("100")
    inputs.markets[60003760, 2] = Market(
        station_id=60003760, type_id=2, history_price=Decimal("100")
    )
    buy, make, mixed = build_report(inputs, product_ids=(2,)).plans
    component = next(node for node in make.nodes if node.type_id == 4)
    assert component.required == 18
    assert component.produced == 20
    assert [
        job.runs
        for job in make.jobs
        if job.activity == "manufacturing" and job.blueprint_id == 5
    ] == [2, 2, 1]
    assert {line.type_id for line in buy.shopping} == {1, 4}
    assert {line.type_id for line in make.shopping} == {1}
    assert make.total == sum(line.cost for line in make.shopping) + sum(
        job.total_fee for job in make.jobs
    )
    assert make.nodes[0].cost == make.total
    assert buy.input_transport_cost == Decimal("66")
    assert make.input_transport_cost == Decimal("16.5")
    assert buy.output_transport_cost == make.output_transport_cost == Decimal("33")
    assert mixed.total == make.total
    assert component.cost is not None
    assert mixed.input_decisions[0].chosen_cost == component.cost + Decimal("9.9")
    inputs.originals = inputs.originals[:1]
    unavailable = build_report(inputs, product_ids=(2,)).plans[1]
    assert unavailable.total is None
    assert any("Missing owned BPO" in warning for warning in unavailable.warnings)


def test_invention_costs_and_t2_ship_batch(inputs: Inputs) -> None:
    """Budget attempts per BPC and use invented runs, not a fictional T2 BPO."""
    inputs.items[6] = Item(type_id=6, name="T2 ship", family="t2-ship-rig")
    inputs.items[7] = Item(type_id=7, name="T2 blueprint")
    inputs.blueprints[3] = replace(
        inputs.blueprints[3], copying_materials=(Material(type_id=1, quantity=1),)
    )
    inputs.blueprints[7] = Blueprint(
        blueprint_id=7,
        product_id=6,
        output=1,
        max_runs=100,
        materials=(Material(type_id=1, quantity=2),),
        manufacturing_seconds=600,
        copying_seconds=None,
    )
    inputs.inventions = (
        Invention(
            source_blueprint_id=3,
            target_blueprint_id=7,
            base_probability=Decimal("0.3"),
            licensed_runs=1,
            seconds=60,
            materials=(Material(type_id=1, quantity=1),),
        ),
    )
    inputs.indices["invention"] = Decimal("0.03")
    inputs.markets[60003760, 6] = Market(
        station_id=60003760, type_id=6, history_price=Decimal("50")
    )
    plan = build_report(inputs, product_ids=(6,)).plans[0]
    assert plan.reference_runs == plan.produced == 1
    assert plan.nodes[0].me == 2 and plan.nodes[0].te == 4
    assert plan.nodes[0].attempts_per_bpc == 3
    assert sum(job.runs for job in plan.jobs if job.activity == "invention") == 3
    assert all(job.blueprint_id != 7 for job in plan.jobs if job.activity == "copying")
    assert rounded_attempts(Decimal("0.4")) == 3
    assert plan.total is not None
    assert plan.input_transport_cost == Decimal("5.28")
    assert plan.output_transport_cost == Decimal("1.65")


@pytest.mark.parametrize("owned_routes", [0, 1, 2])
def test_invention_lookup_indexes_once_and_preserves_ambiguity(
    inputs: Inputs, *, owned_routes: int
) -> None:
    """Avoid rescanning invention records on repeated blueprint-access checks."""

    class CountedInventions(tuple[Invention, ...]):
        iterations: int = 0

        def __iter__(self) -> Iterator[Invention]:
            self.iterations += 1
            return super().__iter__()

    inputs.items[6] = Item(type_id=6, name="Invented product", family="t2")
    blueprint = replace(inputs.blueprints[3], blueprint_id=7, product_id=6)
    inputs.blueprints[7] = blueprint
    route = Invention(
        source_blueprint_id=3,
        target_blueprint_id=7,
        base_probability=Decimal("0.3"),
        licensed_runs=10,
        seconds=60,
        materials=(),
    )
    inventions = CountedInventions(
        (
            route,
            replace(route, source_blueprint_id=5),
            replace(route, target_blueprint_id=999),
        )
    )
    inputs.inventions = inventions
    inputs.originals = tuple(
        Original(blueprint_id=bp_id, item_id=bp_id, me=10, te=20)
        for bp_id in (3, 5)[:owned_routes]
    )
    planner = Planner(inputs)
    for _ in range(3):
        if owned_routes == 1:
            assert planner.blueprint_access(blueprint)[1] is route
        else:
            with pytest.raises(Unavailable, match="Missing BPO or ambiguous"):
                planner.blueprint_access(blueprint)
    assert inventions.iterations == 1


def test_opportunity_threshold_uses_unrounded_return(inputs: Inputs) -> None:
    """Include the exact 20 percent boundary but not a lower sell-price return."""
    plan = build_report(inputs, product_ids=(2,)).plans[0]
    assert plan.unit_cost is not None
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        history_price=plan.unit_cost * Decimal("1.2"),
        sell=plan.unit_cost * Decimal("1.2"),
        daily_sales=Decimal(plan.produced + 1),
    )
    report = build_report(
        inputs,
        product_ids=(2,),
        sales_tax_rate=Decimal(0),
        broker_fee_rate=Decimal(0),
        transportation_factor=Decimal(0),
    )
    assert report.plans[0].outcomes[1].return_pct == 20
    assert len(profit_opportunities(report).tables[0].rows) == 1
    inputs.markets[60003760, 2] = replace(
        inputs.markets[60003760, 2],
        sell=plan.unit_cost * Decimal("1.199999"),
    )
    report = build_report(
        inputs,
        product_ids=(2,),
        sales_tax_rate=Decimal(0),
        broker_fee_rate=Decimal(0),
        transportation_factor=Decimal(0),
    )
    assert not profit_opportunities(report).tables[0].rows


@pytest.mark.parametrize(
    ("daily_sales", "included"),
    [
        (None, False),
        (Decimal(0), False),
        (Decimal("9.999999"), False),
        (Decimal(10), False),
        (Decimal("10.000001"), True),
        (Decimal(20), True),
    ],
)
def test_opportunities_require_daily_volume_strictly_above_batch(
    inputs: Inputs,
    *,
    daily_sales: Decimal | None,
    included: bool,
) -> None:
    """Missing, lower, and equal volume must not qualify a profitable ten-unit batch."""
    inputs.items[2] = replace(inputs.items[2], group_name="Example group")
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        history_price=Decimal(1000),
        sell=Decimal(1000),
        daily_sales=daily_sales,
    )
    report = build_report(inputs, product_ids=(2,))
    assert report.plans[0].produced == 10
    entry = profit_opportunities(report).tables[0]
    assert bool(entry.rows) is included
    assert entry.headings[:4] == ("Product", "Product group", "Strategy", "Hub")
    if included:
        assert entry.rows[0][1] == "Example group"
        assert entry.cell_links[0, 0] == "item-2"
        assert entry.cell_links[0, 2] == report.plans[0].anchor


def test_opportunity_hub_pages_keep_group_and_strategy_links(inputs: Inputs) -> None:
    """Filter each hub's own demand and retain correct columns after removing Hub."""
    inputs.items[2] = replace(inputs.items[2], group_name="Example group")
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        history_price=Decimal(1000),
        sell=Decimal(1000),
        daily_sales=Decimal(10),
    )
    inputs.markets[60008494, 2] = Market(
        station_id=60008494,
        type_id=2,
        history_price=Decimal(2000),
        sell=Decimal(2000),
        daily_sales=Decimal(20),
    )
    report = build_report(inputs, product_ids=(2,))
    pages = industry_render.report_pages(report)
    opportunities = pages["profit-opportunities"]
    jita = next(s for s in opportunities if s.anchor == "opportunities-hub-60003760")
    amarr = next(s for s in opportunities if s.anchor == "opportunities-hub-60008494")
    assert not jita.tables[0].rows
    entry = amarr.tables[0]
    assert entry.headings[:3] == ("Product", "Product group", "Strategy")
    assert len(entry.rows) == 1
    assert entry.rows[0][:3] == ("Product", "Example group", "buy-all-inputs")
    assert entry.cell_links[0, 2] == report.plans[0].anchor
    for extension in ("html", "md"):
        text = industry_render.render_pages(pages, extension=extension)[
            f"profit-opportunities.{extension}"
        ]
        assert "Example group" in text
        assert f"group-9.{extension}#{report.plans[0].anchor}" in text


def test_opportunities_split_final_product_invention(inputs: Inputs) -> None:
    """Separate final blueprint routes while retaining hub rows, ranking and links."""
    inputs.items[6] = Item(
        type_id=6, name="Invented product", family="t2", group_id=9, group_name="Group"
    )
    inputs.blueprints[7] = replace(inputs.blueprints[3], blueprint_id=7, product_id=6)
    inputs.inventions = (
        Invention(
            source_blueprint_id=3,
            target_blueprint_id=7,
            base_probability=Decimal("0.3"),
            licensed_runs=10,
            seconds=60,
            materials=(),
        ),
    )
    inputs.indices["invention"] = Decimal(0)
    for type_id in (2, 6):
        inputs.markets[60003760, type_id] = Market(
            station_id=60003760,
            type_id=type_id,
            history_price=Decimal(1000),
            sell=Decimal(1000),
            daily_sales=Decimal(100),
            sell_depth=1234567,
        )
        inputs.markets[60008494, type_id] = Market(
            station_id=60008494,
            type_id=type_id,
            history_price=Decimal(2000),
            sell=Decimal(2000),
            daily_sales=Decimal(100),
        )
    report = build_report(inputs, product_ids=(2, 6))
    section = profit_opportunities(report)
    assert [entry.caption for entry in section.tables] == [
        "No invention required",
        "Invention required",
    ]
    for entry, type_id in zip(section.tables, (2, 6), strict=True):
        assert entry.headings[4:9] == (
            "Avg traded Units/day",
            "Profit/unit",
            "Profit/batch",
            "Profit in market/day ISK",
            "Return %",
        )
        assert len(entry.rows) == 2
        assert [row[3] for row in entry.rows] == ["Amarr", "Jita"]
        plan = next(plan for plan in report.plans if plan.type_id == type_id)
        for row in range(2):
            assert entry.rows[row][0] == inputs.items[type_id].name
            assert entry.cell_links[row, 0] == f"item-{type_id}"
            assert entry.cell_links[row, 2] == f"production-{type_id}-buy-all-inputs"
            station_id = (60008494, 60003760)[row]
            outcome = next(
                outcome
                for outcome in plan.outcomes
                if outcome.station_id == station_id and outcome.basis == "sell_5pct"
            )
            for column, value in zip(
                (5, 6, 8),
                (outcome.profit_per_unit, outcome.total_profit, outcome.return_pct),
                strict=True,
            ):
                assert value is not None
                assert entry.rows[row][column] == f"{value:,.2f}"
            assert outcome.profit_per_unit is not None
            assert entry.rows[row][7] == f"{outcome.profit_per_unit * 100:,.2f}"
            if station_id == 60003760:
                assert entry.rows[row][entry.headings.index("5% depth")] == "1,234,567"
            assert entry.sort_keys[row][7].value == format(
                outcome.profit_per_unit * 100, "f"
            )
    pages = industry_render.report_pages(report)
    for station_id in (60003760, 60008494):
        hub = next(
            s
            for s in pages["profit-opportunities"]
            if s.anchor == f"opportunities-hub-{station_id}"
        )
        assert not hub.paragraphs
        for entry, type_id in zip(hub.tables, (2, 6), strict=True):
            assert entry.headings[3:8] == (
                "Avg traded Units/day",
                "Profit/unit",
                "Profit/batch",
                "Profit in market/day ISK",
                "Return %",
            )
            assert len(entry.rows) == 1
            assert entry.rows[0][0] == inputs.items[type_id].name
            assert entry.cell_links[0, 0] == f"item-{type_id}"
            assert entry.cell_links[0, 2] == f"production-{type_id}-buy-all-inputs"
    empty_hub = next(
        s
        for s in pages["profit-opportunities"]
        if s.anchor == "opportunities-hub-60011866"
    )
    assert empty_hub.paragraphs
    assert all(not entry.rows for entry in empty_hub.tables)
    for extension in ("html", "md"):
        text = industry_render.render_pages(pages, extension=extension)[
            f"profit-opportunities.{extension}"
        ]
        assert "No invention required" in text
        assert "Invention required" in text
        assert "Profit in market/day ISK" in text
        assert f"group-9.{extension}#production-6-buy-all-inputs" in text


def test_opportunity_daily_market_profit_uses_unrounded_hub_values(
    inputs: Inputs,
) -> None:
    """Scale net unit profit by fractional regional demand, not batches or rounded quotes."""
    inputs.adjusted_prices[1] = Decimal(0)
    inputs.indices = {"copying": Decimal(0), "manufacturing": Decimal(0)}
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        history_price=Decimal(100),
        sell=Decimal("48.3456789"),
        daily_sales=Decimal("10.000001"),
    )
    inputs.markets[60008494, 2] = Market(
        station_id=60008494,
        type_id=2,
        history_price=Decimal(100),
        sell=Decimal("60.123456789"),
        daily_sales=Decimal("17.125"),
    )
    report = build_report(
        inputs,
        product_ids=(2,),
        sales_tax_rate=Decimal(0),
        broker_fee_rate=Decimal(0),
        transportation_factor=Decimal(0),
    )
    assert report.plans[0].unit_cost == Decimal(36)
    entry = profit_opportunities(report).tables[0]
    column = entry.headings.index("Profit in market/day ISK")
    assert {row[3]: row[column] for row in entry.rows} == {
        "Jita": "123.46",
        "Amarr": "413.11",
    }
    pages = industry_render.report_pages(report)
    for station_id, expected in ((60003760, "123.46"), (60008494, "413.11")):
        hub = next(
            s
            for s in pages["profit-opportunities"]
            if s.anchor == f"opportunities-hub-{station_id}"
        )
        entry = hub.tables[0]
        assert (
            entry.rows[0][entry.headings.index("Profit in market/day ISK")] == expected
        )
        outcome = next(
            o
            for o in report.plans[0].outcomes
            if o.station_id == station_id and o.basis == "sell_5pct"
        )
        market = inputs.markets[station_id, 2]
        assert outcome.profit_per_unit is not None
        assert market.daily_sales is not None
        column = entry.headings.index("Profit in market/day ISK")
        assert entry.sort_keys[0][column].value == format(
            outcome.profit_per_unit * market.daily_sales, "f"
        )
    for extension in ("html", "md"):
        text = industry_render.render_pages(pages, extension=extension)[
            f"profit-opportunities.{extension}"
        ]
        assert "123.46" in text
        assert "413.11" in text


@pytest.mark.parametrize(
    ("sell", "history", "included"),
    [
        (None, Decimal(1000), False),
        (Decimal(40), Decimal(1000), False),
        (Decimal(1000), Decimal(40), True),
    ],
)
def test_opportunities_qualify_and_quote_sell_prices(
    inputs: Inputs, *, sell: Decimal | None, history: Decimal, included: bool
) -> None:
    """Use sell returns for eligibility and all profit columns, without history fallback."""
    inputs.adjusted_prices[1] = Decimal(0)
    inputs.indices = {"copying": Decimal(0), "manufacturing": Decimal(0)}
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        sell=sell,
        history_price=history,
        daily_sales=Decimal(20),
    )
    report = build_report(
        inputs,
        product_ids=(2,),
        sales_tax_rate=Decimal(0),
        broker_fee_rate=Decimal(0),
        transportation_factor=Decimal(0),
    )
    entry = profit_opportunities(report).tables[0]
    assert bool(entry.rows) is included
    if included:
        row = dict(zip(entry.headings, entry.rows[0], strict=True))
        assert row["History avg Price/unit"] == "40.00"
        assert row["Sell 5% Price/unit"] == "1,000.00"
        assert row["Profit/unit"] == "964.00"
        assert row["Profit/batch"] == "9,640.00"
        assert row["Profit in market/day ISK"] == "19,280.00"
        assert row["Return %"] == "2,677.78"


def test_opportunity_sell_fees_preserve_historical_outbound_transport(
    inputs: Inputs,
) -> None:
    """Quote sell-price fees and profits without changing historical hauling valuation."""
    inputs.adjusted_prices[1] = Decimal(0)
    inputs.indices = {"copying": Decimal(0), "manufacturing": Decimal(0)}
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        sell=Decimal(100),
        history_price=Decimal(50),
        daily_sales=Decimal(20),
    )
    report = build_report(
        inputs,
        product_ids=(2,),
        sales_tax_rate=Decimal("0.1"),
        broker_fee_rate=Decimal("0.05"),
        transportation_factor=Decimal("0.033"),
    )
    entry = profit_opportunities(report).tables[0]
    row = dict(zip(entry.headings, entry.rows[0], strict=True))
    assert row["Sales tax/batch"] == "100.00"
    assert row["Broker fee/batch"] == "50.00"
    assert row["Inbound transport/batch"] == "11.88"
    assert row["Outbound transport/batch"] == "16.50"
    assert row["Profit/unit"] == "46.16"
    assert row["Profit/batch"] == "461.62"
    assert row["Profit in market/day ISK"] == "923.24"


@pytest.mark.parametrize(
    ("sell", "history", "status"),
    [
        (Decimal(99), Decimal(100), "Sell 5% price below history average"),
        (Decimal(100), Decimal(100), ""),
        (Decimal("119.999999"), Decimal(100), ""),
        (Decimal(120), Decimal(100), ""),
        (
            Decimal("120.000001"),
            Decimal(100),
            "Sell 5% price more than 20% above history average",
        ),
        (Decimal(120), None, ""),
    ],
)
def test_opportunity_sell_price_warning_uses_unrounded_history_comparison(
    inputs: Inputs,
    *,
    sell: Decimal,
    history: Decimal | None,
    status: str,
) -> None:
    """Warn strictly above 120% of history, retaining the existing below-history warning."""
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        sell=sell,
        history_price=history,
        daily_sales=Decimal(20),
    )
    report = build_report(inputs, product_ids=(2,), transportation_factor=Decimal(0))
    entry = profit_opportunities(report).tables[0]
    assert len(entry.rows) == 1
    assert entry.rows[0][-1] == status
    pages = industry_render.report_pages(report)
    hub = next(
        s
        for s in pages["profit-opportunities"]
        if s.anchor == "opportunities-hub-60003760"
    )
    assert hub.tables[0].rows[0][-1] == status
    if status:
        for extension in ("html", "md"):
            text = industry_render.render_pages(pages, extension=extension)[
                f"profit-opportunities.{extension}"
            ]
            assert status in text


def test_opportunity_invention_split_ignores_intermediate_jobs(
    mixed_inputs: Inputs,
) -> None:
    """Building an invented intermediate does not make the final BPO invented."""
    mixed_inputs.items[4] = replace(mixed_inputs.items[4], family="t2-ship-rig")
    mixed_inputs.blueprints[5] = replace(
        mixed_inputs.blueprints[5], copying_seconds=None
    )
    mixed_inputs.originals = mixed_inputs.originals[:1]
    mixed_inputs.inventions = (
        Invention(
            source_blueprint_id=3,
            target_blueprint_id=5,
            base_probability=Decimal("0.3"),
            licensed_runs=5,
            seconds=60,
            materials=(),
        ),
    )
    mixed_inputs.indices["invention"] = Decimal(0)
    mixed_inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        history_price=Decimal(1000),
        sell=Decimal(1000),
        daily_sales=Decimal(100),
    )
    report = build_report(mixed_inputs, product_ids=(2,))
    assert any(job.activity == "invention" for job in report.plans[1].jobs)
    section = profit_opportunities(report)
    assert len(section.tables[0].rows) == 3
    assert not section.tables[1].rows


def test_opportunity_table_labels_and_navigation_links(inputs: Inputs) -> None:
    """Link both table labels per hub, including tables with no opportunities."""
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        history_price=Decimal(1000),
        sell=Decimal(1000),
        daily_sales=Decimal(100),
    )
    report = build_report(inputs, product_ids=(2,))
    pages = industry_render.report_pages(report)
    html = industry_render.render_pages(pages, extension="html")[
        "profit-opportunities.html"
    ]
    markdown = industry_render.render_pages(pages, extension="md")[
        "profit-opportunities.md"
    ]
    sidebar = html.split('aria-label="Market hubs"', 1)[1].split("</nav>", 1)[0]
    for hub in pages["profit-opportunities"][1:]:
        for suffix, label in (
            ("no-invention", "No invention required"),
            ("invention", "Invention required"),
        ):
            anchor = f"{hub.anchor}-{suffix}"
            assert f'<a href="#{anchor}">{label}</a>' in sidebar
            assert html.count(f'<table id="{anchor}">') == 1
            assert f'<caption><a href="#{anchor}">{label}</a></caption>' in html
            assert markdown.count(f'<a id="{anchor}"></a>') == 1
            assert f"[{label}](#{anchor})" in markdown
    for text in (render_html(report), render_markdown(report)):
        assert "opportunities-no-invention" in text
        assert "opportunities-invention" in text


def test_html_tables_preserve_raw_sort_keys_and_escape_them() -> None:
    """Keep precise numeric, text and missing keys without changing displayed cells."""
    entry = industry_render.table(
        ("Product", "Profit"),
        iter(
            (
                ('<Product "A">', Decimal("1000.000000000000000001")),
                ("Beta", Decimal("-0.000000000000000001")),
                ("Gamma", None),
                ("Delta", 10),
            )
        ),
    )
    assert entry.sort_keys[0][1].kind == "number"
    assert entry.sort_keys[0][1].value == "1000.000000000000000001"
    assert entry.sort_keys[1][1].value == "-0.000000000000000001"
    assert entry.sort_keys[2][1].kind == "missing"
    assert entry.sort_keys[3][1].value == "10"
    pages = {
        "index": [
            industry_render.Section(title="Sorting", anchor="sorting", tables=(entry,))
        ]
    }
    html = industry_render.render_pages(pages, extension="html")["index.html"]
    assert 'data-sort-value="1000.000000000000000001"' in html
    assert 'data-sort-value="-0.000000000000000001"' in html
    assert 'data-sort-kind="missing"' in html
    assert 'data-sort-value="&lt;Product &#34;A&#34;&gt;"' in html
    assert 'class="sort-button"' in html
    assert 'aria-sort="none"' in html
    assert "1,000.00" in html
    markdown = industry_render.render_pages(pages, extension="md")["index.md"]
    assert "data-sort-" not in markdown
    assert "<script" not in markdown
    assert "1,000.00" in markdown


def test_numeric_columns_are_grouped_and_right_aligned() -> None:
    """Align numeric headers and cells, retaining missing values and raw sort keys."""
    entry = industry_render.table(
        ("Product", "5% depth", "Profit"),
        (
            ("Alpha", 1234567, Decimal("12345.678")),
            ("Beta", None, Decimal("-1234.567")),
        ),
    )
    assert entry.numeric_columns == frozenset((1, 2))
    assert entry.rows[0] == ("Alpha", "1,234,567", "12,345.68")
    assert entry.rows[1] == ("Beta", "Unavailable", "-1,234.57")
    assert entry.sort_keys[0][1].value == "1234567"
    assert industry_render.number(-1234567) == "-1,234,567"
    assert industry_render.number(True) == "True"
    pages = {
        "alignment": [
            industry_render.Section(
                title="Alignment", anchor="alignment", tables=(entry,)
            )
        ]
    }
    html = industry_render.render_pages(pages, extension="html")["alignment.html"]
    assert '<th scope="col" aria-sort="none" class="numeric">' in html
    assert (
        '<td class="numeric" data-sort-kind="number" data-sort-value="1234567">' in html
    )
    assert '<td class="numeric" data-sort-kind="missing"' in html
    markdown = industry_render.render_pages(pages, extension="md")["alignment.md"]
    assert "1,234,567" in markdown
    delimiter = next(line for line in markdown.splitlines() if line.startswith("| ---"))
    columns = [cell.strip() for cell in delimiter.split("|")[1:-1]]
    assert not columns[0].endswith(":")
    assert all(cell.endswith(":") for cell in columns[1:])
    tokens = MarkdownIt().enable("table").parse(markdown)
    assert [token.attrGet("style") for token in tokens if token.type == "th_open"] == [
        None,
        "text-align:right",
        "text-align:right",
    ]
    assert sum(token.type == "tr_open" for token in tokens) == 3


def test_not_owned_uses_hypothetical_research_only_for_missing_bpos(
    inputs: Inputs,
) -> None:
    """Keep actual research and explicitly mark hypothetical blueprint access."""
    inputs.items[4] = Item(type_id=4, name="Unowned product", meta_level=0)
    inputs.items[5] = Item(type_id=5, name="Unowned blueprint")
    inputs.blueprints[5] = replace(inputs.blueprints[3], blueprint_id=5, product_id=4)
    selected = select_bpo_products(
        inputs, published_blueprint_ids={3, 5}, owned=False, me=8, te=16
    )
    assert selected == (4,)
    hypothetical = next(
        original for original in inputs.originals if original.blueprint_id == 5
    )
    assert (hypothetical.item_id, hypothetical.me, hypothetical.te) == (None, 8, 16)
    assert inputs.originals[0].me == 10
    assert any("hypothetical" in warning for warning in inputs.warnings)


def test_render_failure_writes_nothing(
    tmp_path: Path, inputs: Inputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A renderer failure is reported before creating output directories."""

    def fail(_report: object) -> str:
        raise ValueError("renderer failure")

    monkeypatch.setattr(industry_render, "render_csv", fail)
    destination = tmp_path / "report"
    with pytest.raises(ValueError, match="renderer failure"):
        write_reports(build_report(inputs, product_ids=(2,)), destination=destination)
    assert not destination.exists()


def test_optional_markdown_failure_writes_nothing(
    tmp_path: Path, inputs: Inputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finish rendering every requested format before writing any output."""
    monkeypatch.setattr(
        industry_render,
        "format_markdown",
        Mock(side_effect=ValueError("Markdown formatting failed")),
    )
    destination = tmp_path / "report"
    with pytest.raises(ValueError, match="Markdown formatting failed"):
        write_reports(
            build_report(inputs, product_ids=(2,)),
            destination=destination,
            markdown=True,
        )
    assert not destination.exists()
