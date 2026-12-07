"""Tests for offline static type CSV exports."""

import csv
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest
from pfmsoft.eve_sd.errors import DatasetNotFoundError
from typer.testing import CliRunner

from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.esd.eve_sde_msgspec.models import (
    CategoriesRecord,
    GroupsRecord,
    Localized,
    MetaGroupsRecord,
    TypesRecord,
)
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup
from pfmsoft.eve_argus.static.snapshot import StaticSnapshot

RELEASE = "20260102T000000Z"


@pytest.fixture
def snapshot(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Provide linked validated records and derived relationships."""
    snapshot = Mock(spec=StaticSnapshot)
    snapshot.release_id = RELEASE
    snapshot.market_groups.return_value = {
        11: DerivedMarketGroup(
            path_ids=(10, 11), path_names=("Ships", "Frigates"), type_ids=(11, 13)
        )
    }
    dataset: dict[str, list[tuple[int, object]]] = {
        "types": [
            (
                11,
                TypesRecord(
                    typeID=11,
                    groupID=5,
                    name=Localized(en="Linked type"),
                    description=Localized(en='Quoted, "description"\nwith café'),
                    marketGroupID=11,
                    metaGroupID=2,
                    portionSize=1,
                    published=True,
                    isDynamicType=False,
                    isRepackable=True,
                ),
            ),
            (
                12,
                TypesRecord(
                    typeID=12,
                    groupID=5,
                    name=Localized(en="Basic type"),
                    published=True,
                ),
            ),
            (
                13,
                TypesRecord(
                    typeID=13,
                    groupID=7,
                    name=Localized(en="Odd type"),
                    marketGroupID=11,
                    published=True,
                ),
            ),
            (
                14,
                TypesRecord(
                    typeID=14,
                    groupID=5,
                    name=Localized(en="Hidden type"),
                    published=False,
                ),
            ),
        ],
        "groups": [
            (
                5,
                GroupsRecord(
                    groupID=5,
                    categoryID=6,
                    name=Localized(en="Frigate"),
                    published=True,
                ),
            ),
            (
                7,
                GroupsRecord(
                    groupID=7,
                    categoryID=6,
                    name=Localized(en="Unpublished group"),
                    published=False,
                ),
            ),
        ],
        "categories": [
            (
                6,
                CategoriesRecord(
                    categoryID=6, name=Localized(en="Ships"), published=True
                ),
            )
        ],
        "metaGroups": [
            (2, MetaGroupsRecord(metaGroupID=2, name=Localized(en="Tech II")))
        ],
    }

    def records(
        name: str,
        *,
        converter: Callable[[dict[str, object]], object],
        published: bool | None = None,
    ) -> list[tuple[int, object]]:
        return [
            (key, record)
            for key, record in dataset[name]
            if published is None
            or (isinstance(record, TypesRecord) and record.published is published)
        ]

    snapshot.records.side_effect = records

    def open_mock(_settings: EveArgusSettings) -> nullcontext[Mock]:
        return nullcontext(snapshot)

    monkeypatch.setattr("pfmsoft.eve_argus.cli.export.types.open_snapshot", open_mock)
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
        ["export", "types", "--to", str(destination)],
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
        ["export", "types", "--to", str(destination), "--include-unpublished"],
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
    snapshot.records.side_effect = DatasetNotFoundError("missing groups")
    destination = tmp_path / "output"
    result = CliRunner().invoke(
        app,
        ["export", "types", "--to", str(destination), "--quiet"],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert "missing groups" in result.output
    assert not destination.exists()
