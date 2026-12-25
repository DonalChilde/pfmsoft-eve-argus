"""Verify industry input collection against a release-based static database."""

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

from pfmsoft.eve_argus.application._industry_inputs import read_inputs
from pfmsoft.eve_argus.dynamic.util import load_table_definitions
from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings


def test_unknown_system_is_checked_in_current_release(
    tmp_path: Path,
    make_report_sde: Callable[
        [Path, dict[str, tuple[str, list[dict[str, object]]]]], Path
    ],
) -> None:
    """Industry collection reads current SDE records instead of legacy SQL tables."""
    dynamic = tmp_path / "dynamic.sqlite"
    with sqlite3.connect(dynamic) as connection:
        connection.executescript(load_table_definitions())
    make_report_sde(
        dynamic,
        {
            "types": ("typeID", []),
            "marketGroups": ("marketGroupID", []),
            "groups": ("groupID", []),
            "categories": ("categoryID", []),
            "blueprints": ("blueprintTypeID", []),
            "mapSolarSystems": ("solarSystemID", []),
        },
    )
    settings = Mock(spec=EveArgusSettings)
    settings.application_directory = tmp_path
    settings.eve_link_settings = get_settings(tmp_path).eve_link_settings
    settings.argus_dynamic_database = dynamic
    settings.market_history_database = tmp_path / "history.sqlite"
    with pytest.raises(ValueError, match="Unknown solar system ID 999"):
        read_inputs(
            settings,
            corporation_id=7,
            system_id=999,
            generated_at=datetime(2026, 1, 12, tzinfo=UTC),
            argus_static=False,
        )
