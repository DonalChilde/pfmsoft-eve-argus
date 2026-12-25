"""Integration tests for market-order selection against an SDE release."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner

from pfmsoft.eve_argus.application import market_orders as operation
from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.cli.fetch import region_orders
from pfmsoft.eve_argus.dynamic import util
from pfmsoft.eve_argus.dynamic.models import MarketOrdersResponse
from pfmsoft.eve_argus.fetch_esi.update import UpdateResult, UpdateStatus
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings


@pytest.mark.parametrize(
    ("region", "selected_id", "expected_exit", "message"),
    [
        (
            {
                "regionID": 42,
                "name": {"en": "Example"},
                "constellationIDs": [],
                "nebulaID": 1,
                "position": {"x": 0, "y": 0, "z": 0},
            },
            42,
            0,
            "",
        ),
        (
            {
                "regionID": 42,
                "name": {"en": "Example"},
                "constellationIDs": [],
                "nebulaID": 1,
                "position": {"x": 0, "y": 0, "z": 0},
            },
            43,
            2,
            "Unknown region IDs",
        ),
        (
            {
                "regionID": 42,
                "name": {"en": "Example"},
                "constellationIDs": [],
                "nebulaID": "incompatible",
                "position": {"x": 0, "y": 0, "z": 0},
            },
            42,
            1,
            "Cannot validate mapRegions for release 20260101T000000Z",
        ),
    ],
)
def test_selection_uses_current_release_before_fetching(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
    region: dict[str, object],
    selected_id: int,
    expected_exit: int,
    message: str,
) -> None:
    """Validate generated region records and release the lock before network work."""
    dynamic_path = tmp_path / "dynamic.sqlite"
    with closing(sqlite3.connect(dynamic_path)) as connection:
        connection.executescript(util.load_table_definitions())
    make_report_sde(
        dynamic_path,
        {
            "marketGroups": (
                "marketGroupID",
                [{"marketGroupID": 1, "name": {"en": "Group"}, "hasTypes": True}],
            ),
            "types": ("typeID", []),
            "mapRegions": ("regionID", [region]),
        },
    )
    settings = Mock(spec=EveArgusSettings)
    settings.application_directory = tmp_path
    settings.argus_dynamic_database = dynamic_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.compatibility_date = None
    resources = Mock()
    manager = Mock()
    manager.__aenter__ = AsyncMock(return_value=resources)
    manager.__aexit__ = AsyncMock(return_value=False)
    factory = Mock(return_value=manager)
    monkeypatch.setattr(region_orders, "EveArgusResources", factory)
    response = MarketOrdersResponse(
        response_metadata_id=1,
        received_at="2026-10-25T00:00:00Z",
        expires_at=None,
        argus_expires_at=None,
        region_id=selected_id,
    )

    async def update(
        *_args: object, **_kwargs: object
    ) -> UpdateResult[MarketOrdersResponse]:
        with closing(sqlite3.connect(dynamic_path, timeout=0)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.rollback()
        return UpdateResult(
            status=UpdateStatus.UPDATED, previous_state=None, new_state=response
        )

    updater = AsyncMock(side_effect=update)
    monkeypatch.setattr(operation, "update_market_orders", updater)
    monkeypatch.setattr(operation.read, "market_order_count", Mock(return_value=0))
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"region_ids": [selected_id]}))

    result = CliRunner().invoke(
        app,
        [
            "fetch",
            "market-orders",
            "--legacy-static",
            "--from",
            str(selection),
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )

    assert result.exit_code == expected_exit, result.output
    assert message in result.output
    if expected_exit == 0:
        updater.assert_awaited_once()
    else:
        factory.assert_not_called()
        updater.assert_not_awaited()


def test_uninitialized_static_workflow_is_reported_before_fetching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Selection files fail visibly when static initialization has not run."""
    settings = Mock(spec=EveArgusSettings)
    settings.application_directory = tmp_path
    settings.argus_dynamic_database = tmp_path / "dynamic.sqlite"
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    factory = Mock()
    monkeypatch.setattr(region_orders, "EveArgusResources", factory)
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"region_ids": [42]}))

    result = CliRunner().invoke(
        app,
        [
            "fetch",
            "market-orders",
            "--legacy-static",
            "--from",
            str(selection),
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )

    assert result.exit_code == 1
    assert "Initialize and populate the static database first" in " ".join(
        result.stderr.split()
    )
    factory.assert_not_called()
