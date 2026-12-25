"""Verify standalone PI operations output from stored snapshot inputs."""

import json
import re
from contextlib import nullcontext
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from pfmsoft.eve_argus.application import planetary_operations as operation
from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.dynamic.models import MarketOrderRecord, MarketOrdersResponse
from pfmsoft.eve_argus.eve_sde_msgspec.models import Localized, TypesRecord
from pfmsoft.eve_argus.pi.catalog import load_catalog
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings
from pfmsoft.eve_argus.static import TypeRecord


def test_planetary_operations_is_the_only_pi_report() -> None:
    """Expose the standalone report and reject the retired browser command."""
    runner = CliRunner()
    result = runner.invoke(app, ["reports", "planetary-operations", "--help"])
    assert result.exit_code == 0
    result = runner.invoke(app, ["reports", "planetary-interaction", "--help"])
    assert result.exit_code == 2
    assert "No such command" in result.output


def test_standalone_report_uses_latest_orders_and_keeps_scope_separate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run real collectors and rendering with independent synthetic scope prices."""
    catalog = load_catalog()
    settings = Mock(spec=EveArgusSettings)
    settings.argus_dynamic_database = tmp_path / "orders.db"
    settings.argus_dynamic_database.touch()
    settings.market_history_database = tmp_path / "missing.db"
    response = MarketOrdersResponse(
        response_metadata_id=7,
        received_at="2025-01-02T10:00:00Z",
        expires_at="2025-01-02T11:00:00Z",
        argus_expires_at=None,
        region_id=10000002,
    )
    other_response = Mock(response_metadata_id=6)
    orders = tuple(
        MarketOrderRecord(
            response_metadata_id=7,
            region_id=10000002,
            duration=90,
            is_buy_order=False,
            issued=response.received_at,
            location_id=location,
            min_volume=1,
            order_id=location,
            price=Decimal(price),
            range="station",
            system_id=system,
            type_id=2393,
            volume_remain=100,
            volume_total=100,
        )
        for system, location, price in (
            (30000142, 60003760, "105.25"),
            (30000142, 61000000, "100.25"),
            (30000144, 62000000, "95.25"),
        )
    )

    def filtered(
        _connection: object, response_id: int, *, type_id: int
    ) -> tuple[MarketOrderRecord, ...]:
        assert response_id == 7
        return orders if type_id == 2393 else ()

    def connection_context(*_args: object, **_kwargs: object) -> nullcontext[object]:
        return nullcontext(object())

    connection = Mock(side_effect=connection_context)
    monkeypatch.setattr(operation, "db_connection_manager", connection)
    monkeypatch.setattr(
        operation.dynamic_read,
        "market_orders_responses",
        Mock(return_value=(response, other_response)),
    )
    monkeypatch.setattr(operation.dynamic_read, "market_orders_filtered", filtered)
    snapshot = Mock()
    snapshot.release_id = "20260101T000000Z"
    snapshot.records.return_value = [
        (
            type_id,
            TypesRecord(typeID=type_id, groupID=1, name=Localized(en=material.name)),
        )
        for type_id, material in catalog.items()
    ]
    snapshot.market_groups.return_value = {}
    snapshot.market_group_paths.return_value = {}

    def static_context(_settings: EveArgusSettings) -> nullcontext[Mock]:
        return nullcontext(snapshot)

    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot", static_context
    )

    output = tmp_path / "operations.html"
    collector = Mock(wraps=operation.collect_price_summaries)
    monkeypatch.setattr(operation, "collect_price_summaries", collector)
    original = tmp_path / "index.html"
    original.write_text("existing browser", encoding="utf-8")
    arguments = [
        "reports",
        "planetary-operations",
        "--legacy-static",
        "--to",
        str(output),
        "--quiet",
    ]
    runner = CliRunner()
    context = {SETTINGS_KEY: settings}
    result = runner.invoke(app, arguments, obj=context)
    assert result.exit_code == 0, (result.output, result.exception)
    snapshot.market_group_paths.assert_called_once()
    assert collector.call_count
    assert all(
        isinstance(record, TypeRecord)
        for call in collector.call_args_list
        for record in call.kwargs["types"].values()
    )
    assert "stale" in result.output
    assert "No priced The Forge history" in result.output
    assert "Open" not in result.output
    assert original.read_text(encoding="utf-8") == "existing browser"
    assert not settings.market_history_database.exists()
    html = output.read_text(encoding="utf-8")
    assert not re.search(r"<(?:script|link)\b[^>]*(?:src|href)=", html)
    assert 'href="?page=planner"' in html
    factory = html.split('<template id="factory-view">', 1)[1]
    factory = factory.split('<dialog id="set-inputs-dialog"', 1)[1].split(
        "</dialog>", 1
    )[0]
    assert 'id="bulk-build-buy" hidden disabled' in factory
    assert 'id="bulk-build-buy-market"' in factory
    assert 'id="bulk-build-buy-threshold"' in factory
    buy_build = html.split('<template id="buy-build-view">', 1)[1].split(
        "</template>", 1
    )[0]
    assert "<h1>P4 Buy/Build</h1>" in buy_build
    assert "Savings vs. buy all / unit" in buy_build
    assert re.search(
        r'<select id="p4-sale-source">\s*<option>Jita Sell 5%</option>',
        buy_build,
    )
    assert re.findall(r'<th scope="col">(.*?)</th>', buy_build)[-7:] == [
        "Sale / unit",
        "Best available profit / unit",
        "Best available margin",
        "Buy all profit / unit",
        "Buy all margin",
        "Build all profit / unit",
        "Build all margin",
    ]
    calculated = html.split('<template id="calculated-costs-view">', 1)[1].split(
        "</template>", 1
    )[0]
    exported = html.split('<template id="exported-costs-view">', 1)[1].split(
        "</template>", 1
    )[0]
    assert 'id="cost-market-source"' in calculated
    assert re.search(
        r'<select id="cost-operation-filter">\s*<option value="" selected>ALL</option>',
        calculated,
    )
    assert re.findall(r'<th scope="col">(.*?)</th>', calculated)[-2:] == [
        "Profit margin",
        "Select",
    ]
    assert ">Export Selected</button>" in calculated
    assert 'id="clear-selected-costs" disabled>Clear Selected</button>' in calculated
    assert 'id="download-costs"' not in calculated
    assert ">Download JSON</button>" in exported
    assert "Export Selected" not in exported
    assert "Clear Selected" not in exported
    assert 'id="clear-costs"' in exported
    assert 'id="cost-market-source"' not in exported
    assert 'id="cost-operation-filter"' not in exported
    stats = html.split('<template id="pi-stats-view">', 1)[1].split("</template>", 1)[0]
    plans = html.split('<template id="factory-plans-view">', 1)[1].split(
        "</template>", 1
    )[0]
    assert "<h1>PI Stats</h1>" in stats
    assert "<h2>PI Buildings</h2>" in stats and "<table>" in stats
    assert "<h1>Factory Plans</h1>" in plans
    assert "<h2>Generic Loadouts</h2>" in plans
    assert "<h2>Split build loadouts</h2>" in plans
    assert re.findall(r'aria-labelledby="(layout-[ab]-title)" data-layout', html) == [
        "layout-a-title",
        "layout-b-title",
    ]
    materials = json.loads(html.split("const piSnapshot = ", 1)[1].split(";\n", 1)[0])
    assert len(materials) == 83
    assert materials["2393"]["prices"] == {
        "Jita Buy 5%": None,
        "Jita Sell 5%": "100.25",
        "The Forge Avg": None,
    }
    data = json.loads(html.split("const marketReports = ", 1)[1].split(";\n", 1)[0])
    assert len(data["jita"]["records"]) == len(data["forge-history"]["records"]) == 83
    assert data["jita"]["static_release_id"] == "20260101T000000Z"
    assert data["forge-history"]["static_release_id"] == "20260101T000000Z"
    forge_row = next(
        row for row in data["forge-prices"]["records"] if row["type_id"] == 2393
    )
    assert forge_row["sell_summary"]["five_price"] == "95.25"
    assert all(call.kwargs == {"read_only": True} for call in connection.call_args_list)

    connection.reset_mock()
    assert runner.invoke(app, arguments, obj=context).exit_code == 1
    connection.assert_not_called()
    assert runner.invoke(app, [*arguments, "--overwrite"], obj=context).exit_code == 0


def test_missing_orders_does_not_create_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing required input produces an actionable error, not empty output."""
    settings = Mock(spec=EveArgusSettings)
    settings.argus_dynamic_database = tmp_path / "missing.db"
    connection = Mock()
    monkeypatch.setattr(operation, "db_connection_manager", connection)
    output = tmp_path / "new" / "operations.html"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "planetary-operations",
            "--legacy-static",
            "--to",
            str(output),
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "fetch market-orders --region-id 10000002" in result.output
    assert not output.parent.exists()
    connection.assert_not_called()
