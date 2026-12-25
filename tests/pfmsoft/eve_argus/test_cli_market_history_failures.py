"""Consistent named failure messages across market-history fetch commands."""

from contextlib import nullcontext
from io import StringIO
from unittest.mock import AsyncMock, Mock

import msgspec
import pytest
from rich.console import Console
from typer.testing import CliRunner

from pfmsoft.eve_argus.application import market_history_selection as operation
from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.cli.fetch import market_history as command
from pfmsoft.eve_argus.cli.fetch._helpers import report_market_history_failure
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import Localized, TypesRecord
from pfmsoft.eve_argus.fetch_esi import market_history_bulk as bulk
from pfmsoft.eve_argus.fetch_esi.update import UpdateResult, UpdateStatus
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup
from pfmsoft.eve_argus.static.models import TypeRecord


@pytest.mark.parametrize("published", [True, False, None])
@pytest.mark.parametrize("message", ["HTTP 404 Not Found", None])
def test_failure_message_format(published: bool | None, message: str | None) -> None:
    """Names are literal, and only explicitly unpublished types get a status label."""
    record = None
    if published is not None:
        record = TypesRecord(
            typeID=28368,
            groupID=1,
            name=Localized(en="Compressed [Arkonor] Blueprint"),
            published=published,
        )
    output = StringIO()
    report_market_history_failure(
        messenger=Console(file=output, width=240),
        region_label="The Forge (10000002)",
        type_id=28368,
        type_record=record,
        failure_message=message,
    )
    name = "Unknown type" if record is None else record.name.en
    status = ", Not Published" if published is False else ""
    assert output.getvalue() == (
        f"Failed: The Forge (10000002), {name} (28368){status}. "
        f"Error Message: {message or 'Update failed.'}\n"
    )


def test_failure_with_unspecified_publication_does_not_invent_status() -> None:
    """An unset publication flag is unknown, not explicitly unpublished."""
    record = TypesRecord(
        typeID=28368,
        groupID=1,
        name=Localized(en="Example"),
        published=msgspec.UNSET,
    )
    output = StringIO()
    report_market_history_failure(
        messenger=Console(file=output, width=240),
        region_label="The Forge (10000002)",
        type_id=28368,
        type_record=record,
        failure_message="HTTP 404",
    )
    assert "Example (28368). Error Message: HTTP 404" in output.getvalue()
    assert "Not Published" not in output.getvalue()


def test_failure_uses_argus_localized_type_name() -> None:
    """Report a localized Argus type without changing failure semantics."""
    output = StringIO()
    report_market_history_failure(
        messenger=Console(file=output, width=240),
        region_label="Region (100)",
        type_id=10,
        type_record=TypeRecord(
            type_id=10, group_id=1, name="Beispiel", published=False
        ),
        failure_message="HTTP 404",
    )
    assert "Beispiel (10), Not Published. Error Message: HTTP 404" in output.getvalue()


@pytest.mark.parametrize(
    "selection",
    ["--type-id", "--active", "--market-types"],
)
@pytest.mark.parametrize("quiet", [False, True])
@pytest.mark.parametrize("published", [True, False])
def test_commands_report_type_names(
    monkeypatch: pytest.MonkeyPatch, selection: str, quiet: bool, published: bool
) -> None:
    """Every selection enriches failures without changing filtering or quiet errors."""
    resources = Mock()
    manager = Mock()
    manager.__aenter__ = AsyncMock(return_value=resources)
    manager.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(command, "EveArgusResources", Mock(return_value=manager))
    region = converters.mapRegions(
        {
            "regionID": 10000002,
            "name": {"en": "The Forge"},
            "constellationIDs": [],
            "nebulaID": 1,
            "position": {"x": 0, "y": 0, "z": 0},
        }
    )
    record = TypesRecord(
        typeID=28368,
        groupID=1,
        marketGroupID=1,
        name=Localized(en="Compressed Arkonor Blueprint"),
        published=published,
    )
    snapshot = Mock()

    def read_records(dataset: str, **_kwargs: object) -> list[tuple[int, object]]:
        return [(10000002, region)] if dataset == "mapRegions" else [(28368, record)]

    snapshot.records.side_effect = read_records
    snapshot.market_groups.return_value = {
        1: DerivedMarketGroup(path_ids=(1,), path_names=("Group",), type_ids=(28368,))
    }
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot",
        Mock(return_value=nullcontext(snapshot)),
    )
    if selection == "--active":
        monkeypatch.setattr(
            operation, "active_type_ids", AsyncMock(return_value={28368})
        )
    updater = AsyncMock(
        return_value=UpdateResult(
            status=UpdateStatus.FAILED,
            previous_state=None,
            failure_message="HTTP 404 Not Found",
        )
    )
    monkeypatch.setattr(bulk, "update_market_history", updater)
    arguments = ["fetch", "market-history", "--region-id", "10000002", selection]
    if selection == "--type-id":
        arguments.append("28368")
    if quiet:
        arguments.append("--quiet")
    result = CliRunner().invoke(
        app, arguments, obj={SETTINGS_KEY: Mock(spec=EveArgusSettings)}
    )
    if selection != "--type-id" and not published:
        assert result.exit_code == 0, result.output
        updater.assert_not_awaited()
        return
    assert result.exit_code == 1, result.output
    status = "" if published else ", Not Published"
    assert (
        "Failed: The Forge (10000002), Compressed Arkonor Blueprint (28368)"
        f"{status}. Error Message: HTTP 404 Not Found"
    ) in " ".join(result.output.split())
    if published:
        assert "Not Published" not in result.output
    manager.__aexit__.assert_awaited_once()
