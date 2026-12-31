"""Tests for offline static type CSV exports."""

import csv
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
from pfmsoft.eve_argus.static.importer import import_release
from pfmsoft.eve_argus.static.metadata import supported_schemas
from pfmsoft.eve_argus.static.models import (
    CategoryRecord,
    GroupRecord,
    MarketGroupRecord,
    MetaGroupRecord,
    TypeRecord,
)
from pfmsoft.eve_argus.static.read_snapshot import open_static_snapshot
from pfmsoft.eve_argus.static.release_source import ReleaseSource

RELEASE = "20260102T000000Z"


@pytest.fixture
def argus_settings(tmp_path: Path) -> EveArgusSettings:
    """Prepare a linked Argus generation without accessing external storage."""
    settings = get_settings(tmp_path)
    source = Mock(spec=ReleaseSource)
    source.release_id = RELEASE
    source.build_number = 5
    source.tenant = "tranquility"
    source.schema.side_effect = supported_schemas().__getitem__
    source.records.side_effect = {
        "categories": [
            {
                "categoryID": 6,
                "name": {"en": "Ships", "de": "Schiffe"},
                "published": False,
            }
        ],
        "groups": [
            {"groupID": 5, "categoryID": 6, "name": {"en": "Frigate", "de": "Fregatte"}}
        ],
        "metaGroups": [
            {"metaGroupID": 2, "name": {"en": "Tech II", "de": "Technik II"}}
        ],
        "marketGroups": [
            {
                "marketGroupID": 10,
                "hasTypes": False,
                "name": {"en": "Ships", "de": "Schiffe"},
            },
            {
                "marketGroupID": 11,
                "parentGroupID": 10,
                "hasTypes": True,
                "name": {"en": "Frigates", "de": "Fregatten"},
            },
        ],
        "types": [
            {
                "typeID": 11,
                "groupID": 5,
                "name": {"en": "Linked", "de": "Verbunden"},
                "description": {"en": 'Quoted, "description"\nwith café'},
                "marketGroupID": 11,
                "metaGroupID": 2,
                "portionSize": 1,
                "published": True,
                "isDynamicType": False,
                "isRepackable": True,
                "basePrice": 1.5,
                "capacity": 2.5,
                "factionID": 3,
                "graphicID": 4,
                "iconID": 7,
                "mass": 8.5,
                "metaLevel": 9,
                "packagedVolume": 10.5,
                "raceID": 12,
                "radius": 13.5,
                "shipTreeGroupID": 14,
                "soundID": 15,
                "techLevel": 16,
                "variationParentTypeID": 17,
                "volume": 18.5,
            },
            {"typeID": 12, "groupID": 5, "name": {"en": "Hidden"}, "published": False},
            {"typeID": 13, "groupID": 5, "name": {"en": "Unknown"}},
        ],
        "mapRegions": [],
        "mapSolarSystems": [],
        "industryActivities": [],
        "typeMaterials": [],
        "blueprints": [],
    }.__getitem__
    import_release(settings, source=source)
    return settings


def test_argus_types_export_localizes_and_preserves_contract(
    argus_settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Keep the CSV shape and language behavior without opening the legacy source."""
    destination = tmp_path / "output"
    args = [
        "export",
        "types",
        "--language",
        "de",
        "--to",
        str(destination),
    ]
    result = CliRunner().invoke(
        app, [*args, "--quiet"], obj={SETTINGS_KEY: argus_settings}
    )
    assert result.exit_code == 0, result.output
    assert result.output == ""
    output = destination / f"types-release-{RELEASE}.csv"
    with output.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames is not None
        assert reader.fieldnames[0] == "typeID"
        assert reader.fieldnames[-2:] == ["market_group_path", "description"]
        rows = list(reader)
    assert [row["typeID"] for row in rows] == ["11"]
    assert rows[0] == {
        "typeID": "11",
        "basePrice": "1.5",
        "capacity": "2.5",
        "factionID": "3",
        "graphicID": "4",
        "groupID": "5",
        "group_name": "Fregatte",
        "categoryID": "6",
        "category_name": "Schiffe",
        "iconID": "7",
        "isDynamicType": "False",
        "isRepackable": "True",
        "marketGroupID": "11",
        "market_group_name": "Fregatten",
        "mass": "8.5",
        "metaGroupID": "2",
        "meta_group_name": "Technik II",
        "metaLevel": "9",
        "name": "Verbunden",
        "packagedVolume": "10.5",
        "portionSize": "1",
        "published": "True",
        "raceID": "12",
        "radius": "13.5",
        "shipTreeGroupID": "14",
        "soundID": "15",
        "techLevel": "16",
        "variationParentTypeID": "17",
        "volume": "18.5",
        "market_group_path": "Schiffe/Fregatten",
        "description": 'Quoted, "description"\nwith café',
    }
    refused = CliRunner().invoke(app, args, obj={SETTINGS_KEY: argus_settings})
    assert refused.exit_code == 1
    assert "--overwrite" in refused.output
    replaced = CliRunner().invoke(
        app,
        [*args, "--overwrite", "--include-unpublished", "--quiet"],
        obj={SETTINGS_KEY: argus_settings},
    )
    assert replaced.exit_code == 0, replaced.output
    assert replaced.output == ""
    with output.open(encoding="utf-8", newline="") as stream:
        assert [row["typeID"] for row in csv.DictReader(stream)] == ["11", "12", "13"]


def test_argus_types_uses_captured_application_language(
    argus_settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Use the application language when no override is given."""
    destination = tmp_path / "captured"
    result = CliRunner().invoke(
        app,
        ["export", "types", "--to", str(destination)],
        obj={SETTINGS_KEY: replace(argus_settings, language="de")},
    )
    assert result.exit_code == 0, result.output
    with (destination / f"types-release-{RELEASE}.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        assert next(csv.DictReader(stream))["name"] == "Verbunden"


def test_native_types_export_without_legacy_imports(
    argus_settings: EveArgusSettings,
    tmp_path: Path,
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Run the native export through the CLI without legacy imports."""
    run_without_legacy_static(
        """
import csv
import sys
from pathlib import Path

from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.settings import SETTINGS_KEY, get_settings

destination = Path(sys.argv[1]) / "isolated"
result = CliRunner().invoke(
    app,
    ["export", "types", "--language", "de", "--to", str(destination), "--quiet"],
    obj={SETTINGS_KEY: get_settings(Path(sys.argv[1]))},
)
assert result.exit_code == 0, (result.output, result.exception)
with (destination / "types-release-20260102T000000Z.csv").open(
    encoding="utf-8", newline=""
) as stream:
    rows = list(csv.DictReader(stream))
assert len(rows) == 1
assert rows[0]["name"] == "Verbunden"
assert rows[0]["market_group_path"] == "Schiffe/Fregatten"
""",
        str(tmp_path),
    )


def test_argus_types_export_reads_paths_in_one_batch(
    argus_settings: EveArgusSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resolve multiple types' market paths with one localized query."""
    statements: list[str] = []
    with open_static_snapshot(argus_settings) as snapshot:
        original = snapshot.types()[11]
        types = {
            11: original,
            14: replace(original, type_id=14, market_group_id=10),
        }
        monkeypatch.setattr(
            type(snapshot), "types", lambda self, *, published, language: types
        )
        snapshot._connection.set_trace_callback(statements.append)
        monkeypatch.setattr(
            "pfmsoft.eve_argus.cli.export.types.open_static_snapshot",
            lambda settings: nullcontext(snapshot),
        )
        destination = tmp_path / "batch"
        result = CliRunner().invoke(
            app,
            [
                "export",
                "types",
                "--language",
                "de",
                "--to",
                str(destination),
            ],
            obj={SETTINGS_KEY: argus_settings},
        )
        assert result.exit_code == 0, result.output
    with (destination / f"types-release-{RELEASE}.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        assert [row["market_group_path"] for row in csv.DictReader(stream)] == [
            "Schiffe/Fregatten",
            "Schiffe",
        ]
    queries = [
        statement
        for statement in statements
        if "FROM market_group_paths p LEFT JOIN market_group_translations l"
        in statement
    ]
    assert len(queries) == 1


def test_argus_types_never_falls_back_on_missing_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing static catalog produces an error without creating output."""
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "types", "--to", str(destination), "--quiet"],
        obj={SETTINGS_KEY: get_settings(tmp_path)},
    )
    assert result.exit_code == 1
    assert "Static catalog" in result.output
    assert not destination.exists()


def test_argus_types_missing_dataset_does_not_fall_back(
    argus_settings: EveArgusSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report a retained generation that predates the new datasets."""
    old = Mock()
    old.release_id = RELEASE
    old.types.return_value = {}
    old.groups.side_effect = LookupError("groups unavailable in generation old")
    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.export.types.open_static_snapshot",
        lambda settings: nullcontext(old),
    )
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "types", "--to", str(destination)],
        obj={SETTINGS_KEY: argus_settings},
    )
    assert result.exit_code == 1
    assert "groups unavailable in generation old" in result.output
    assert not destination.exists()


@pytest.fixture
def snapshot(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Provide native linked records and market-group paths."""
    snapshot = Mock()
    snapshot.release_id = RELEASE
    types = {
        11: TypeRecord(
            type_id=11,
            group_id=5,
            name="Linked type",
            description='Quoted, "description"\nwith café',
            market_group_id=11,
            meta_group_id=2,
            portion_size=1,
            published=True,
            is_dynamic_type=False,
            is_repackable=True,
        ),
        12: TypeRecord(type_id=12, group_id=5, name="Basic type", published=True),
        13: TypeRecord(
            type_id=13, group_id=7, name="Odd type", market_group_id=11, published=True
        ),
        14: TypeRecord(type_id=14, group_id=5, name="Hidden type", published=False),
    }
    groups = {
        5: GroupRecord(group_id=5, category_id=6, name="Frigate", published=True),
        7: GroupRecord(
            group_id=7, category_id=6, name="Unpublished group", published=False
        ),
    }
    snapshot.types.side_effect = lambda *, published, language: {
        type_id: record
        for type_id, record in types.items()
        if published is None or record.published is published
    }
    snapshot.groups.return_value = groups
    snapshot.categories.return_value = {
        6: CategoryRecord(category_id=6, name="Ships", published=True)
    }
    snapshot.meta_groups.return_value = {
        2: MetaGroupRecord(meta_group_id=2, name="Tech II")
    }
    snapshot.market_groups.return_value = {
        11: MarketGroupRecord(
            market_group_id=11,
            description=None,
            has_types=True,
            icon_id=None,
            name="Frigates",
            parent_group_id=10,
        )
    }
    snapshot.market_group_paths.return_value = {11: ((10, 11), ("Ships", "Frigates"))}

    def open_mock(_settings: EveArgusSettings) -> nullcontext[Mock]:
        return nullcontext(snapshot)

    monkeypatch.setattr(
        "pfmsoft.eve_argus.cli.export.types.open_static_snapshot", open_mock
    )
    return snapshot


@pytest.fixture
def settings(snapshot: Mock) -> EveArgusSettings:
    """Use the mocked snapshot without network or database access."""
    return Mock(spec=EveArgusSettings)


def test_exports_type_fields_and_linked_names(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Export linked names, a market-group path, and description as the final field."""
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        [
            "export",
            "types",
            "--to",
            str(destination),
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    output_path = destination / f"types-release-{RELEASE}.csv"
    with output_path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == [
            "typeID",
            "basePrice",
            "capacity",
            "factionID",
            "graphicID",
            "groupID",
            "group_name",
            "categoryID",
            "category_name",
            "iconID",
            "isDynamicType",
            "isRepackable",
            "marketGroupID",
            "market_group_name",
            "mass",
            "metaGroupID",
            "meta_group_name",
            "metaLevel",
            "name",
            "packagedVolume",
            "portionSize",
            "published",
            "raceID",
            "radius",
            "shipTreeGroupID",
            "soundID",
            "techLevel",
            "variationParentTypeID",
            "volume",
            "market_group_path",
            "description",
        ]
        rows = list(reader)

    assert [row["typeID"] for row in rows] == ["11", "12", "13"]
    assert rows[0] == {
        "typeID": "11",
        "basePrice": "",
        "capacity": "",
        "factionID": "",
        "graphicID": "",
        "groupID": "5",
        "group_name": "Frigate",
        "categoryID": "6",
        "category_name": "Ships",
        "iconID": "",
        "isDynamicType": "False",
        "isRepackable": "True",
        "marketGroupID": "11",
        "market_group_name": "Frigates",
        "mass": "",
        "metaGroupID": "2",
        "meta_group_name": "Tech II",
        "metaLevel": "",
        "name": "Linked type",
        "packagedVolume": "",
        "portionSize": "1",
        "published": "True",
        "raceID": "",
        "radius": "",
        "shipTreeGroupID": "",
        "soundID": "",
        "techLevel": "",
        "variationParentTypeID": "",
        "volume": "",
        "market_group_path": "Ships/Frigates",
        "description": 'Quoted, "description"\nwith café',
    }
    assert rows[1]["market_group_name"] == ""
    assert rows[1]["market_group_path"] == ""
    assert rows[1]["meta_group_name"] == ""
    assert rows[2]["group_name"] == "Unpublished group"
    assert rows[2]["category_name"] == "Ships"


def test_include_unpublished(settings: EveArgusSettings, tmp_path: Path) -> None:
    """Include unpublished types on request using the current release filename."""
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        [
            "export",
            "types",
            "--to",
            str(destination),
            "--include-unpublished",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, result.output
    assert {path.name for path in destination.iterdir()} == {
        f"types-release-{RELEASE}.csv"
    }
    with (destination / f"types-release-{RELEASE}.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        rows = list(csv.DictReader(stream))
    assert [row["typeID"] for row in rows] == ["11", "12", "13", "14"]


def test_requires_overwrite_and_quiet_mode(
    settings: EveArgusSettings, tmp_path: Path
) -> None:
    """Protect existing release-specific output unless overwrite is enabled."""
    destination = tmp_path / "output"
    destination.mkdir()
    output_path = destination / f"types-release-{RELEASE}.csv"
    output_path.write_text("preserve", encoding="utf-8")
    args = ["export", "types", "--to", str(destination)]
    result = CliRunner().invoke(app, args, obj={SETTINGS_KEY: settings})
    assert result.exit_code == 1
    assert "--overwrite" in result.output
    assert output_path.read_text(encoding="utf-8") == "preserve"

    result = CliRunner().invoke(
        app, [*args, "--overwrite", "--quiet"], obj={SETTINGS_KEY: settings}
    )
    assert result.exit_code == 0, result.output
    assert result.output == ""
    assert output_path.read_text(encoding="utf-8") != "preserve"


def test_missing_dataset_is_reported(
    settings: EveArgusSettings, snapshot: Mock, tmp_path: Path
) -> None:
    """Report a missing dataset without writing output."""
    snapshot.groups.side_effect = LookupError("missing groups")
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "types", "--to", str(destination), "--quiet"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "missing groups" in result.output
    assert not destination.exists()


@pytest.mark.parametrize("option", ["--legacy-static", "--argus-static"])
def test_removed_static_selection_options_are_rejected(
    tmp_path: Path, option: str
) -> None:
    """Types export always reads the native static catalog."""
    result = CliRunner().invoke(
        app,
        ["export", "types", option, "--to", str(tmp_path / "output")],
        obj={SETTINGS_KEY: get_settings(tmp_path)},
    )

    assert result.exit_code == 2
    assert "No such option" in result.output
