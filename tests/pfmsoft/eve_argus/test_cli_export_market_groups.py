"""Tests for offline market-group JSON and CSV exports."""

import csv
import json
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest
from pfmsoft.eve_sd.errors import DatasetNotFoundError
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.esd.eve_sde_msgspec.models import Localized, MarketGroupsRecord
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup
from pfmsoft.eve_argus.static.snapshot import StaticSnapshot

RELEASE = "20260102T000000Z"


@pytest.fixture
def snapshot(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Provide validated SDE records and their derived relationships."""
    snapshot = Mock(spec=StaticSnapshot)
    snapshot.release_id = RELEASE
    snapshot.records.return_value = [
        (
            4,
            MarketGroupsRecord(
                marketGroupID=4,
                description=Localized(en='A "quoted", description\nwith a newline'),
                hasTypes=False,
                name=Localized(en="Ships 2"),
            ),
        ),
        (
            9,
            MarketGroupsRecord(
                marketGroupID=9,
                description=Localized(en="Frigates"),
                hasTypes=True,
                iconID=12,
                name=Localized(en='Frigates, "café"\nsmall'),
                parentGroupID=4,
            ),
        ),
    ]
    snapshot.market_groups.return_value = {
        4: DerivedMarketGroup(path_ids=(4,), path_names=("Ships 2",), type_ids=()),
        9: DerivedMarketGroup(
            path_ids=(4, 9),
            path_names=("Ships 2", 'Frigates, "café"\nsmall'),
            type_ids=(587, 588),
        ),
    }

    def open_mock(_settings: EveArgusSettings) -> nullcontext[Mock]:
        return nullcontext(snapshot)

    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.export.market_groups.open_snapshot", open_mock
    )
    return snapshot


@pytest.fixture
def settings(snapshot: Mock) -> EveArgusSettings:
    """Use the mocked snapshot without network or database access."""
    return Mock(spec=EveArgusSettings)


def test_exports_complete_dataset_in_both_formats(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Keep IDs, scalars, Unicode and containers intact through both formats."""
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--to", str(destination)],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    assert {path.name for path in destination.iterdir()} == {
        f"market-groups-release-{RELEASE}.json",
        f"market-groups-release-{RELEASE}.csv",
    }
    dataset = json.loads(
        (destination / f"market-groups-release-{RELEASE}.json").read_text("utf-8")
    )
    assert list(dataset) == ["4", "9"]
    assert dataset["4"] == {
        "market_group_id": 4,
        "description": 'A "quoted", description\nwith a newline',
        "has_types": False,
        "icon_id": None,
        "int_path": [4],
        "name": "Ships 2",
        "parent_group_id": None,
        "str_path": ["Ships 2"],
        "types": [],
    }
    with (destination / f"market-groups-release-{RELEASE}.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == list(dataset["4"])
        rows = list(reader)
    assert [row["market_group_id"] for row in rows] == ["4", "9"]
    for row in rows:
        record = dataset[row["market_group_id"]]
        for field in ("int_path", "types"):
            assert json.loads(row[field]) == record[field]
        assert row["str_path"] == "/".join(record["str_path"])
        for field in ("description", "name"):
            assert row[field] == record[field]
        for field in ("icon_id", "parent_group_id"):
            assert row[field] == ("" if record[field] is None else str(record[field]))
        assert row["has_types"] == str(record["has_types"])


def test_csv_is_sorted_by_rendered_string_path(
    settings: EveArgusSettings, snapshot: Mock, tmp_path: Path
) -> None:
    """Sort CSV by its displayed path while retaining JSON's ID ordering."""
    snapshot.market_groups.return_value = {
        4: DerivedMarketGroup(path_ids=(4,), path_names=("Zulu",), type_ids=()),
        9: DerivedMarketGroup(
            path_ids=(4, 9), path_names=("Alpha", "Frigates"), type_ids=(587, 588)
        ),
    }
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--to", str(destination)],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    with (destination / f"market-groups-release-{RELEASE}.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        rows = list(csv.DictReader(stream))
    assert [row["market_group_id"] for row in rows] == ["9", "4"]
    assert [row["str_path"] for row in rows] == ["Alpha/Frigates", "Zulu"]
    dataset = json.loads(
        (destination / f"market-groups-release-{RELEASE}.json").read_text("utf-8")
    )
    assert list(dataset) == ["4", "9"]


def test_quiet_export(settings: EveArgusSettings, tmp_path: Path) -> None:
    """Suppress successful output without changing the selected release."""
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--to", str(destination), "--quiet"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    assert result.output == ""
    dataset = json.loads(
        (destination / f"market-groups-release-{RELEASE}.json").read_text()
    )
    assert dataset["4"]["name"] == "Ships 2"


def test_mismatched_groups_are_reported(
    settings: EveArgusSettings, snapshot: Mock, tmp_path: Path
) -> None:
    """Reject an incomplete cache even when it has the current release ID."""
    snapshot.market_groups.return_value.pop(4)
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--to", str(destination)],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert RELEASE in result.stderr
    assert not destination.exists()


@pytest.mark.parametrize(
    "filename",
    [f"market-groups-release-{RELEASE}.json", f"market-groups-release-{RELEASE}.csv"],
)
def test_existing_output_requires_overwrite(
    settings: EveArgusSettings, tmp_path: Path, filename: str
) -> None:
    """Preflight both filenames before replacing or creating either output."""
    destination = tmp_path / "output"
    destination.mkdir()
    existing = destination / filename
    existing.write_text("keep me")
    args = ["export", "market-groups", "--to", str(destination)]
    result = CliRunner().invoke(app, args, obj={SETTINGS_KEY: settings})
    assert result.exit_code == 1
    assert "--overwrite" in result.output
    assert existing.read_text() == "keep me"
    assert list(destination.iterdir()) == [existing]
    result = CliRunner().invoke(
        app, [*args, "--overwrite"], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 0, result.output
    assert existing.read_text() != "keep me"


def test_empty_dataset_retains_headers(
    settings: EveArgusSettings, snapshot: Mock, tmp_path: Path
) -> None:
    """An existing empty dataset exports an empty object and header-only CSV."""
    snapshot.records.return_value = []
    snapshot.market_groups.return_value = {}
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--to", str(destination)],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    assert (
        json.loads((destination / f"market-groups-release-{RELEASE}.json").read_text())
        == {}
    )
    with (destination / f"market-groups-release-{RELEASE}.csv").open(
        newline=""
    ) as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == [
            "market_group_id",
            "description",
            "has_types",
            "icon_id",
            "int_path",
            "name",
            "parent_group_id",
            "str_path",
            "types",
        ]
        assert list(reader) == []


@pytest.mark.parametrize(
    "failure",
    ["dataset", "destination"],
)
def test_errors_are_visible_without_outputs(
    settings: EveArgusSettings, snapshot: Mock, tmp_path: Path, failure: str
) -> None:
    """Invalid source and output paths fail explicitly even with quiet enabled."""
    destination = tmp_path / "output"
    match failure:
        case "dataset":
            snapshot.records.side_effect = DatasetNotFoundError("missing marketGroups")
        case "destination":
            destination.write_text("not a directory")
        case _:
            pytest.fail(f"Unhandled failure case: {failure}")
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--to", str(destination), "--quiet"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Error:" in result.output
    assert not destination.is_dir()


@pytest.mark.parametrize(
    "filename",
    [f"market-groups-release-{RELEASE}.json", f"market-groups-release-{RELEASE}.csv"],
)
def test_overwrite_rejects_output_directory(
    settings: EveArgusSettings, tmp_path: Path, filename: str
) -> None:
    """Overwrite permission never replaces a directory or writes its sibling."""
    destination = tmp_path / "output"
    existing = destination / filename
    existing.mkdir(parents=True)
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--to", str(destination), "--overwrite"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Error:" in result.output
    assert list(destination.iterdir()) == [existing]


def test_filesystem_failure_is_reported(
    settings: EveArgusSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Filesystem failures return an error rather than claiming a successful export."""
    destination = tmp_path / "output"
    monkeypatch.setattr(
        Path, "mkdir", Mock(side_effect=PermissionError("Export is not writable"))
    )
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--to", str(destination), "--quiet"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Export is not writable" in result.output
    assert not destination.exists()
