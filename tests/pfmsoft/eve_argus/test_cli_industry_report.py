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
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.cli.reports import industry as command
from pfmsoft.eve_argus.cli.reports._industry_inputs import select_bpo_products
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
        ["--system-id", "123", "--owned", "--sample"],
    ):
        assert runner.invoke(app, [*common, *flags]).exit_code == 2


@pytest.mark.parametrize("markdown", [False, True])
def test_cli_generates_linked_outputs_and_keeps_warnings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    inputs: Inputs,
    caplog: pytest.LogCaptureFixture,
    *,
    markdown: bool,
) -> None:
    """Use selected settings and options to render one timestamped artifact set."""
    inputs.warnings.append("Synthetic warning")
    read = Mock(return_value=(inputs, (2,)))
    monkeypatch.setattr(command, "read_inputs", read)
    monkeypatch.setattr(command, "get_static_database_path", lambda _: tmp_path / "sde")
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
    assert rows[0]["sales_tax_rate"] == "0.05"
    assert rows[0]["broker_fee_rate"] == "0.02"
    html = (directory / "html" / "index.html").read_text(encoding="utf-8")
    assert "group-9.html" in html
    assert (directory / "html" / "group-9.html").is_file()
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
    """Compile once for multiple pages while preserving local and remote links."""
    pages = industry_render.report_pages(build_report(inputs, product_ids=(2,)))
    env = industry_render.environment()
    compile_template = Mock(wraps=env.compile)
    monkeypatch.setattr(env, "compile", compile_template)
    factory = Mock(return_value=env)
    monkeypatch.setattr(industry_render, "environment", factory)
    rendered = industry_render.render_pages(pages, extension=extension)
    factory.assert_called_once_with()
    assert compile_template.call_count == 1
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
    report = build_report(inputs, product_ids=(2,))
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
    assert all(outcome.total_profit is None for outcome in incomplete.outcomes)
    assert any("Missing Jita" in warning for warning in incomplete.warnings)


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
    assert "<script>" not in render_html(report)
    assert "&lt;script&gt;" in render_html(report)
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
        inputs.blueprints[3], materials=(Material(type_id=4, quantity=2),)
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
    buy, make = build_report(inputs, product_ids=(2,)).plans
    component = next(node for node in make.nodes if node.type_id == 4)
    assert component.required == 18
    assert component.produced == 20
    assert [
        job.runs
        for job in make.jobs
        if job.activity == "manufacturing" and job.blueprint_id == 5
    ] == [2, 2, 1]
    assert {line.type_id for line in buy.shopping} == {4}
    assert {line.type_id for line in make.shopping} == {1}
    assert make.total == sum(line.cost for line in make.shopping) + sum(
        job.total_fee for job in make.jobs
    )
    assert make.nodes[0].cost == make.total
    inputs.originals = inputs.originals[:1]
    unavailable = build_report(inputs, product_ids=(2,)).plans[1]
    assert unavailable.total is None
    assert any("Missing owned BPO" in warning for warning in unavailable.warnings)


def test_invention_costs_and_t2_ship_batch(inputs: Inputs) -> None:
    """Budget attempts per BPC and use invented runs, not a fictional T2 BPO."""
    inputs.items[6] = Item(type_id=6, name="T2 ship", family="t2-ship-rig")
    inputs.items[7] = Item(type_id=7, name="T2 blueprint")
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
    plan = build_report(inputs, product_ids=(6,)).plans[0]
    assert plan.reference_runs == plan.produced == 1
    assert plan.nodes[0].me == 2 and plan.nodes[0].te == 4
    assert plan.nodes[0].attempts_per_bpc == 3
    assert sum(job.runs for job in plan.jobs if job.activity == "invention") == 3
    assert all(job.blueprint_id != 7 for job in plan.jobs if job.activity == "copying")
    assert rounded_attempts(Decimal("0.4")) == 3
    assert plan.total is not None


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
    """Include the exact 20 percent boundary but not a lower history return."""
    plan = build_report(inputs, product_ids=(2,)).plans[0]
    assert plan.unit_cost is not None
    inputs.markets[60003760, 2] = Market(
        station_id=60003760,
        type_id=2,
        history_price=plan.unit_cost * Decimal("1.2"),
    )
    report = build_report(
        inputs, product_ids=(2,), sales_tax_rate=Decimal(0), broker_fee_rate=Decimal(0)
    )
    assert report.plans[0].outcomes[2].return_pct == 20
    assert len(profit_opportunities(report).tables[0].rows) == 1
    inputs.markets[60003760, 2] = replace(
        inputs.markets[60003760, 2],
        history_price=plan.unit_cost * Decimal("1.199999"),
    )
    report = build_report(
        inputs, product_ids=(2,), sales_tax_rate=Decimal(0), broker_fee_rate=Decimal(0)
    )
    assert not profit_opportunities(report).tables[0].rows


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
