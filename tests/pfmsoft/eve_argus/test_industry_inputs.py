"""Verify industry input selection against synthetic stored snapshots."""

import csv
import hashlib
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from unittest.mock import Mock

import msgspec
import pytest
from typer.testing import CliRunner

from pfmsoft.eve_argus.application._industry_inputs import read_inputs
from pfmsoft.eve_argus.cli import app
from pfmsoft.eve_argus.dynamic import read as dynamic_read
from pfmsoft.eve_argus.dynamic.models import MarketsPricesResponse
from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings, get_settings
from tests.pfmsoft.eve_argus.reports.conftest import make_report_sde as make_report_sde

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 1, 12, tzinfo=UTC)
Dataset = tuple[str, list[dict[str, object]]]


def test_legacy_type_conversion_preserves_optional_fields() -> None:
    """Keep the full source record, including false and zero values."""
    from pfmsoft.eve_argus.application._legacy_types import legacy_type
    from pfmsoft.eve_argus.eve_sde_msgspec.models import Localized, TypesRecord
    from pfmsoft.eve_argus.static import TypeRecord

    source = TypesRecord(
        typeID=34,
        groupID=1,
        name=Localized(en="Mineral"),
        description=Localized(en="Description"),
        basePrice=0,
        capacity=2.5,
        factionID=3,
        graphicID=4,
        iconID=5,
        isDynamicType=False,
        isRepackable=True,
        marketGroupID=6,
        mass=7.5,
        metaGroupID=8,
        metaLevel=0,
        packagedVolume=9.5,
        portionSize=10,
        published=False,
        raceID=11,
        radius=12.5,
        shipTreeGroupID=13,
        soundID=14,
        techLevel=15,
        variationParentTypeID=16,
        volume=17.5,
    )
    assert legacy_type(source) == TypeRecord(
        type_id=34,
        group_id=1,
        name="Mineral",
        description="Description",
        base_price=0,
        capacity=2.5,
        faction_id=3,
        graphic_id=4,
        icon_id=5,
        is_dynamic_type=False,
        is_repackable=True,
        market_group_id=6,
        mass=7.5,
        meta_group_id=8,
        meta_level=0,
        packaged_volume=9.5,
        portion_size=10,
        published=False,
        race_id=11,
        radius=12.5,
        ship_tree_group_id=13,
        sound_id=14,
        tech_level=15,
        variation_parent_type_id=16,
        volume=17.5,
    )
    assert legacy_type(
        TypesRecord(typeID=34, groupID=1, name=Localized(en="Mineral"))
    ) == (TypeRecord(type_id=34, group_id=1, name="Mineral"))


def test_legacy_types_read_and_convert_snapshot_records() -> None:
    """Convert all snapshot types to records keyed by their type IDs."""
    from pfmsoft.eve_argus.application._legacy_types import legacy_types
    from pfmsoft.eve_argus.eve_sde_msgspec import converters
    from pfmsoft.eve_argus.eve_sde_msgspec.models import Localized, TypesRecord
    from pfmsoft.eve_argus.static import TypeRecord
    from pfmsoft.eve_argus.static.snapshot import StaticSnapshot

    snapshot = Mock(spec=StaticSnapshot)
    snapshot.records.return_value = [
        (34, TypesRecord(typeID=34, groupID=1, name=Localized(en="Mineral"))),
        (
            35,
            TypesRecord(
                typeID=35, groupID=1, name=Localized(en="Hidden"), published=False
            ),
        ),
    ]
    assert legacy_types(snapshot) == {
        34: TypeRecord(type_id=34, group_id=1, name="Mineral"),
        35: TypeRecord(type_id=35, group_id=1, name="Hidden", published=False),
    }
    snapshot.records.assert_called_once_with("types", converter=converters.types)


def test_legacy_types_preserve_and_validate_source_keys() -> None:
    """Corporation reports retain source keys and reject non-integer keys."""
    from pfmsoft.eve_argus.application._legacy_types import legacy_types_by_key
    from pfmsoft.eve_argus.eve_sde_msgspec.models import Localized, TypesRecord
    from pfmsoft.eve_argus.static import TypeRecord
    from pfmsoft.eve_argus.static.snapshot import StaticSnapshot

    snapshot = Mock(spec=StaticSnapshot)
    record = TypesRecord(typeID=34, groupID=1, name=Localized(en="Mineral"))
    snapshot.records.return_value = [(99, record)]
    assert legacy_types_by_key(snapshot) == {
        99: TypeRecord(type_id=34, group_id=1, name="Mineral")
    }
    snapshot.records.return_value = [("invalid", record)]
    with pytest.raises(ValueError, match="Invalid static type key 'invalid'"):
        legacy_types_by_key(snapshot)


def test_legacy_activities_preserve_and_validate_source_keys() -> None:
    """Corporation jobs retain activity keys and reject non-integer keys."""
    from pfmsoft.eve_argus.application._legacy_industry_inputs import (
        legacy_industry_activities,
    )
    from pfmsoft.eve_argus.eve_sde_msgspec.models import IndustryActivitiesRecord
    from pfmsoft.eve_argus.static import IndustryActivityRecord
    from pfmsoft.eve_argus.static.snapshot import StaticSnapshot

    snapshot = Mock(spec=StaticSnapshot)
    record = IndustryActivitiesRecord(
        activityID=1, name="Manufacturing", description="Build items"
    )
    snapshot.records.return_value = [(99, record)]
    assert legacy_industry_activities(snapshot) == {
        99: IndustryActivityRecord(
            activity_id=1, name="Manufacturing", description="Build items"
        )
    }
    snapshot.records.return_value = [("invalid", record)]
    with pytest.raises(ValueError, match="Invalid static industry activity key"):
        legacy_industry_activities(snapshot)


def test_legacy_blueprint_decoding_reports_release_on_validation_failure() -> None:
    """Convert valid raw recipes and retain release-specific validation errors."""
    from pfmsoft.eve_argus.application._legacy_industry_inputs import (
        decode_legacy_blueprint,
    )
    from pfmsoft.eve_argus.static import BlueprintRecord

    assert decode_legacy_blueprint(
        {"blueprintTypeID": 34, "maxProductionLimit": 100, "activities": {}},
        release_id="legacy-release",
    ) == BlueprintRecord(blueprint_type_id=34, max_production_limit=100, activities={})
    with pytest.raises(
        ValueError, match="Cannot validate blueprints for release legacy-release"
    ):
        decode_legacy_blueprint({"blueprintTypeID": "bad"}, release_id="legacy-release")


@pytest.mark.parametrize(
    "invalid_dataset", [None, "types", "groups", "categories", "mapSolarSystems"]
)
def test_legacy_industry_static_reads_and_validates_keys(
    invalid_dataset: str | None,
) -> None:
    """Keep legacy planner inputs together and reject inconsistent dataset keys."""
    from pfmsoft.eve_argus.application._legacy_industry_inputs import (
        read_legacy_industry_static,
    )
    from pfmsoft.eve_argus.eve_sde_msgspec import converters
    from pfmsoft.eve_argus.static.snapshot import StaticSnapshot

    snapshot = Mock(spec=StaticSnapshot)
    type_record = converters.types(
        {"typeID": 34, "groupID": 1, "name": {"en": "Material"}}
    )
    group = converters.groups({"groupID": 1, "categoryID": 7, "name": {"en": "Group"}})
    category = converters.categories(
        {"categoryID": 7, "name": {"en": "Category"}, "published": True}
    )
    system = converters.mapSolarSystems(
        {
            "solarSystemID": 999,
            "name": {"en": "System"},
            "constellationID": 1,
            "regionID": 1,
            "planetIDs": [],
            "stargateIDs": [],
            "position": {"x": 0, "y": 0, "z": 0},
            "radius": 1,
            "securityStatus": 0.1,
        }
    )
    raw_blueprint: dict[str, object] = {"blueprintTypeID": 1100}
    records: dict[str, list[tuple[int, object]]] = {
        "types": [(34, type_record)],
        "groups": [(1, group)],
        "categories": [(7, category)],
        "mapSolarSystems": [(999, system)],
        "blueprints": [(1100, raw_blueprint)],
    }
    if invalid_dataset is not None:
        _, record = records[invalid_dataset][0]
        records[invalid_dataset] = [(-1, record)]
    snapshot.records.side_effect = lambda name, **kwargs: records[name]
    snapshot.market_group_paths.return_value = {}
    if invalid_dataset is not None:
        with pytest.raises(ValueError, match="Inconsistent static .* key -1"):
            read_legacy_industry_static(snapshot)
        return
    inputs = read_legacy_industry_static(snapshot)
    assert inputs.types[34].name == "Material"
    assert inputs.groups[1].category_id == 7
    assert inputs.categories[7].name == "Category"
    assert inputs.systems == {999: "System"}
    assert inputs.raw_blueprints == [(1100, raw_blueprint)]


@dataclass
class DatabasePaths:
    """Mutable synthetic datasets and paths for a single SDE release."""

    static: Path
    dynamic: Path
    history: Path
    datasets: dict[str, Dataset]
    make_sde: Callable[[Path, dict[str, Dataset]], Path]
    created: bool = False

    def settings(self) -> EveArgusSettings:
        """Create the release on first use and return application settings."""
        if not self.created:
            self.static = self.make_sde(self.dynamic, self.datasets)
            self.created = True
        settings = Mock(spec=EveArgusSettings)
        settings.application_directory = self.dynamic.parent
        settings.eve_link_settings = get_settings(self.dynamic.parent).eve_link_settings
        settings.argus_dynamic_database = self.dynamic
        settings.market_history_database = self.history
        settings.corporation_id = 7
        return settings


def test_pi_dependency_prices_are_opt_in_and_stop_at_p1(
    paths: DatabasePaths,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read the PI recipe closure from the same snapshot, without buying P0."""
    paths.datasets["types"][1].append(
        {"typeID": 2329, "groupID": 1, "name": {"en": "Biocells"}, "published": True}
    )
    paths.datasets["blueprints"][1][0] = {
        "blueprintTypeID": 1100,
        "maxProductionLimit": 100,
        "activities": {
            "manufacturing": {
                "time": 600,
                "products": [{"typeID": 100, "quantity": 1}],
                "materials": [{"typeID": 2329, "quantity": 2}],
            },
            "copying": {"time": 60},
        },
    }
    quotes = Mock(wraps=dynamic_read.calculate_market_order_summary)
    monkeypatch.setattr(dynamic_read, "calculate_market_order_summary", quotes)
    for enabled in (False, True):
        quotes.reset_mock()
        read_inputs(
            paths.settings(),
            corporation_id=7,
            system_id=999,
            generated_at=NOW,
            product_ids=(100,),
            build_pi=enabled,
            argus_static=False,
        )
        jita_types = {
            call.kwargs["type_id"]
            for call in quotes.call_args_list
            if call.kwargs["location_id"] == 60003760
        }
        assert jita_types == ({100, 2329, 2396, 2399} if enabled else {100, 2329})


@pytest.fixture
def paths(
    tmp_path: Path, make_report_sde: Callable[[Path, dict[str, Dataset]], Path]
) -> DatabasePaths:
    """Create independent static, dynamic and history snapshots."""
    paths = DatabasePaths(
        static=tmp_path / "eve-static-db.sqlite",
        dynamic=tmp_path / "dynamic.sqlite",
        history=tmp_path / "history.sqlite",
        make_sde=make_report_sde,
        datasets={
            "marketGroups": ("marketGroupID", []),
            "categories": (
                "categoryID",
                [
                    {
                        "categoryID": 7,
                        "name": {"en": "Fixture category"},
                        "published": True,
                    }
                ],
            ),
            "groups": (
                "groupID",
                [{"groupID": 1, "categoryID": 7, "name": {"en": "Fixture group"}}],
            ),
            "types": (
                "typeID",
                [
                    {
                        "typeID": i,
                        "groupID": 1,
                        "name": {"en": name},
                        "portionSize": 1,
                        "published": True,
                    }
                    for i, name in (
                        (1, "Material"),
                        (100, "Product"),
                        (1100, "Blueprint"),
                    )
                ],
            ),
            "blueprints": (
                "blueprintTypeID",
                [
                    {
                        "blueprintTypeID": 1100,
                        "maxProductionLimit": 100,
                        "activities": {
                            "manufacturing": {
                                "time": 600,
                                "products": [{"typeID": 100, "quantity": 1}],
                                "materials": [{"typeID": 1, "quantity": 2}],
                            },
                            "copying": {"time": 60},
                        },
                    }
                ],
            ),
            "mapSolarSystems": (
                "solarSystemID",
                [
                    {
                        "solarSystemID": i,
                        "name": {"en": name},
                        "constellationID": 1,
                        "regionID": 1,
                        "planetIDs": [],
                        "stargateIDs": [],
                        "position": {"x": 0, "y": 0, "z": 0},
                        "radius": 1,
                        "securityStatus": security,
                    }
                    for i, name, security in (
                        (999, "Low security", 0.1),
                        (998, "Other", 0.8),
                    )
                ],
            ),
        },
    )
    for path, module in (
        (paths.dynamic, "dynamic"),
        (paths.history, "market_history"),
    ):
        with sqlite3.connect(path) as connection:
            schema = ROOT / "src/pfmsoft/eve_argus" / module / "table_definitions.sql"
            connection.executescript(schema.read_text(encoding="utf-8"))
    with sqlite3.connect(paths.dynamic) as db:
        for i in range(1, 8):
            db.execute(
                "INSERT INTO response_metadata(id, received_at) VALUES (?, ?)",
                (i, f"2026-01-{i:02}T00:00:00Z"),
            )
        db.executescript("""
            INSERT INTO get_markets_prices_response(response_metadata_id) VALUES (1), (2);
            INSERT INTO markets_prices(type_id, adjusted_price, response_metadata_id)
                VALUES (1, 99900, 1), (1, 200, 2);
            INSERT INTO get_industry_systems_response(response_metadata_id) VALUES (3);
            INSERT INTO system_cost_indices(system_id, copying, manufacturing, invention,
                response_metadata_id) VALUES (999, 400, 300, 200, 3),
                                             (998, 500, 900, 600, 3);
            INSERT INTO get_corporations_corporation_id_blueprints_response
                (response_metadata_id, corporation_id) VALUES (4, 7), (5, 8);
            INSERT INTO corporation_blueprints(corporation_id, item_id, type_id, location_id,
                location_flag, quantity, time_efficiency, material_efficiency, runs,
                response_metadata_id)
                VALUES (7, 1000, 1100, 1, 'Hangar', -1, 20, 10, -1, 4),
                       (8, 2000, 1100, 1, 'Hangar', -1, 0, 0, -1, 5);
            INSERT INTO get_markets_region_id_orders_response
                (response_metadata_id, region_id, received_at)
                VALUES (6, 10000002, '2026-01-06T00:00:00Z'),
                       (7, 10000002, '2026-01-07T00:00:00Z');
        """)
        for order, response, price, volume in (
            (1, 6, 99900, 100),
            (2, 7, 300, 2),
            (3, 7, 400, 98),
        ):
            db.execute(
                "INSERT INTO market_orders(response_metadata_id, region_id, duration, "
                "is_buy_order, issued, location_id, min_volume, order_id, price, range_, "
                "system_id, type_id, volume_remain, volume_total) "
                "VALUES (?, 10000002, 90, 0, '2026-01-07T00:00:00Z', "
                "60003760, 1, ?, ?, 'station', 30000142, 1, ?, ?)",
                (response, order, price, volume, volume),
            )
    with sqlite3.connect(paths.history) as db:
        for day in range(1, 11):
            db.execute(
                "INSERT INTO market_history(received_at, region_id, type_id, average, "
                "date_, highest, lowest, order_count, volume) "
                "VALUES ('2026-01-11T00:00:00Z', 10000002, 100, 200, ?, 200, 200, 1, 10)",
                (f"2026-01-{day:02}",),
            )
    return paths


@pytest.mark.parametrize("selection", ["explicit", "sample", "owned", "not-owned"])
def test_argus_industry_inputs_match_legacy_and_localize(
    paths: DatabasePaths,
    monkeypatch: pytest.MonkeyPatch,
    selection: Literal["explicit", "sample", "owned", "not-owned"],
    run_without_legacy_static: Callable[..., None],
) -> None:
    """Keep routes and English-dependent classification while localizing output."""
    from pfmsoft.eve_argus.application import _industry_inputs as operation
    from pfmsoft.eve_argus.static import import_release
    from pfmsoft.eve_argus.static.metadata import supported_schemas
    from pfmsoft.eve_argus.static.source import SdeReleaseSource

    paths.datasets["marketGroups"][1].append(
        {"marketGroupID": 10, "name": {"en": "Rigs", "de": "Module"}, "hasTypes": True}
    )
    paths.datasets["groups"][1].append(
        {"groupID": 2, "categoryID": 7, "name": {"en": "Science", "de": "Wissenschaft"}}
    )
    types = paths.datasets["types"][1]
    for row in types:
        row["marketGroupID"] = 10
        row["metaLevel"] = 0
        if row["typeID"] == 100:
            row["name"] = {"en": "Product", "de": "Produkt"}
    types.extend(
        [
            {
                "typeID": 500,
                "groupID": 2,
                "name": {"en": "Skill", "de": "Fertigkeit"},
                "published": True,
            },
            {
                "typeID": 200,
                "groupID": 1,
                "name": {"en": "Rig", "de": "Modul"},
                "published": True,
                "techLevel": 2,
                "marketGroupID": 10,
            },
            {
                "typeID": 101,
                "groupID": 1,
                "name": {"en": "Other product"},
                "published": True,
                "marketGroupID": 10,
                "metaLevel": 0,
            },
            {
                "typeID": 1101,
                "groupID": 1,
                "name": {"en": "Other blueprint"},
                "published": True,
                "marketGroupID": 10,
                "metaLevel": 0,
            },
            {
                "typeID": 300,
                "groupID": 1,
                "name": {"en": "Invented product"},
                "published": True,
                "marketGroupID": 10,
                "techLevel": 2,
                "metaLevel": 5,
            },
            {
                "typeID": 1300,
                "groupID": 1,
                "name": {"en": "Invented blueprint"},
                "published": True,
                "marketGroupID": 10,
            },
        ]
    )
    blueprint = paths.datasets["blueprints"][1][0]
    activities = blueprint["activities"]
    assert isinstance(activities, dict)
    manufacturing = activities["manufacturing"]
    assert isinstance(manufacturing, dict)
    manufacturing["skills"] = [{"typeID": 500, "level": 1}]
    activities["invention"] = {
        "time": 120,
        "products": [{"typeID": 1300, "quantity": 2, "probability": 0.4}],
        "materials": [{"typeID": 1, "quantity": 3}],
        "skills": [{"typeID": 500, "level": 2}],
    }
    activities["reaction"] = {"time": 90, "products": [{"typeID": 200, "quantity": 1}]}
    copying = activities["copying"]
    assert isinstance(copying, dict)
    copying["materials"] = [{"typeID": 1, "quantity": 1}]
    paths.datasets["blueprints"][1].append(
        {
            "blueprintTypeID": 1101,
            "maxProductionLimit": 100,
            "activities": {
                "manufacturing": {
                    "time": 600,
                    "products": [{"typeID": 101, "quantity": 1}],
                    "materials": [{"typeID": 1, "quantity": 2}],
                },
                "copying": {"time": 60},
            },
        }
    )
    paths.datasets["blueprints"][1].append(
        {
            "blueprintTypeID": 1300,
            "maxProductionLimit": 10,
            "activities": {
                "manufacturing": {
                    "time": 300,
                    "products": [{"typeID": 300, "quantity": 1}],
                    "materials": [{"typeID": 1, "quantity": 4}],
                }
            },
        }
    )
    settings = paths.settings()
    selected_products = (100,) if selection == "explicit" else ()
    selected_mode = "sample" if selection == "explicit" else selection
    resolver = Mock(wraps=operation.resolve_market_path)
    monkeypatch.setattr(operation, "resolve_market_path", resolver)
    legacy, legacy_selected = read_inputs(
        settings,
        corporation_id=7,
        system_id=999,
        generated_at=NOW,
        product_ids=selected_products,
        selection=selected_mode,
        argus_static=False,
    )
    assert resolver.call_count
    assert all(
        isinstance(path, tuple)
        for call in resolver.call_args_list
        for path in call.kwargs["market_groups"].values()
    )
    source = Mock(spec=SdeReleaseSource)
    source.release_id = "argus-release"
    source.build_number = 1
    source.tenant = "tranquility"
    source.schema.side_effect = supported_schemas().__getitem__
    datasets = {name: values[1] for name, values in paths.datasets.items()}
    datasets.update(
        {
            "mapRegions": [
                {
                    "regionID": 1,
                    "name": {"en": "Region"},
                    "constellationIDs": [],
                    "nebulaID": 1,
                    "position": {"x": 0, "y": 0, "z": 0},
                }
            ],
            "metaGroups": [],
            "industryActivities": [],
            "typeMaterials": [],
        }
    )
    assert isinstance(settings, Mock)
    settings.language = "de"
    source.records.side_effect = datasets.__getitem__
    import_release(settings, source=source)
    if selection == "explicit":
        run_without_legacy_static(
            """
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

from pfmsoft.eve_argus.application._industry_inputs import read_inputs
from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings

settings = Mock(spec=EveArgusSettings, language="de")
settings.application_directory = Path(sys.argv[1])
settings.argus_dynamic_database = Path(sys.argv[2])
settings.market_history_database = Path(sys.argv[3])
settings.eve_link_settings = get_settings(settings.application_directory).eve_link_settings
data, selected = read_inputs(
    settings, corporation_id=7, system_id=999, generated_at=datetime(2026, 1, 12, tzinfo=UTC),
    product_ids=(100,), argus_static=True
)
assert data.static_release_id == "argus-release"
assert data.items[200].name == "Modul"
assert data.items[200].family == "t2-ship-rig"
assert selected == (100,)
""",
            str(paths.dynamic.parent),
            str(paths.dynamic),
            str(paths.history),
        )
    monkeypatch.setattr(
        "pfmsoft.eve_argus.static.snapshot.open_snapshot",
        Mock(side_effect=AssertionError("legacy used")),
    )
    original = dynamic_read.markets_prices_responses

    def unlocked(connection: sqlite3.Connection) -> object:
        with sqlite3.connect(paths.dynamic, timeout=0) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.rollback()
        return original(connection)

    monkeypatch.setattr(dynamic_read, "markets_prices_responses", unlocked)
    argus, selected = read_inputs(
        settings,
        corporation_id=7,
        system_id=999,
        generated_at=NOW,
        product_ids=selected_products,
        selection=selected_mode,
    )
    assert selected == legacy_selected
    assert argus.static_release_id == "argus-release"
    assert argus.blueprints == legacy.blueprints
    assert argus.inventions == legacy.inventions
    assert argus.blueprints[1100].science_skills == 1
    assert argus.items[200].family == legacy.items[200].family == "t2-ship-rig"
    assert argus.items[200].name == "Modul"
    assert argus.items[200].market_path == "Module"
    if selection == "explicit":
        from pfmsoft.eve_argus.static import ArgusSnapshot

        with monkeypatch.context() as patch:
            patch.setattr(ArgusSnapshot, "blueprints", Mock(return_value={1100: {}}))
            with pytest.raises(ValueError, match="Invalid static blueprint 1100"):
                read_inputs(
                    settings,
                    corporation_id=7,
                    system_id=999,
                    generated_at=NOW,
                    product_ids=(100,),
                    argus_static=True,
                )
        result = CliRunner().invoke(
            app,
            [
                "reports",
                "industry",
                "--to",
                str(paths.dynamic.parent / "argus-report"),
                "--system-id",
                "999",
                "--type-id",
                "100",
                "--quiet",
            ],
            obj={SETTINGS_KEY: settings},
        )
        assert result.exit_code == 0, (result.output, result.exception)
        report_root = paths.dynamic.parent / "argus-report"
        report_dir = next(report_root.iterdir())
        csv_output = (report_dir / "industry-report.csv").read_text(encoding="utf-8")
        assert "Produkt" in csv_output
        assert "argus-release" in csv_output

        def unavailable(_snapshot: ArgusSnapshot) -> None:
            raise LookupError("Static dataset blueprints is unavailable")

        monkeypatch.setattr(ArgusSnapshot, "blueprints", unavailable)
        missing = CliRunner().invoke(
            app,
            [
                "reports",
                "industry",
                "--to",
                str(paths.dynamic.parent / "missing"),
                "--system-id",
                "999",
                "--type-id",
                "100",
                "--quiet",
            ],
            obj={SETTINGS_KEY: settings},
        )
        assert missing.exit_code == 1
        assert "blueprints" in missing.output and "unavailable" in missing.output
        assert not (paths.dynamic.parent / "missing").exists()


def test_argus_industry_missing_catalog_never_falls_back(
    paths: DatabasePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail before reading legacy static data when Argus is not initialized."""
    settings = paths.settings()
    legacy = Mock(side_effect=AssertionError("legacy used"))
    monkeypatch.setattr("pfmsoft.eve_argus.static.snapshot.open_snapshot", legacy)
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "industry",
            "--to",
            str(paths.dynamic.parent / "out"),
            "--system-id",
            "999",
            "--type-id",
            "100",
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert result.output
    legacy.assert_not_called()
    assert not (paths.dynamic.parent / "out").exists()


def test_industry_application_collects_selected_report(paths: DatabasePaths) -> None:
    """Collect a release-pinned report with selection and calculation options."""
    from pfmsoft.eve_argus.application.industry import (
        IndustryCalculating,
        IndustryEvent,
        IndustryOptions,
        IndustryReading,
        collect_industry_report,
    )

    events: list[IndustryEvent] = []
    report = collect_industry_report(
        paths.settings(),
        corporation_id=7,
        system_id=999,
        options=IndustryOptions(
            product_ids=(100,), sales_tax_rate=Decimal("0.05"), build_pi=False
        ),
        generated_at=NOW,
        on_event=events.append,
        argus_static=False,
    )
    assert report.data.static_release_id == "20260101T000000Z"
    assert report.data.system_name == "Low security"
    assert {plan.type_id for plan in report.plans} == {100}
    assert report.sales_tax_rate == Decimal("0.05")
    assert report.generated_at == NOW
    assert [type(event) for event in events] == [IndustryReading, IndustryCalculating]
    with sqlite3.connect(paths.dynamic, timeout=0) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.rollback()


def test_industry_application_releases_snapshot_before_calculation(
    paths: DatabasePaths,
) -> None:
    """Calculation callbacks run after the static lifecycle lock is released."""
    from pfmsoft.eve_argus.application.industry import (
        IndustryCalculating,
        IndustryEvent,
        IndustryOptions,
        collect_industry_report,
    )

    def check_lock(event: IndustryEvent) -> None:
        if isinstance(event, IndustryCalculating):
            with sqlite3.connect(paths.dynamic, timeout=0) as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.rollback()
            raise RuntimeError("cancelled")

    with pytest.raises(RuntimeError, match="cancelled"):
        collect_industry_report(
            paths.settings(),
            corporation_id=7,
            system_id=999,
            options=IndustryOptions(product_ids=(100,)),
            generated_at=NOW,
            on_event=check_lock,
            argus_static=False,
        )


def test_snapshot_scopes_and_selected_system(paths: DatabasePaths) -> None:
    """Use latest response IDs and the requested system, without modifying sources."""
    paths.settings()
    files = (paths.static, paths.dynamic, paths.history)
    before = [hashlib.sha256(path.read_bytes()).digest() for path in files]
    data, selected = read_inputs(
        paths.settings(),
        corporation_id=7,
        system_id=999,
        generated_at=NOW,
        product_ids=(100,),
        argus_static=False,
    )
    assert selected == (100,)
    assert data.system_name == "Low security"
    assert data.static_release_id == "20260101T000000Z"
    assert data.indices["manufacturing"] == Decimal("0.03")
    assert data.originals[0].item_id == 1000
    assert data.adjusted_prices[1] == 2
    assert data.input_prices[1] == 4
    assert data.markets[60003760, 100].daily_sales == 10
    assert any(
        s.label == "Jita station orders" and s.reference == "7" for s in data.sources
    )
    other, _ = read_inputs(
        paths.settings(),
        corporation_id=7,
        system_id=998,
        generated_at=NOW,
        product_ids=(100,),
        argus_static=False,
    )
    assert other.indices["manufacturing"] == Decimal("0.09")
    assert [hashlib.sha256(path.read_bytes()).digest() for path in files] == before


def test_generated_type_classification_and_missing_optional_fields(
    paths: DatabasePaths,
) -> None:
    """Preserve family, market path, volume and unknown optional type fields."""
    paths.datasets["marketGroups"][1].extend(
        [
            {"marketGroupID": 10, "name": {"en": "Ships"}, "hasTypes": False},
            {
                "marketGroupID": 11,
                "name": {"en": "Ship Rigs"},
                "parentGroupID": 10,
                "hasTypes": True,
            },
        ]
    )
    paths.datasets["types"][1].extend(
        [
            {
                "typeID": 200,
                "groupID": 1,
                "name": {"en": "Rig"},
                "published": True,
                "techLevel": 2,
                "marketGroupID": 11,
                "packagedVolume": 4.5,
                "volume": 10,
            },
            {
                "typeID": 201,
                "groupID": 1,
                "name": {"en": "Tech three"},
                "published": False,
                "metaGroupID": 14,
                "marketGroupID": 999,
            },
        ]
    )
    data, _ = read_inputs(
        paths.settings(),
        corporation_id=7,
        system_id=999,
        generated_at=NOW,
        product_ids=(100,),
        argus_static=False,
    )
    rig = data.items[200]
    assert rig.family == "t2-ship-rig"
    assert rig.market_path == "Ships/Ship Rigs"
    assert rig.volume == Decimal("4.5")
    assert rig.portion_size is None
    assert data.items[201].family == "unsupported"
    assert data.items[201].volume is None
    assert data.items[201].market_path is None


def test_invention_price_closure_includes_source_and_preparation_inputs(
    paths: DatabasePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep source EIV, copying and invention inputs while excluding other recipes."""
    paths.datasets["types"][1].extend(
        {
            "typeID": i,
            "groupID": 1,
            "name": {"en": name},
            "published": True,
            "techLevel": tech,
        }
        for i, name, tech in (
            (3, "Copying input", 1),
            (4, "Invention input", 1),
            (5, "Invented input", 1),
            (6, "Unrelated input", 1),
            (200, "Invented product", 2),
            (300, "Unrelated product", 1),
            (1200, "Invented blueprint", 2),
            (1300, "Unrelated blueprint", 1),
        )
    )
    paths.datasets["blueprints"][1][0] = {
        "blueprintTypeID": 1100,
        "maxProductionLimit": 100,
        "activities": {
            "manufacturing": {
                "time": 600,
                "products": [{"typeID": 100, "quantity": 1}],
                "materials": [{"typeID": 1, "quantity": 2}],
            },
            "copying": {"time": 60, "materials": [{"typeID": 3, "quantity": 1}]},
            "invention": {
                "time": 60,
                "products": [{"typeID": 1200, "quantity": 10, "probability": 0.3}],
                "materials": [{"typeID": 4, "quantity": 1}],
            },
        },
    }
    for blueprint, product, material in ((1200, 200, 5), (1300, 300, 6)):
        paths.datasets["blueprints"][1].append(
            {
                "blueprintTypeID": blueprint,
                "maxProductionLimit": 100,
                "activities": {
                    "manufacturing": {
                        "time": 600,
                        "products": [{"typeID": product, "quantity": 1}],
                        "materials": [{"typeID": material, "quantity": 2}],
                    },
                    "copying": {"time": 60},
                },
            }
        )
    summary = Mock(wraps=dynamic_read.calculate_market_order_summary)
    monkeypatch.setattr(dynamic_read, "calculate_market_order_summary", summary)
    data, selected = read_inputs(
        paths.settings(),
        corporation_id=7,
        system_id=999,
        generated_at=NOW,
        product_ids=(200,),
        argus_static=False,
    )
    assert selected == (200,)
    assert [call.kwargs["type_id"] for call in summary.call_args_list] == [
        1,
        3,
        4,
        5,
        200,
    ]
    assert data.input_prices[1] == 4


def test_invalid_system_and_missing_history(
    paths: DatabasePaths, tmp_path: Path
) -> None:
    """Unknown systems fail; missing history leaves outcomes unavailable with a hint."""
    with pytest.raises(ValueError, match="Unknown solar system"):
        read_inputs(
            paths.settings(),
            corporation_id=7,
            system_id=1,
            generated_at=NOW,
            argus_static=False,
        )
    paths.history = tmp_path / "absent"
    data, _ = read_inputs(
        paths.settings(),
        corporation_id=7,
        system_id=999,
        generated_at=NOW,
        product_ids=(100,),
        argus_static=False,
    )
    assert data.markets[60003760, 100].history_price is None
    assert any("fetch market-history" in warning for warning in data.warnings)


def test_missing_skill_reference_is_actionable(paths: DatabasePaths) -> None:
    """Broken static skill references do not escape as unhandled key errors."""
    paths.datasets["blueprints"][1][0] = {
        "blueprintTypeID": 1100,
        "maxProductionLimit": 100,
        "activities": {
            "manufacturing": {
                "time": 600,
                "products": [{"typeID": 100, "quantity": 1}],
                "skills": [{"typeID": 9999, "level": 1}],
            },
        },
    }
    with pytest.raises(ValueError, match="9999"):
        read_inputs(
            paths.settings(),
            corporation_id=7,
            system_id=999,
            generated_at=NOW,
            argus_static=False,
        )


def test_unpublished_blueprints_are_skipped_before_validation(
    paths: DatabasePaths,
) -> None:
    """Unpublished recipes cannot fail validation or add production activities."""
    for blueprint_id in (1200, 1300, 1400):
        paths.datasets["types"][1].append(
            {
                "typeID": blueprint_id,
                "groupID": 1,
                "name": {"en": "Unpublished blueprint"},
                "published": False,
            }
        )
    paths.datasets["blueprints"][1].extend(
        [
            {
                "blueprintTypeID": 1200,
                "maxProductionLimit": 100,
                "activities": {
                    "manufacturing": {
                        "time": 60,
                        "products": [{"typeID": 9999, "quantity": 1}],
                    }
                },
            },
            {"blueprintTypeID": 1300, "maxProductionLimit": 100, "activities": {}},
            {
                "blueprintTypeID": 1400,
                "maxProductionLimit": 100,
                "activities": {
                    "manufacturing": {
                        "time": 60,
                        "products": [{"typeID": 100, "quantity": 1}],
                    },
                    "invention": {
                        "time": 60,
                        "products": [
                            {"typeID": 1100, "quantity": 1, "probability": 0.5}
                        ],
                    },
                    "reaction": {
                        "time": 60,
                        "products": [{"typeID": 100, "quantity": 1}],
                    },
                },
            },
        ]
    )
    settings = paths.settings()
    with sqlite3.connect(paths.static) as db:
        db.execute(
            """
            UPDATE records_int SET record_json = ?
            WHERE record_key = 1300 AND content_id = (
                SELECT content_id FROM release_datasets
                WHERE release_id = ? AND dataset_name = 'blueprints'
            )
            """,
            (
                msgspec.json.encode(
                    {
                        "blueprintTypeID": 1300,
                        "maxProductionLimit": "invalid",
                        "activities": {},
                    }
                ),
                "20260101T000000Z",
            ),
        )
    data, selected = read_inputs(
        settings,
        corporation_id=7,
        system_id=999,
        generated_at=NOW,
        product_ids=(100,),
        argus_static=False,
    )
    assert selected == (100,)
    assert set(data.blueprints) == {1100}
    assert data.inventions == ()
    assert data.reaction_products == set()


def test_published_blueprint_missing_product_still_fails(paths: DatabasePaths) -> None:
    """Keep broken published references visible."""
    paths.datasets["blueprints"][1][0]["activities"] = {
        "manufacturing": {
            "time": 60,
            "products": [{"typeID": 9999, "quantity": 1}],
        }
    }
    with pytest.raises(ValueError, match="Blueprint 1100.*9999"):
        read_inputs(
            paths.settings(),
            corporation_id=7,
            system_id=999,
            generated_at=NOW,
            argus_static=False,
        )


def test_snapshot_holds_lifecycle_lock_during_dynamic_reads(
    paths: DatabasePaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prevent release changes while industry inputs are being copied."""
    original = dynamic_read.markets_prices_responses

    def check_lock(connection: sqlite3.Connection) -> list[MarketsPricesResponse]:
        with sqlite3.connect(paths.dynamic, timeout=0) as other:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")
        return original(connection)

    monkeypatch.setattr(dynamic_read, "markets_prices_responses", check_lock)
    read_inputs(
        paths.settings(),
        corporation_id=7,
        system_id=999,
        generated_at=NOW,
        product_ids=(100,),
        argus_static=False,
    )
    with sqlite3.connect(paths.dynamic, timeout=0) as other:
        other.execute("BEGIN IMMEDIATE")


@pytest.mark.parametrize("damage", ["cache", "schema"])
def test_cli_rejects_stale_or_incompatible_static_data(
    paths: DatabasePaths, tmp_path: Path, *, damage: str
) -> None:
    """Do not produce report files when release inputs cannot be trusted."""
    settings = paths.settings()
    if damage == "cache":
        with sqlite3.connect(paths.dynamic) as db:
            db.execute("UPDATE sde_market_groups_state SET release_id = 'stale'")
        expected = "Derived market groups are for release stale"
    else:
        with sqlite3.connect(paths.static) as db:
            db.execute(
                """
                UPDATE records_int SET record_json = ?
                WHERE record_key = 1100 AND content_id = (
                    SELECT content_id FROM release_datasets
                    WHERE release_id = ? AND dataset_name = 'blueprints'
                )
                """,
                (
                    msgspec.json.encode(
                        {
                            "blueprintTypeID": 1100,
                            "maxProductionLimit": "invalid",
                            "activities": {},
                        }
                    ),
                    "20260101T000000Z",
                ),
            )
        expected = "Cannot validate blueprints for release 20260101T000000Z"
    destination = tmp_path / "out"
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "industry",
            "--legacy-static",
            "--to",
            str(destination),
            "--system-id",
            "999",
            "--type-id",
            "100",
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 1
    assert expected in result.output
    assert not destination.exists()


def test_real_cli_with_synthetic_snapshots(
    paths: DatabasePaths, tmp_path: Path
) -> None:
    """Run collection, planning and packaged renderers against real fixture databases."""
    settings = paths.settings()
    result = CliRunner().invoke(
        app,
        [
            "reports",
            "industry",
            "--legacy-static",
            "--to",
            str(tmp_path / "out"),
            "--system-id",
            "999",
            "--type-id",
            "100",
            "--markdown",
            "--quiet",
        ],
        obj={SETTINGS_KEY: settings},
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert "stale" in result.output
    directory = next((tmp_path / "out").iterdir())
    assert (directory / "industry-report.csv").is_file()
    with (directory / "industry-report.csv").open(newline="", encoding="utf-8") as file:
        assert {row["static_release_id"] for row in csv.DictReader(file)} == {
            "20260101T000000Z"
        }
    assert (directory / "markdown" / "group-1.md").is_file()
    assumptions = (directory / "html" / "assumptions.html").read_text(encoding="utf-8")
    assert "Low security (999)" in assumptions
    assert "3.60%" in assumptions
    sources = (directory / "html" / "sources.html").read_text(encoding="utf-8")
    assert "20260101T000000Z" in sources
    assert "20260101T000000Z" in (directory / "markdown" / "sources.md").read_text(
        encoding="utf-8"
    )
