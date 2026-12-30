"""Tests for offline market-group JSON and CSV exports."""

import csv
import json
import sqlite3
from collections.abc import Callable, Generator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest
from pfmsoft.eve_sd.errors import DatasetNotFoundError
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.eve_sde_msgspec.models import Localized, MarketGroupsRecord
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup
from pfmsoft.eve_argus.static.importer import import_release
from pfmsoft.eve_argus.static.metadata import supported_schemas
from pfmsoft.eve_argus.static.models import LANGUAGES
from pfmsoft.eve_argus.static.read_snapshot import open_static_snapshot
from pfmsoft.eve_argus.static.snapshot import StaticSnapshot
from pfmsoft.eve_argus.static.source import SdeReleaseSource

RELEASE = "20260102T000000Z"


@pytest.fixture
def argus_settings(tmp_path: Path) -> EveArgusSettings:
    """Import a controlled source into isolated Argus-owned release storage."""
    settings = get_settings(tmp_path)
    source = Mock(spec=SdeReleaseSource)
    source.release_id = RELEASE
    source.build_number = 5
    source.tenant = "tranquility"
    source.schema.side_effect = supported_schemas().__getitem__
    source.records.side_effect = {
        "marketGroups": [
            {
                "marketGroupID": 4,
                "hasTypes": False,
                "name": {"en": "Ships", "de": "Schiffe"},
            },
            {
                "marketGroupID": 9,
                "parentGroupID": 4,
                "hasTypes": True,
                "name": {"en": 'Frigates, "café"', "de": "Fregatten"},
                "description": {"en": "Description"},
            },
        ],
        "types": [
            {
                "typeID": 587,
                "groupID": 1,
                "marketGroupID": 9,
                "published": True,
                "name": {"en": "A"},
            },
            {
                "typeID": 588,
                "groupID": 1,
                "marketGroupID": 9,
                "published": False,
                "name": {"en": "B"},
            },
            {"typeID": 589, "groupID": 1, "published": True, "name": {"en": "C"}},
        ],
        "groups": [
            {"groupID": 1, "categoryID": 1, "name": dict.fromkeys(LANGUAGES, "Group")}
        ],
        "categories": [
            {
                "categoryID": 1,
                "published": True,
                "name": dict.fromkeys(LANGUAGES, "Category"),
            }
        ],
        "metaGroups": [],
        "mapRegions": [],
        "mapSolarSystems": [],
        "industryActivities": [],
        "typeMaterials": [],
        "blueprints": [],
    }.__getitem__
    import_release(settings, source=source)
    return settings


def test_argus_export_preserves_shape_and_localizes_paths(
    argus_settings: EveArgusSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read only Argus storage and retain the established JSON/CSV contracts."""
    legacy = Mock(side_effect=AssertionError("Legacy source must not be opened"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        [
            "export",
            "market-groups",
            "--argus-static",
            "--language",
            "de",
            "--to",
            str(destination),
            "--quiet",
        ],
        obj={SETTINGS_KEY: argus_settings},
    )
    assert result.exit_code == 0, result.output
    assert result.output == ""
    legacy.assert_not_called()
    dataset = json.loads(
        (destination / f"market-groups-release-{RELEASE}.json").read_text("utf-8")
    )
    assert dataset["4"]["name"] == "Schiffe"
    assert dataset["4"]["description"] == "NOT_DEFINED"
    assert dataset["4"]["types"] == []
    assert dataset["9"]["str_path"] == ["Schiffe", "Fregatten"]
    assert dataset["9"]["int_path"] == [4, 9]
    assert dataset["9"]["description"] == "Description"
    assert dataset["9"]["types"] == [587]
    with (destination / f"market-groups-release-{RELEASE}.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        rows = list(csv.DictReader(stream))
    assert rows[1]["str_path"] == "Schiffe/Fregatten"
    assert json.loads(rows[1]["types"]) == [587]
    assert not argus_settings.argus_dynamic_database.exists()
    assert (
        not argus_settings.eve_link_settings.eve_sd_settings.sde_database_file.exists()
    )


def test_argus_market_group_queries_include_descendants(
    argus_settings: EveArgusSettings,
) -> None:
    """Return published direct/descendant memberships, not unpublished or ungrouped IDs."""
    with open_static_snapshot(argus_settings) as snapshot:
        assert snapshot.market_group_path(9, language="de") == (
            (4, 9),
            ("Schiffe", "Fregatten"),
        )
        assert snapshot.market_group_type_ids(4) == set()
        assert snapshot.market_group_type_ids(4, descendants=True) == {587}
        assert snapshot.market_group_type_ids(9) == {587}
        assert snapshot.published_type_ids() == {587, 589}
        with pytest.raises(LookupError, match="999"):
            snapshot.market_group_path(999)
        with pytest.raises(LookupError, match="999"):
            snapshot.market_group_type_ids(999)


def test_native_market_group_export_without_legacy_imports(
    argus_settings: EveArgusSettings,
    tmp_path: Path,
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Run the native export through the CLI without legacy imports."""
    run_without_legacy_static(
        """
import json
import sys
from pathlib import Path

from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings

destination = Path(sys.argv[1]) / "isolated"
result = CliRunner().invoke(
    app,
    ["export", "market-groups", "--argus-static", "--language", "de",
     "--to", str(destination), "--quiet"],
    obj={SETTINGS_KEY: get_settings(Path(sys.argv[1]))},
)
assert result.exit_code == 0, (result.output, result.exception)
dataset = json.loads(
    (destination / "market-groups-release-20260102T000000Z.json").read_text("utf-8")
)
assert dataset["9"]["str_path"] == ["Schiffe", "Fregatten"]
assert dataset["9"]["types"] == [587]
""",
        str(tmp_path),
    )


def test_argus_export_reads_paths_in_one_batch(
    argus_settings: EveArgusSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Export multiple groups with a single localized path query."""
    statements: list[str] = []
    with open_static_snapshot(argus_settings) as snapshot:
        snapshot._connection.set_trace_callback(statements.append)
        monkeypatch.setattr(
            "pfmsoft.eve_argus.cli.export.market_groups.open_static_snapshot",
            lambda settings: nullcontext(snapshot),
        )
        result = CliRunner().invoke(
            app,
            [
                "export",
                "market-groups",
                "--argus-static",
                "--language",
                "de",
                "--to",
                str(tmp_path / "batch"),
            ],
            obj={SETTINGS_KEY: argus_settings},
        )
        assert result.exit_code == 0, result.output
    queries = [
        statement
        for statement in statements
        if "FROM market_group_paths p LEFT JOIN market_group_translations l"
        in statement
    ]
    assert len(queries) == 1
    membership_queries = [
        statement
        for statement in statements
        if "FROM types" in statement
        and "market_group_id" in statement
        and "published=1" in statement
    ]
    assert len(membership_queries) == 1


def test_argus_export_does_not_fall_back_when_catalog_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never query Eve-SD or create output after selecting unavailable Argus storage."""
    settings = get_settings(tmp_path)
    legacy = Mock(side_effect=AssertionError("No legacy fallback"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--argus-static", "--to", str(destination)],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Static catalog" in result.stderr
    assert not destination.exists()
    legacy.assert_not_called()


def test_argus_export_uses_selected_language_for_memberships(
    argus_settings: EveArgusSettings, tmp_path: Path
) -> None:
    """A missing default translation does not invalidate a valid override."""
    with open_static_snapshot(argus_settings) as snapshot:
        database = snapshot.database
    database.chmod(0o644)
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM market_group_translations WHERE language='en'")
    database.chmod(0o444)
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        [
            "export",
            "market-groups",
            "--argus-static",
            "--language",
            "de",
            "--to",
            str(destination),
        ],
        obj={SETTINGS_KEY: argus_settings},
    )
    assert result.exit_code == 0, result.output
    data = json.loads(
        (destination / f"market-groups-release-{RELEASE}.json").read_text("utf-8")
    )
    assert data["9"]["name"] == "Fregatten"
    assert data["9"]["types"] == [587]


def test_argus_export_rejects_references_when_groups_are_missing(
    argus_settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Do not silently export an empty dataset with dangling published types."""
    with open_static_snapshot(argus_settings) as snapshot:
        database = snapshot.database
    database.chmod(0o644)
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM market_groups")
    database.chmod(0o444)
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "market-groups", "--argus-static", "--to", str(destination)],
        obj={SETTINGS_KEY: argus_settings},
    )
    assert result.exit_code == 1
    assert "587" in result.stderr
    assert not list(destination.glob("*"))


def test_language_option_requires_argus_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Do not accept a language override that the legacy source cannot honor."""
    snapshot = Mock()
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", snapshot)
    result = CliRunner().invoke(
        app,
        [
            "export",
            "market-groups",
            "--legacy-static",
            "--language",
            "de",
            "--to",
            str(tmp_path / "output"),
        ],
        obj={SETTINGS_KEY: get_settings(tmp_path)},
    )
    assert result.exit_code == 1
    assert "--language is not supported with --legacy-static" in result.stderr
    snapshot.assert_not_called()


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

    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", open_mock)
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
        ["export", "market-groups", "--legacy-static", "--to", str(destination)],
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


def test_legacy_group_export_reads_under_snapshot_lock(
    settings: EveArgusSettings, snapshot: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Copy the group data while the legacy release is pinned."""
    from pfmsoft.eve_argus.cli.export._market_group_data import legacy_market_groups

    locked = False
    records = snapshot.records.return_value
    groups = snapshot.market_groups.return_value

    def read_records(*args: object, **kwargs: object) -> object:
        assert locked
        return records

    def read_groups() -> object:
        assert locked
        return groups

    snapshot.records.side_effect = read_records
    snapshot.market_groups.side_effect = read_groups

    @contextmanager
    def open_legacy(_settings: EveArgusSettings) -> Generator[Mock]:
        nonlocal locked
        locked = True
        try:
            yield snapshot
        finally:
            locked = False

    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", open_legacy)
    release_id, dataset = legacy_market_groups(settings)
    assert not locked
    assert release_id == RELEASE
    assert dataset[9].str_path == ("Ships 2", 'Frigates, "café"\nsmall')
    assert dataset[9].types == (587, 588)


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
        ["export", "market-groups", "--legacy-static", "--to", str(destination)],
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
        [
            "export",
            "market-groups",
            "--legacy-static",
            "--to",
            str(destination),
            "--quiet",
        ],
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
        ["export", "market-groups", "--legacy-static", "--to", str(destination)],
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
    args = ["export", "market-groups", "--legacy-static", "--to", str(destination)]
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
        ["export", "market-groups", "--legacy-static", "--to", str(destination)],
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
        [
            "export",
            "market-groups",
            "--legacy-static",
            "--to",
            str(destination),
            "--quiet",
        ],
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
        [
            "export",
            "market-groups",
            "--legacy-static",
            "--to",
            str(destination),
            "--overwrite",
        ],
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
        [
            "export",
            "market-groups",
            "--legacy-static",
            "--to",
            str(destination),
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "Export is not writable" in result.output
    assert not destination.exists()
