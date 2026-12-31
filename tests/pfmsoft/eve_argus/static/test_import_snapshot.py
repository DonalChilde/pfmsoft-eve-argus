"""End-to-end tests for offline Argus static imports and pinned reads."""

import logging
import sqlite3
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest

from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings
from pfmsoft.eve_argus.static import (
    Blueprint_Activity,
    Blueprint_Material,
    Blueprint_Product,
    Blueprint_Skill,
    TypeMaterials_Material,
    TypeMaterials_RandomizedMaterial,
    rollback_release,
)
from pfmsoft.eve_argus.static.catalog import (
    import_report,
    list_import_reports,
    maintenance,
    select_release,
)
from pfmsoft.eve_argus.static.database import open_database
from pfmsoft.eve_argus.static.importer import import_release
from pfmsoft.eve_argus.static.metadata import supported_schemas
from pfmsoft.eve_argus.static.models import LANGUAGES
from pfmsoft.eve_argus.static.read_snapshot import open_static_snapshot
from pfmsoft.eve_argus.static.release_source import SourceDatasetNotFoundError
from pfmsoft.eve_argus.static.settings import StaticSettings


@dataclass
class Source:
    """Controlled source release with no network or Eve-SD dependency."""

    release_id: str = "20261217T111834Z"
    build_number: int = 3857798
    tenant: str = "tranquility"
    schemas: dict[str, dict[str, object]] = field(default_factory=supported_schemas)
    data: dict[str, list[dict[str, object]]] = field(
        default_factory=lambda: {
            "marketGroups": [
                {"marketGroupID": 10, "hasTypes": False, "name": {"en": "Root"}},
                {
                    "marketGroupID": 20,
                    "parentGroupID": 10,
                    "hasTypes": True,
                    "name": {"en": "Ships", "de": "Schiffe"},
                    "description": {"en": "Ship descriptions"},
                },
            ],
            "types": [
                {
                    "typeID": 34,
                    "groupID": 1,
                    "name": {"en": "Mineral", "de": "Mineral DE"},
                    "published": True,
                    "marketGroupID": 20,
                    "volume": 0.01,
                },
                {
                    "typeID": 35,
                    "groupID": 1,
                    "name": {"en": "Hidden"},
                    "published": False,
                },
                {"typeID": 36, "groupID": 1, "name": {}},
                {
                    "typeID": 37,
                    "groupID": 1,
                    "name": {"en": "Other"},
                    "published": True,
                },
            ],
            "groups": [
                {
                    "groupID": 1,
                    "categoryID": 1,
                    "name": dict.fromkeys(LANGUAGES, "Group"),
                }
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
        }
    )

    def schema(self, dataset: str) -> dict[str, object]:
        """Return a controlled official schema."""
        return self.schemas[dataset]

    def records(self, dataset: str) -> Iterable[Mapping[str, object]]:
        """Iterate raw test records."""
        return iter(self.data[dataset])


def test_native_market_paths_do_not_use_legacy_cache(
    tmp_path: Path, run_without_legacy_static: Callable[..., None]
) -> None:
    """Import and read derived market data without loading the legacy cache."""
    run_without_legacy_static(
        """
import sys
from pathlib import Path
from unittest.mock import Mock

from pfmsoft.eve_argus.settings import get_settings
from pfmsoft.eve_argus.static import import_release, open_static_snapshot
from pfmsoft.eve_argus.static.metadata import supported_schemas

settings = get_settings(Path(sys.argv[1]))
schemas = supported_schemas()
records = dict.fromkeys(schemas, [])
records["marketGroups"] = [
    {"marketGroupID": 10, "hasTypes": True, "name": {"en": "Root"}}
]
records["types"] = [
    {"typeID": 34, "groupID": 1, "marketGroupID": 10,
     "name": {"en": "Mineral"}, "published": True}
]
records["groups"] = [{"groupID": 1, "categoryID": 1, "name": {"en": "Group"}}]
records["categories"] = [
    {"categoryID": 1, "name": {"en": "Category"}, "published": True}
]
source = Mock()
source.release_id = "20261217T111834Z"
source.build_number = 3857798
source.tenant = "tranquility"
source.schema.side_effect = schemas.__getitem__
source.records.side_effect = records.__getitem__
imported = import_release(settings, source=source)
assert imported.database.is_file()
with open_static_snapshot(settings) as snapshot:
    assert snapshot.market_group_paths() == {10: ((10,), ("Root",))}
    assert snapshot.market_group_memberships() == {10: {34}}
assert not (settings.argus_dynamic_database.parent / "cache").exists()
""",
        str(tmp_path),
    )


def test_owned_source_import_closes_context_and_publishes(tmp_path: Path) -> None:
    """Own and close the supplied source while retaining the imported generation."""
    from pfmsoft.eve_argus.static import import_from_source

    events: list[str] = []

    @contextmanager
    def source() -> Generator[Source]:
        events.append("opened")
        try:
            yield Source()
        finally:
            events.append("closed")

    settings = get_settings(tmp_path)
    imported = import_from_source(settings, source=source())
    assert events == ["opened", "closed"]
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == imported.generation_id
        assert snapshot.type(34).name == "Mineral"


def test_owned_source_import_does_not_allow_suppressed_failures(tmp_path: Path) -> None:
    """A source context cannot turn a failed import into a successful result."""
    from pfmsoft.eve_argus.static import import_from_source

    candidate = Source(release_id="invalid")
    candidate.schemas["types"]["$comment"] = "Unsupported"

    @contextmanager
    def source() -> Generator[Source]:
        try:
            yield candidate
        except ValueError:
            pass

    settings = get_settings(tmp_path)
    with pytest.raises(ValueError, match="Unsupported static schemas.*types"):
        import_from_source(settings, source=source())
    assert list_import_reports(settings)[0].status == "failed"


def test_imports_linked_type_datasets_and_localized_fields(tmp_path: Path) -> None:
    """Keep complete groups, categories and meta groups in the new generation."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data.update(
        {
            "categories": [
                {
                    "categoryID": 3,
                    "name": {"en": "Ships", "de": "Schiffe"},
                    "iconID": 99,
                    "published": False,
                }
            ],
            "groups": [
                {
                    "groupID": 1,
                    "categoryID": 3,
                    "name": {"en": "Frigate"},
                    "anchorable": False,
                    "anchored": True,
                    "fittableNonSingleton": False,
                    "useBasePrice": True,
                    "published": False,
                    "iconID": 12,
                }
            ],
            "metaGroups": [
                {
                    "metaGroupID": 2,
                    "name": {"en": "Tech II", "de": "Technik II"},
                    "description": {"en": "Description"},
                    "color": {"r": 0.1, "g": 0.2, "b": 0.3},
                    "iconID": 14,
                    "iconSuffix": "t2",
                }
            ],
        }
    )
    result = import_release(settings, source=source)
    with open_static_snapshot(settings) as snapshot:
        category = snapshot.categories(published=None, language="de")[3]
        assert (category.name, category.icon_id, category.published) == (
            "Schiffe",
            99,
            False,
        )
        group = snapshot.groups(published=None)[1]
        assert (group.category_id, group.anchorable, group.anchored) == (3, False, True)
        assert (group.fittable_non_singleton, group.use_base_price, group.icon_id) == (
            False,
            True,
            12,
        )
        meta = snapshot.meta_groups(language="de")[2]
        assert (meta.name, meta.description, meta.icon_id, meta.icon_suffix) == (
            "Technik II",
            "Description",
            14,
            "t2",
        )
        assert meta.color is not None
        assert (meta.color.r, meta.color.g, meta.color.b) == (0.1, 0.2, 0.3)
        assert snapshot.type(34).group_id in snapshot.groups(published=None)
    assert import_report(settings, import_id=result.import_id).dataset_counts == {
        "marketGroups": 2,
        "types": 4,
        "categories": 1,
        "groups": 1,
        "metaGroups": 1,
        "mapRegions": 0,
        "mapSolarSystems": 0,
        "industryActivities": 0,
        "typeMaterials": 0,
        "blueprints": 0,
    }


def test_imports_complete_localized_regions_and_solar_systems(tmp_path: Path) -> None:
    """Preserve map fields, ordered identifiers and localized names."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data.update(
        {
            "mapRegions": [
                {
                    "regionID": 100,
                    "constellationIDs": [201, 202],
                    "name": {"en": "Region", "de": "Gebiet"},
                    "description": {"en": "Description"},
                    "nebulaID": 4,
                    "factionID": 5,
                    "wormholeClassID": 6,
                    "position": {"x": 1.0, "y": 2.0, "z": 3.0},
                }
            ],
            "mapSolarSystems": [
                {
                    "solarSystemID": 300,
                    "constellationID": 201,
                    "regionID": 100,
                    "name": {"en": "System", "de": "Sternsystem"},
                    "planetIDs": [8, 7],
                    "stargateIDs": [9],
                    "radius": 4.5,
                    "securityStatus": 0.9,
                    "position": {"x": 3, "y": 2, "z": 1},
                    "position2D": {"x": 7, "y": 8},
                    "border": False,
                    "hub": True,
                    "corridor": True,
                    "fringe": False,
                    "international": True,
                    "regional": False,
                    "luminosity": 0.5,
                    "disallowedAnchorCategories": [6, 5],
                    "disallowedAnchorGroups": [],
                    "factionID": 12,
                    "securityClass": "B",
                    "starID": 13,
                    "visualEffect": "effect",
                    "wormholeClassID": 14,
                },
                {
                    "solarSystemID": 301,
                    "constellationID": 202,
                    "regionID": 100,
                    "name": {"en": "Other"},
                    "planetIDs": [],
                    "stargateIDs": [],
                    "position": {"x": 0, "y": 0, "z": 0},
                    "radius": 0,
                    "securityStatus": -1,
                },
            ],
        }
    )
    import_release(settings, source=source)
    with open_static_snapshot(settings) as snapshot:
        region = snapshot.regions(language="de")[100]
        assert (region.name, region.description) == ("Gebiet", "Description")
        assert region.constellation_ids == (201, 202)
        assert (region.nebula_id, region.faction_id, region.wormhole_class_id) == (
            4,
            5,
            6,
        )
        assert (region.position.x, region.position.y, region.position.z) == (1, 2, 3)
        system = snapshot.solar_systems(language="de")[300]
        assert (system.name, system.region_id, system.constellation_id) == (
            "Sternsystem",
            100,
            201,
        )
        assert (system.planet_ids, system.stargate_ids) == ((8, 7), (9,))
        assert (
            system.disallowed_anchor_categories,
            system.disallowed_anchor_groups,
        ) == ((6, 5), ())
        assert (
            system.border,
            system.corridor,
            system.fringe,
            system.hub,
            system.international,
            system.regional,
        ) == (False, True, False, True, True, False)
        assert (system.position.x, system.position.y, system.position.z) == (3, 2, 1)
        assert system.position_2d is not None
        assert (system.position_2d.x, system.position_2d.y) == (7, 8)
        assert (system.radius, system.security_status, system.luminosity) == (
            4.5,
            0.9,
            0.5,
        )
        assert (
            system.faction_id,
            system.security_class,
            system.star_id,
            system.visual_effect,
            system.wormhole_class_id,
        ) == (12, "B", 13, "effect", 14)
        other = snapshot.solar_systems()[301]
        assert other.position_2d is None
        assert other.disallowed_anchor_groups is None
        assert other.border is None


def test_imports_complete_industry_activities(tmp_path: Path) -> None:
    """Keep the official ID, name and description without localization."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data["industryActivities"] = [
        {"activityID": 1, "name": "Manufacturing", "description": "Build items"},
        {"activityID": 8, "name": "Invention", "description": "Invent copies"},
    ]
    result = import_release(settings, source=source)
    with open_static_snapshot(settings) as snapshot:
        activities = snapshot.industry_activities()
        assert tuple(activities) == (1, 8)
        assert (
            activities[1].activity_id,
            activities[1].name,
            activities[1].description,
        ) == (1, "Manufacturing", "Build items")
    assert (
        import_report(settings, import_id=result.import_id).dataset_counts[
            "industryActivities"
        ]
        == 2
    )


@pytest.mark.parametrize(
    "record",
    [
        {"activityID": True, "name": "Manufacturing", "description": "Build items"},
        {"activityID": 1, "name": None, "description": "Build items"},
        {"activityID": 1, "name": "Manufacturing"},
    ],
)
def test_invalid_industry_activity_fails_import(
    tmp_path: Path, record: dict[str, object]
) -> None:
    """Reject malformed activity IDs and non-string required fields."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data["industryActivities"] = [record]
    with pytest.raises(ValueError, match="industryActivities"):
        import_release(settings, source=source)
    assert list_import_reports(settings)[0].status == "failed"


def test_imports_fixed_and_randomized_type_materials(tmp_path: Path) -> None:
    """Preserve ordered materials, quantities and absent versus empty random lists."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data["typeMaterials"] = [
        {
            "typeID": 34,
            "materials": [
                {"materialTypeID": 35, "quantity": 3},
                {"materialTypeID": 35, "quantity": 4},
            ],
            "randomizedMaterials": [
                {"materialTypeID": 36, "quantityMin": 1, "quantityMax": 7}
            ],
        },
        {"typeID": 35, "materials": [], "randomizedMaterials": []},
        {"typeID": 36, "materials": []},
    ]
    result = import_release(settings, source=source)
    with open_static_snapshot(settings) as snapshot:
        records = snapshot.type_materials()
        assert tuple(records) == (34, 35, 36)
        assert records[34].type_id == 34
        assert isinstance(records[34].materials[0], TypeMaterials_Material)
        assert [(m.material_type_id, m.quantity) for m in records[34].materials] == [
            (35, 3),
            (35, 4),
        ]
        assert records[34].randomized_materials is not None
        assert isinstance(
            records[34].randomized_materials[0], TypeMaterials_RandomizedMaterial
        )
        assert [
            (m.material_type_id, m.quantity_min, m.quantity_max)
            for m in records[34].randomized_materials
        ] == [(36, 1, 7)]
        assert records[35].randomized_materials == ()
        assert records[36].randomized_materials is None
    assert (
        import_report(settings, import_id=result.import_id).dataset_counts[
            "typeMaterials"
        ]
        == 3
    )


def test_imports_complete_blueprints(tmp_path: Path) -> None:
    """Preserve all activities, ordered children and optional collection presence."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data["blueprints"] = [
        {
            "blueprintTypeID": 34,
            "maxProductionLimit": 300,
            "activities": {
                "copying": {"time": 10},
                "invention": {
                    "time": 20,
                    "materials": [],
                    "products": [
                        {"typeID": 999, "quantity": 2, "probability": 0.4},
                        {"typeID": 35, "quantity": 1},
                    ],
                    "skills": [{"typeID": 36, "level": 4}],
                },
                "manufacturing": {
                    "time": 30,
                    "materials": [
                        {"typeID": 35, "quantity": 3},
                        {"typeID": 35, "quantity": 4},
                    ],
                    "products": [],
                },
                "reaction": {"time": 40},
                "research_material": {"time": 50},
                "research_time": {"time": 60},
            },
        },
        {"blueprintTypeID": 35, "maxProductionLimit": 1, "activities": {}},
    ]
    result = import_release(settings, source=source)
    with open_database(result.database) as connection:
        assert (
            connection.execute("SELECT model_version FROM release_metadata").fetchone()[
                0
            ]
            == 6
        )
    with open_static_snapshot(settings) as snapshot:
        records = snapshot.blueprints()
        assert tuple(records) == (34, 35)
        blueprint = records[34]
        assert blueprint.blueprint_type_id == 34
        assert blueprint.max_production_limit == 300
        assert set(blueprint.activities) == {
            "copying",
            "invention",
            "manufacturing",
            "reaction",
            "research_material",
            "research_time",
        }
        assert blueprint.activities["copying"].materials is None
        invention = blueprint.activities["invention"]
        assert isinstance(invention, Blueprint_Activity)
        assert invention.materials == ()
        assert invention.products is not None
        assert isinstance(invention.products[0], Blueprint_Product)
        assert [(p.type_id, p.quantity, p.probability) for p in invention.products] == [
            (999, 2, 0.4),
            (35, 1, None),
        ]
        assert invention.skills is not None
        assert isinstance(invention.skills[0], Blueprint_Skill)
        assert [(s.type_id, s.level) for s in invention.skills] == [(36, 4)]
        manufacturing = blueprint.activities["manufacturing"]
        assert manufacturing.materials is not None
        assert isinstance(manufacturing.materials[0], Blueprint_Material)
        assert [(m.type_id, m.quantity) for m in manufacturing.materials] == [
            (35, 3),
            (35, 4),
        ]
        assert manufacturing.products == ()
        assert manufacturing.skills is None
        assert records[35].activities == {}
    assert (
        import_report(settings, import_id=result.import_id).dataset_counts["blueprints"]
        == 2
    )


@pytest.mark.parametrize(
    "record",
    [
        {"blueprintTypeID": 34, "maxProductionLimit": 1, "activities": []},
        {"blueprintTypeID": 34, "maxProductionLimit": 1, "activities": {"bad": {}}},
        {
            "blueprintTypeID": 34,
            "maxProductionLimit": 1,
            "activities": {"copying": {"time": True}},
        },
        {
            "blueprintTypeID": 34,
            "maxProductionLimit": 1,
            "activities": {"copying": {"time": 1, "products": []}},
        },
        {
            "blueprintTypeID": 34,
            "maxProductionLimit": 1,
            "activities": {"invention": {"time": 1, "products": [{"typeID": 35}]}},
        },
        {"blueprintTypeID": 999, "maxProductionLimit": 1, "activities": {}},
    ],
)
def test_invalid_blueprints_fail_import(
    tmp_path: Path, record: dict[str, object]
) -> None:
    """Reject malformed activities and blueprint IDs absent from types."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data["blueprints"] = [record]
    with pytest.raises(ValueError):
        import_release(settings, source=source)
    assert list_import_reports(settings)[0].status == "failed"


@pytest.mark.parametrize(
    "record",
    [
        {"typeID": True, "materials": []},
        {"typeID": 34, "materials": [{"materialTypeID": 35, "quantity": True}]},
        {
            "typeID": 34,
            "materials": [],
            "randomizedMaterials": [{"materialTypeID": 35, "quantityMin": 1}],
        },
        {"typeID": 34, "materials": [{"materialTypeID": 999, "quantity": 1}]},
        {"typeID": 999, "materials": []},
    ],
)
def test_invalid_type_materials_fail_import(
    tmp_path: Path, record: dict[str, object]
) -> None:
    """Reject malformed components and references to unknown types."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data["typeMaterials"] = [record]
    with pytest.raises(ValueError):
        import_release(settings, source=source)
    assert list_import_reports(settings)[0].status == "failed"


@pytest.mark.parametrize("broken", ["region", "position", "identifiers"])
def test_map_import_rejects_invalid_relationships_and_values(
    tmp_path: Path, broken: str
) -> None:
    """Reject missing regions and malformed structured map fields."""
    source = Source()
    source.data["mapRegions"] = [
        {
            "regionID": 1,
            "constellationIDs": [],
            "name": {"en": "Region"},
            "nebulaID": 2,
            "position": {"x": 0, "y": 0, "z": 0},
        }
    ]
    source.data["mapSolarSystems"] = [
        {
            "solarSystemID": 3,
            "constellationID": 4,
            "regionID": 1,
            "name": {"en": "System"},
            "planetIDs": [],
            "stargateIDs": [],
            "position": {"x": 0, "y": 0, "z": 0},
            "radius": 1,
            "securityStatus": 0.1,
        }
    ]
    system = source.data["mapSolarSystems"][0]
    if broken == "region":
        system["regionID"] = 999
    elif broken == "position":
        system["position"] = {"x": 0, "y": 0}
    else:
        system["planetIDs"] = [True]
    settings = get_settings(tmp_path)
    with pytest.raises(ValueError):
        import_release(settings, source=source)
    assert list_import_reports(settings)[0].status == "failed"
    with pytest.raises(LookupError, match="active"):
        with open_static_snapshot(settings):
            pass


def test_import_localization_publication_and_report(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Persist complete records, fallback diagnostics and release-pinned reads."""
    settings = get_settings(tmp_path)
    with caplog.at_level(logging.INFO, logger="pfmsoft.eve_argus.static.importer"):
        result = import_release(settings, source=Source())
    report = import_report(settings, import_id=result.import_id)
    assert report.status == "completed"
    assert report.dataset_counts == {
        "marketGroups": 2,
        "types": 4,
        "groups": 1,
        "categories": 1,
        "metaGroups": 0,
        "mapRegions": 0,
        "mapSolarSystems": 0,
        "industryActivities": 0,
        "typeMaterials": 0,
        "blueprints": 0,
    }
    assert len(report.fallbacks) == 48
    counts = {
        (item.dataset, item.requested_language, item.outcome): item.count
        for item in report.fallback_counts
    }
    assert counts["types", "de", "english"] == 2
    assert counts["types", "fr", "english"] == 3
    assert counts["types", "en", "undefined"] == 1
    assert counts["marketGroups", "de", "english"] == 2
    assert sum(counts.values()) == len(report.fallbacks)
    assert "48 translation fallbacks (40 English, 8 Undefined)" in caplog.text
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog) as catalog:
        summary = catalog.execute(
            "SELECT SUM(english_fallback_count), SUM(undefined_fallback_count) "
            "FROM import_dataset_reports WHERE import_id=?",
            (result.import_id,),
        ).fetchone()
        assert tuple(summary) == (40, 8)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "Mineral"
        assert snapshot.type(34, language="de").name == "Mineral DE"
        assert snapshot.type(36).name == "Undefined"
        assert snapshot.type(34).volume == 0.01
        assert snapshot.type(36).published is None
        assert tuple(snapshot.types()) == (34, 37)
        assert tuple(snapshot.types(published=False)) == (35,)
        assert len(snapshot.types(published=None)) == 4
        assert snapshot.published_type_ids() == {34, 37}
        assert (
            snapshot.market_group(20, language="de").description == "Ship descriptions"
        )
        assert snapshot.market_group(10).description is None
        assert snapshot.resolve_type_market_path(34, language="de") == (
            (10, 20),
            ("Root", "Schiffe"),
        )
        assert snapshot.resolve_type_market_path(37) is None
        with pytest.raises(LookupError, match="999"):
            snapshot.type(999)
        with pytest.raises(ValueError, match="language"):
            snapshot.type(34, language="unknown")  # ty: ignore[invalid-argument-type]
    with pytest.raises(RuntimeError, match="closed"):
        snapshot.types()


def test_failed_import_preserves_active_and_retains_report(tmp_path: Path) -> None:
    """Keep serving supported data until the app can import the new schema."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    broken = Source(release_id="later", build_number=3857799)
    broken.schemas["types"] = {"type": "object"}
    with pytest.raises(ValueError, match="types.*update Eve Argus to support"):
        import_release(settings, source=broken)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
        assert snapshot.type(34).name == "Mineral"
    reports = list_import_reports(settings)
    assert {r.status for r in reports} == {"completed", "failed"}
    failed = next(r for r in reports if r.status == "failed")
    assert (
        failed.error_message and "update Eve Argus to support" in failed.error_message
    )
    assert "active generation" in failed.error_message
    assert all(
        detail in failed.error_message
        for detail in ("later", "3857799", "20261217T111834Z", "3857798")
    )


@pytest.mark.parametrize("field,value", [("volume", 10**400), ("groupID", 2**63)])
def test_numeric_overflow_records_failed_attempt_and_preserves_active(
    tmp_path: Path, field: str, value: int
) -> None:
    """Keep the previous generation and a failed report on numeric overflow."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    source = Source(release_id="overflow")
    source.data["types"][0][field] = value
    with pytest.raises(ValueError, match="Out-of-range numeric value in types"):
        import_release(settings, source=source)
    report = next(
        entry
        for entry in list_import_reports(settings)
        if entry.source_release_id == "overflow"
    )
    assert report.status == "failed"
    assert report.error_message and "types" in report.error_message
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id


def test_snapshot_compares_retained_and_candidate_schemas(tmp_path: Path) -> None:
    """Compare parsed schemas without treating absent older datasets as mismatches."""
    settings = get_settings(tmp_path)
    imported = import_release(settings, source=Source())
    candidate = supported_schemas()
    candidate["types"] = {"type": "object"}
    del candidate["groups"]
    with open_static_snapshot(settings) as snapshot:
        comparison = snapshot.schema_compatibility(candidate)
        assert comparison.changed == ("types",)
        assert comparison.missing == ("groups",)
        assert "marketGroups" in comparison.matched
    with pytest.raises(RuntimeError, match="closed"):
        snapshot.schema_compatibility(candidate)

    imported.database.chmod(0o644)
    with sqlite3.connect(imported.database) as connection:
        connection.execute(
            "DELETE FROM dataset_schemas WHERE dataset NOT IN ('types', 'marketGroups')"
        )
        connection.execute("UPDATE release_metadata SET model_version=1")
        connection.execute("PRAGMA user_version=1")
    with open_static_snapshot(settings) as snapshot:
        comparison = snapshot.schema_compatibility(candidate)
        assert comparison.changed == ("types",)
        assert comparison.missing == ()
        assert comparison.matched == ("marketGroups",)
    newer = import_release(settings, source=Source(release_id="newer"))
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == newer.generation_id


def test_numeric_schema_value_is_rejected_and_active_generation_remains(
    tmp_path: Path,
) -> None:
    """Treat False and 0 as different schema values in preflight and import."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    candidate = Source(release_id="invalid")
    candidate.schemas["types"]["additionalProperties"] = 0
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.schema_compatibility(candidate.schemas).changed == ("types",)
    with pytest.raises(ValueError, match="Unsupported static schemas.*types"):
        import_release(settings, source=candidate)
    report = next(
        entry
        for entry in list_import_reports(settings)
        if entry.source_release_id == "invalid"
    )
    assert report.status == "failed"
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
        assert snapshot.type(34).name == "Mineral"


def test_import_accepts_new_supported_schema_and_retains_previous_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A supported new schema does not require the old schema to match."""
    from pfmsoft.eve_argus.static import metadata

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    old_contents = first.database.read_bytes()
    newer = Source(release_id="newer", build_number=3857799)
    newer.schemas["types"]["$comment"] = "Updated supported schema"
    monkeypatch.setattr(metadata, "supported_schemas", lambda: newer.schemas)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.schema_compatibility(newer.schemas).changed == ("types",)
        with pytest.raises(ValueError, match="types.*import"):
            snapshot.type(34)
    imported = import_release(settings, source=newer)
    assert imported.generation_id != first.generation_id
    assert first.database.read_bytes() == old_contents
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == imported.generation_id
        assert snapshot.release_id == newer.release_id
    with pytest.raises(ValueError, match="types.*import"):
        select_release(settings, generation_id=first.generation_id)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == imported.generation_id


@pytest.mark.parametrize("dataset", ["types", "blueprints"])
def test_import_rejects_supported_schema_fields_without_converter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dataset: str
) -> None:
    """Do not publish an upgraded schema whose fields would be silently dropped."""
    from pfmsoft.eve_argus.static import active_generation, metadata

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    old_contents = first.database.read_bytes()
    newer = Source(release_id="newer", build_number=3857799)
    properties = newer.schemas[dataset]["properties"]
    assert isinstance(properties, dict)
    properties["unhandledField"] = {"type": "string"}
    if newer.data[dataset]:
        newer.data[dataset][0]["unhandledField"] = "important"
    monkeypatch.setattr(metadata, "supported_schemas", lambda: newer.schemas)

    with pytest.raises(ValueError, match=rf"{dataset}.*unhandledField"):
        import_release(settings, source=newer)
    assert active_generation(settings).generation_id == first.generation_id
    assert first.database.read_bytes() == old_contents
    report = next(
        entry
        for entry in list_import_reports(settings)
        if entry.source_release_id == "newer"
    )
    assert report.status == "failed"
    assert report.error_message and "unhandledField" in report.error_message


def test_import_does_not_depend_on_validity_of_previous_schema(tmp_path: Path) -> None:
    """A new supported import does not read or overwrite the old schema."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    first.database.chmod(0o644)
    with sqlite3.connect(first.database) as connection:
        connection.execute(
            "UPDATE dataset_schemas SET schema_hash='invalid' WHERE dataset='types'"
        )
    old_contents = first.database.read_bytes()
    imported = import_release(settings, source=Source(release_id="newer"))
    assert first.database.read_bytes() == old_contents
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == imported.generation_id


def test_failed_supported_schema_upgrade_preserves_previous_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the old generation selected when the new import fails validation."""
    from pfmsoft.eve_argus.static import active_generation, metadata

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    old_contents = first.database.read_bytes()
    newer = Source(release_id="newer")
    newer.schemas["types"]["$comment"] = "Updated supported schema"
    newer.data["types"][0]["groupID"] = 99999
    monkeypatch.setattr(metadata, "supported_schemas", lambda: newer.schemas)
    with pytest.raises(ValueError, match="unresolved record relationships"):
        import_release(settings, source=newer)
    assert active_generation(settings).generation_id == first.generation_id
    assert first.database.read_bytes() == old_contents
    assert any(report.status == "failed" for report in list_import_reports(settings))


def test_missing_source_schema_reports_release_and_preserves_active(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Treat a missing supported schema as an incompatible candidate."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    source = Source(release_id="later", build_number=3857799)
    original_schema = source.schema

    def schema(dataset: str) -> dict[str, object]:
        if dataset == "types":
            raise SourceDatasetNotFoundError(dataset)
        return original_schema(dataset)

    monkeypatch.setattr(source, "schema", schema)
    with pytest.raises(ValueError, match="later.*3857799.*missing=.*types"):
        import_release(settings, source=source)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
    failed = next(
        report for report in list_import_reports(settings) if report.status == "failed"
    )
    assert failed.error_message and "20261217T111834Z" in failed.error_message


@pytest.mark.parametrize("missing", ["schema", "records"])
def test_source_neutral_missing_dataset_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    """Record missing datasets without coupling sources to Eve-SD exceptions."""
    from pfmsoft.eve_argus.static import SourceDatasetNotFoundError

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    source = Source(release_id="later")
    if missing == "schema":
        original_schema = source.schema

        def schema(dataset: str) -> dict[str, object]:
            if dataset == "types":
                raise SourceDatasetNotFoundError(dataset)
            return original_schema(dataset)

        monkeypatch.setattr(source, "schema", schema)
        expected = ValueError
    else:
        original_records = source.records

        def records(dataset: str) -> Iterable[Mapping[str, object]]:
            if dataset == "types":
                raise SourceDatasetNotFoundError(dataset)
            return original_records(dataset)

        monkeypatch.setattr(source, "records", records)
        expected = SourceDatasetNotFoundError

    with pytest.raises(expected, match="types"):
        import_release(settings, source=source)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
    failed = next(
        report for report in list_import_reports(settings) if report.status == "failed"
    )
    assert failed.source_release_id == "later"
    assert failed.error_message and "types" in failed.error_message


def test_source_neutral_failure_and_cleanup_error_are_both_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preserve both failures and keep the previous generation active."""
    from pfmsoft.eve_argus.static import (
        SourceDatasetNotFoundError,
        import_from_source,
    )

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    source = Source(release_id="later")
    original_records = source.records

    def records(dataset: str) -> Iterable[Mapping[str, object]]:
        if dataset == "types":
            raise SourceDatasetNotFoundError("missing types")
        return original_records(dataset)

    @contextmanager
    def owned_source() -> Generator[Source]:
        try:
            yield source
        finally:
            raise OSError("cleanup failed")

    monkeypatch.setattr(source, "records", records)
    with pytest.raises(RuntimeError, match="missing types.*cleanup failed"):
        import_from_source(settings, source=owned_source())
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
    failed = next(
        report for report in list_import_reports(settings) if report.status == "failed"
    )
    assert failed.error_message == "missing types"


def test_import_report_summaries_include_counts_without_individual_fallbacks(
    tmp_path: Path,
) -> None:
    """Inspect one or all attempts using grouped diagnostics only."""
    from pfmsoft.eve_argus.static import (
        import_report_summary,
        list_import_report_summaries,
    )

    settings = get_settings(tmp_path)
    imported = import_release(settings, source=Source())
    broken = Source(release_id="broken")
    broken.schemas["types"] = {"type": "object"}
    with pytest.raises(ValueError):
        import_release(settings, source=broken)

    full = import_report(settings, import_id=imported.import_id)
    summary = import_report_summary(settings, import_id=imported.import_id)
    assert summary.import_id == full.import_id
    assert summary.generation_id == full.generation_id
    assert summary.dataset_counts == full.dataset_counts
    assert summary.fallback_counts == full.fallback_counts
    assert not hasattr(summary, "fallbacks")
    summaries = list_import_report_summaries(settings)
    assert len(summaries) == 2
    failed = next(item for item in summaries if item.status == "failed")
    assert failed.source_release_id == "broken"
    assert failed.error_message
    with pytest.raises(LookupError, match="missing"):
        import_report_summary(settings, import_id="missing")


def test_failed_relationship_reports_the_affected_record(tmp_path: Path) -> None:
    """Keep the previous generation and report the broken relationship."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    broken = Source(release_id="later")
    broken.data["types"][0]["groupID"] = 999

    with pytest.raises(ValueError, match=r"types.*34.*groups"):
        import_release(settings, source=broken)

    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
    failed = next(
        report for report in list_import_reports(settings) if report.status == "failed"
    )
    assert failed.source_release_id == "later"
    assert failed.error_message and all(
        item in failed.error_message for item in ("types", "34", "groups")
    )


@pytest.mark.parametrize("dataset", ["types", "marketGroups", "groups"])
def test_import_rejects_unexpected_source_fields(tmp_path: Path, dataset: str) -> None:
    """Do not publish records after silently dropping unknown source fields."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    source = Source(release_id="later")
    source.data[dataset][0]["unexpectedField"] = "value"

    with pytest.raises(ValueError, match=f"{dataset}.*unexpectedField"):
        import_release(settings, source=source)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
    failed = next(
        report for report in list_import_reports(settings) if report.status == "failed"
    )
    assert failed.error_message and "unexpectedField" in failed.error_message


@pytest.mark.parametrize(
    ("dataset", "record", "field"),
    [
        ("types", {"typeID": 40, "groupID": 1, "name": {"en": "Test"}}, "published"),
        ("types", {"typeID": 40, "groupID": 1, "name": {"en": "Test"}}, "volume"),
        ("metaGroups", {"metaGroupID": 2, "name": {"en": "Test"}}, "color"),
        ("metaGroups", {"metaGroupID": 2, "name": {"en": "Test"}}, "iconSuffix"),
    ],
)
def test_import_rejects_null_optional_values(
    tmp_path: Path, dataset: str, record: dict[str, object], field: str
) -> None:
    """Distinguish absent optional fields from invalid null source values."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data[dataset] = [record | {field: None}]
    with pytest.raises(ValueError, match=field):
        import_release(settings, source=source)
    (failed,) = list_import_reports(settings)
    assert failed.status == "failed"
    assert failed.error_message and field in failed.error_message


@pytest.mark.parametrize(
    "field",
    [
        "position2D",
        "securityClass",
        "visualEffect",
        "disallowedAnchorCategories",
        "disallowedAnchorGroups",
    ],
)
def test_import_rejects_null_optional_system_values(tmp_path: Path, field: str) -> None:
    """Reject explicit nulls in optional compound and string map fields."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data["mapSolarSystems"] = [
        {
            "solarSystemID": 300,
            "constellationID": 201,
            "regionID": 100,
            "name": {"en": "System"},
            "planetIDs": [],
            "stargateIDs": [],
            "position": {"x": 0, "y": 0, "z": 0},
            "radius": 0,
            "securityStatus": 0,
            field: None,
        }
    ]
    with pytest.raises(ValueError, match=field):
        import_release(settings, source=source)


def test_import_does_not_replace_existing_generation_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A generation-ID collision must not overwrite an immutable release."""
    from pfmsoft.eve_argus.static import importer

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    before = first.database.read_bytes()
    identifiers = iter((uuid4(), UUID(first.generation_id)))
    monkeypatch.setattr(importer, "uuid4", lambda: next(identifiers))
    changed = Source()
    changed.data["types"][0]["name"] = {"en": "Replacement"}

    with pytest.raises(FileExistsError):
        import_release(settings, source=changed)
    assert first.database.read_bytes() == before
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
        assert snapshot.type(34).name == "Mineral"


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE release_metadata SET release_id='other'",
        "UPDATE release_metadata SET build_number=999",
        "UPDATE release_metadata SET tenant='other'",
        "UPDATE release_metadata SET source_content_hash='other'",
        "UPDATE release_metadata SET model_version=5",
        "UPDATE release_metadata SET derivation_version=999",
        "DELETE FROM release_metadata",
    ],
)
def test_snapshot_rejects_mismatched_release_identity(
    tmp_path: Path, statement: str
) -> None:
    """Never label a replaced or inconsistent file as the selected generation."""
    settings = get_settings(tmp_path)
    imported = import_release(settings, source=Source())
    imported.database.chmod(0o644)
    with sqlite3.connect(imported.database) as connection:
        connection.execute(statement)
    with pytest.raises(ValueError, match="metadata mismatch"):
        with open_static_snapshot(settings):
            pytest.fail("Opened a snapshot with mismatched release metadata")


def test_same_release_replacement_and_rollback(tmp_path: Path) -> None:
    """Different generations preserve old files and allow offline rollback."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    source = Source()
    source.data["types"][0]["name"] = {"en": "Changed"}
    second = import_release(settings, source=source)
    assert first.generation_id != second.generation_id
    assert first.database.is_file() and second.database.is_file()
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "Changed"
    rollback_release(settings, generation_id=first.generation_id)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "Mineral"


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("UPDATE release_metadata SET build_number=999", "metadata"),
        (
            "DELETE FROM type_translations WHERE type_id=34 AND language='de'",
            "translation",
        ),
        (
            "DELETE FROM market_group_paths WHERE market_group_id=20",
            "market.group path",
        ),
        ("UPDATE types SET group_id=999 WHERE type_id=34", "relationship"),
        (
            "UPDATE dataset_schemas SET schema_hash='invalid' WHERE dataset='types'",
            "schema",
        ),
    ],
)
def test_rollback_rejects_invalid_generation(
    tmp_path: Path, statement: str, message: str
) -> None:
    """Keep the current generation active when retained content is invalid."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    second = import_release(settings, source=Source())
    first.database.chmod(0o644)
    with sqlite3.connect(first.database) as connection:
        connection.execute(statement)

    with pytest.raises(ValueError, match=message):
        rollback_release(settings, generation_id=first.generation_id)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == second.generation_id


@pytest.mark.parametrize(
    "broken",
    [
        "cycle",
        "missing-parent",
        "invalid-type",
        "missing-group",
        "missing-category",
        "missing-meta",
        "invalid-color",
    ],
)
def test_import_rejects_broken_relationships(tmp_path: Path, broken: str) -> None:
    """Never publish unusable derived paths or invalid record values."""
    source = Source()
    if broken == "cycle":
        source.data["marketGroups"][0]["parentGroupID"] = 20
    elif broken == "missing-parent":
        source.data["marketGroups"][0]["parentGroupID"] = 999
    elif broken == "invalid-type":
        source.data["types"][0]["published"] = "yes"
    elif broken == "missing-group":
        source.data["types"][0]["groupID"] = 999
    elif broken == "missing-category":
        source.data["groups"][0]["categoryID"] = 999
    elif broken == "missing-meta":
        source.data["types"][0]["metaGroupID"] = 999
    else:
        source.data["metaGroups"].append(
            {"metaGroupID": 1, "name": {"en": "Bad"}, "color": {"r": 1, "g": 2}}
        )
    with pytest.raises(ValueError):
        import_release(get_settings(tmp_path), source=source)
    with pytest.raises(LookupError, match="active"):
        with open_static_snapshot(get_settings(tmp_path)):
            pass


def test_capture_language_and_missing_read(tmp_path: Path) -> None:
    """Use captured application language and never initialize while reading."""
    settings = get_settings(tmp_path)
    with pytest.raises(FileNotFoundError):
        with open_static_snapshot(settings):
            pass
    assert not (tmp_path / "static").exists()
    import_release(settings, source=Source())
    (tmp_path / "config.toml").write_text('language = "de"\n', encoding="utf-8")
    german: EveArgusSettings = get_settings(tmp_path)
    with open_static_snapshot(german) as snapshot:
        assert snapshot.type(34).name == "Mineral DE"
        assert snapshot.type(34, language="en").name == "Mineral"


@pytest.mark.parametrize("stage", ["registration", "activation", "report", "fallbacks"])
def test_publication_failure_is_atomic(tmp_path: Path, stage: str) -> None:
    """Roll back registration, activation and completion if any catalog write fails."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    paths = StaticSettings.from_application(settings)
    trigger = {
        "registration": "BEFORE INSERT ON releases",
        "activation": "BEFORE UPDATE ON active_release",
        "report": "BEFORE UPDATE OF status ON import_reports WHEN NEW.status='completed'",
        "fallbacks": (
            "BEFORE INSERT ON import_fallbacks WHEN "
            "(SELECT status FROM import_reports WHERE import_id=NEW.import_id)='completed'"
        ),
    }[stage]
    with open_database(paths.catalog, read_only=False) as catalog:
        catalog.execute(
            f"CREATE TRIGGER fail_publication {trigger} "
            "BEGIN SELECT RAISE(ABORT, 'injected publication failure'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="injected publication failure"):
        import_release(settings, source=Source())
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
    with open_database(paths.catalog) as catalog:
        assert catalog.execute("SELECT COUNT(*) FROM releases").fetchone()[0] == 1
        assert catalog.execute("PRAGMA foreign_key_check").fetchone() is None
    assert len(tuple(paths.releases.glob("*.sqlite"))) == 2
    failed = next(
        report for report in list_import_reports(settings) if report.status == "failed"
    )
    assert failed.generation_id is None
    assert failed.dataset_counts == {
        "marketGroups": 2,
        "types": 4,
        "groups": 1,
        "categories": 1,
        "metaGroups": 0,
        "mapRegions": 0,
        "mapSolarSystems": 0,
        "industryActivities": 0,
        "typeMaterials": 0,
        "blueprints": 0,
    }
    assert len(failed.fallbacks) == 48
    assert failed.error_message == "injected publication failure"


def test_file_publication_failure_keeps_staging_and_active(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retain failed prepared data for explicit recovery without changing activation."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())

    def fail_link(self: Path, target: Path) -> None:
        raise OSError("injected file publication failure")

    monkeypatch.setattr(Path, "hardlink_to", fail_link)
    with pytest.raises(OSError, match="injected file publication failure"):
        import_release(settings, source=Source())
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
    paths = StaticSettings.from_application(settings)
    assert len(tuple(paths.staging.glob("*.sqlite"))) == 1
    failed = next(
        report for report in list_import_reports(settings) if report.status == "failed"
    )
    assert failed.generation_id is None
    assert len(failed.fallbacks) == 48


def test_staging_unlink_failure_preserves_both_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep both unregistered links visible when staging cleanup fails."""
    from pfmsoft.eve_argus.static import recover_imports

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    paths = StaticSettings.from_application(settings)
    original_unlink = Path.unlink

    def fail_staging_unlink(self: Path, missing_ok: bool = False) -> None:
        if self.parent == paths.staging:
            raise OSError("injected staging unlink failure")
        original_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fail_staging_unlink)
    with pytest.raises(OSError, match="injected staging unlink failure"):
        import_release(settings, source=Source())
    report = recover_imports(settings)
    assert len(report.staging_entries) == 1
    assert len(report.unregistered_entries) == 1
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id


def test_source_read_failure_retains_partial_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Record official source failures instead of leaving attempts in progress."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    source = Source()

    def records(dataset: str) -> Iterable[Mapping[str, object]]:
        if dataset == "types":
            raise OSError("injected source failure")
        return source.data[dataset]

    monkeypatch.setattr(source, "records", records)
    with (
        caplog.at_level(logging.INFO, logger="pfmsoft.eve_argus.static.importer"),
        pytest.raises(OSError, match="injected source failure"),
    ):
        import_release(settings, source=source)
    failed = next(
        report for report in list_import_reports(settings) if report.status == "failed"
    )
    assert failed.error_message == "injected source failure"
    assert failed.dataset_counts == {
        "marketGroups": 2,
        "types": 0,
        "groups": 0,
        "categories": 0,
        "metaGroups": 0,
        "mapRegions": 0,
        "mapSolarSystems": 0,
        "industryActivities": 0,
        "typeMaterials": 0,
        "blueprints": 0,
    }
    assert len(failed.fallbacks) == 20
    assert sum(item.count for item in failed.fallback_counts) == 20
    assert "failed: 20 translation fallbacks (20 English, 0 Undefined)" in caplog.text
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id


def test_duplicate_source_ids_preserve_failure_report(tmp_path: Path) -> None:
    """Keep record-constraint failures from colliding with fallback report keys."""
    settings = get_settings(tmp_path)
    source = Source()
    source.data["types"].append(source.data["types"][0].copy())
    with pytest.raises(sqlite3.IntegrityError, match="types.type_id"):
        import_release(settings, source=source)
    (failed,) = list_import_reports(settings)
    assert failed.status == "failed"
    assert failed.generation_id is None
    assert failed.error_message and "types.type_id" in failed.error_message
    assert len(failed.fallbacks) == 48


def test_maintenance_lock_rejects_another_attempt(tmp_path: Path) -> None:
    """Reject overlapping maintenance and release the lock after normal exit."""
    settings = get_settings(tmp_path)
    with maintenance(settings):
        with pytest.raises(RuntimeError, match="already running"):
            import_release(settings, source=Source())
    assert list_import_reports(settings) == ()
    result = import_release(settings, source=Source())
    assert import_report(settings, import_id=result.import_id).status == "completed"


def test_offline_recovery_marks_interrupted_and_preserves_orphans(
    tmp_path: Path,
) -> None:
    """Keep the active release and files while surfacing unfinished work."""
    from pfmsoft.eve_argus.static import recover_imports

    settings = get_settings(tmp_path)
    imported = import_release(settings, source=Source())
    paths = StaticSettings.from_application(settings)
    paths.staging.mkdir(exist_ok=True)
    staged = paths.staging / "interrupted.sqlite"
    orphan = paths.releases / "unregistered.sqlite"
    staged.write_text("staged", encoding="utf-8")
    orphan.write_text("finalized", encoding="utf-8")
    with open_database(paths.catalog, read_only=False) as catalog:
        catalog.execute(
            "INSERT INTO import_reports "
            "(import_id, source_release_id, source_build_number, tenant, started_at, status) "
            "VALUES ('interrupted', 'source', 1, 'tranquility', '2026-01-01', 'in_progress')"
        )
    recovered = recover_imports(settings)
    assert recovered.interrupted_import_ids == ("interrupted",)
    assert recovered.staging_entries == (staged,)
    assert recovered.unregistered_entries == (orphan,)
    assert staged.read_text(encoding="utf-8") == "staged"
    assert orphan.read_text(encoding="utf-8") == "finalized"
    report = import_report(settings, import_id="interrupted")
    assert report.status == "failed"
    assert (
        report.error_message is not None
        and "interrupted" in report.error_message.lower()
    )
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == imported.generation_id
    again = recover_imports(settings)
    assert again.interrupted_import_ids == ()
    assert again.staging_entries == (staged,)
    assert again.unregistered_entries == (orphan,)


def test_recovery_requires_existing_catalog_and_exclusive_maintenance(
    tmp_path: Path,
) -> None:
    """Recovery must not initialize a missing catalog or race another operation."""
    from pfmsoft.eve_argus.static import recover_imports

    settings = get_settings(tmp_path)
    with pytest.raises(LookupError, match="catalog"):
        recover_imports(settings)
    assert not StaticSettings.from_application(settings).root.exists()
    with maintenance(settings):
        with pytest.raises(RuntimeError, match="already running"):
            recover_imports(settings)


def test_recovery_failure_preserves_interrupted_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Do not report an interrupted attempt as recovered when finalization fails."""
    from pfmsoft.eve_argus.static import catalog, recover_imports

    settings = get_settings(tmp_path)
    with (
        maintenance(settings) as paths,
        open_database(paths.catalog, read_only=False) as connection,
    ):
        connection.execute(
            "INSERT INTO import_reports (import_id, started_at, status) "
            "VALUES ('unfinished', '2026-01-01', 'in_progress')"
        )

    def fail() -> str:
        raise RuntimeError("recovery failed")

    monkeypatch.setattr(catalog, "timestamp", fail)
    with pytest.raises(RuntimeError, match="recovery failed"):
        recover_imports(settings)
    assert import_report(settings, import_id="unfinished").status == "in_progress"


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        ("metadata", "metadata"),
        ("foreign-key", "relationship"),
        ("path", "market.group path"),
        ("translation", "translation"),
        ("schema", "schema"),
    ],
)
def test_validate_generation_detects_corruption(
    tmp_path: Path, damage: str, message: str
) -> None:
    """Validation detects corrupt generation content without changing activation."""
    from pfmsoft.eve_argus.static import validate_generation

    settings = get_settings(tmp_path)
    imported = import_release(settings, source=Source())
    valid = validate_generation(settings, generation_id=imported.generation_id)
    assert valid.generation_id == imported.generation_id
    assert valid.release_id == imported.source_release_id
    assert valid.model_version == 6
    assert "blueprints" in valid.datasets
    imported.database.chmod(0o644)
    with sqlite3.connect(imported.database) as connection:
        if damage == "metadata":
            connection.execute("UPDATE release_metadata SET build_number=999")
        elif damage == "foreign-key":
            connection.execute("UPDATE types SET group_id=999 WHERE type_id=34")
        elif damage == "path":
            connection.execute(
                "DELETE FROM market_group_paths WHERE market_group_id=20"
            )
        elif damage == "translation":
            connection.execute(
                "DELETE FROM type_translations WHERE type_id=34 AND language='de'"
            )
        else:
            connection.execute(
                "UPDATE dataset_schemas SET schema_hash='invalid' WHERE dataset='types'"
            )
    with pytest.raises(ValueError, match=message):
        validate_generation(settings, generation_id=imported.generation_id)
    with open_database(StaticSettings.from_application(settings).catalog) as catalog:
        assert (
            catalog.execute("SELECT generation_id FROM active_release").fetchone()[0]
            == imported.generation_id
        )


def test_validate_missing_catalog_or_generation_does_not_initialize(
    tmp_path: Path,
) -> None:
    """Validation never creates storage or accepts an unknown generation."""
    from pfmsoft.eve_argus.static import validate_generation

    settings = get_settings(tmp_path)
    with pytest.raises((LookupError, sqlite3.Error)):
        validate_generation(settings, generation_id="missing")
    assert not StaticSettings.from_application(settings).root.exists()
    import_release(settings, source=Source())
    with pytest.raises(LookupError, match="missing"):
        validate_generation(settings, generation_id="missing")


def test_activation_does_not_initialize_missing_catalog(tmp_path: Path) -> None:
    """Activation needs an existing catalog and must not create one on failure."""
    settings = get_settings(tmp_path)
    with pytest.raises(LookupError, match="catalog"):
        select_release(settings, generation_id="missing")
    assert not StaticSettings.from_application(settings).root.exists()


@pytest.mark.parametrize(
    ("version", "datasets"),
    [
        (1, ("marketGroups", "types")),
        (2, ("marketGroups", "types", "groups", "categories", "metaGroups")),
        (
            3,
            (
                "marketGroups",
                "types",
                "groups",
                "categories",
                "metaGroups",
                "mapRegions",
                "mapSolarSystems",
            ),
        ),
        (
            4,
            (
                "marketGroups",
                "types",
                "groups",
                "categories",
                "metaGroups",
                "mapRegions",
                "mapSolarSystems",
                "industryActivities",
            ),
        ),
        (
            5,
            (
                "marketGroups",
                "types",
                "groups",
                "categories",
                "metaGroups",
                "mapRegions",
                "mapSolarSystems",
                "industryActivities",
                "typeMaterials",
            ),
        ),
    ],
)
def test_validate_retained_older_formats_without_activating_them(
    tmp_path: Path, version: int, datasets: tuple[str, ...]
) -> None:
    """Keep older models inspectable but reject activation when datasets are missing."""
    from pfmsoft.eve_argus.static import validate_generation

    settings = get_settings(tmp_path)
    imported = import_release(settings, source=Source())
    imported.database.chmod(0o644)
    with sqlite3.connect(imported.database) as connection:
        placeholders = ", ".join("?" for _ in datasets)
        connection.execute(
            f"DELETE FROM dataset_schemas WHERE dataset NOT IN ({placeholders})",
            datasets,
        )
        connection.execute("UPDATE release_metadata SET model_version=?", (version,))
        connection.execute(f"PRAGMA user_version={version}")
    report = validate_generation(settings, generation_id=imported.generation_id)
    assert report.model_version == version
    assert set(report.datasets) == set(datasets)
    assert "blueprints" not in report.datasets
    newer = import_release(settings, source=Source())
    with pytest.raises(ValueError, match="missing=.*import"):
        rollback_release(settings, generation_id=imported.generation_id)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == newer.generation_id


def test_prune_retained_generation_preserves_import_report(tmp_path: Path) -> None:
    """Remove only a selected inactive generation and retain its provenance."""
    from pfmsoft.eve_argus.static import prune_generation

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    second = import_release(settings, source=Source())
    before = import_report(settings, import_id=first.import_id)
    result = prune_generation(settings, generation_id=first.generation_id)
    assert result.generation_id == first.generation_id
    assert not first.database.exists()
    assert second.database.is_file()
    after = import_report(settings, import_id=first.import_id)
    assert after.status == "completed"
    assert after.generation_id is None
    assert after.retired_generation_id == first.generation_id
    assert after.dataset_counts == before.dataset_counts
    assert after.fallbacks == before.fallbacks
    assert after.fallback_counts == before.fallback_counts
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == second.generation_id
    with pytest.raises(LookupError, match=first.generation_id):
        select_release(settings, generation_id=first.generation_id)


def test_prune_refuses_active_missing_and_unsafe_paths(tmp_path: Path) -> None:
    """Never remove an active generation or an unsafe catalog path."""
    from pfmsoft.eve_argus.static import prune_generation

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    second = import_release(settings, source=Source())
    with pytest.raises(ValueError, match="active"):
        prune_generation(settings, generation_id=second.generation_id)
    with pytest.raises(LookupError, match="missing"):
        prune_generation(settings, generation_id="missing")
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog, read_only=False) as catalog:
        catalog.execute(
            "UPDATE releases SET database_path='../outside.sqlite' WHERE generation_id=?",
            (first.generation_id,),
        )
    with pytest.raises(ValueError, match="path"):
        prune_generation(settings, generation_id=first.generation_id)
    assert first.database.exists()
    assert second.database.exists()


def test_prune_failed_unlink_is_reported_as_recoverable_orphan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unlink failure surfaces and leaves a visible unregistered file."""
    from pfmsoft.eve_argus.static import catalog, prune_generation, recover_imports

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    second = import_release(settings, source=Source())

    def fail(_path: str, *, dir_fd: int) -> None:
        raise OSError("unlink failed")

    monkeypatch.setattr(catalog.os, "unlink", fail)
    with pytest.raises(OSError, match="unlink failed"):
        prune_generation(settings, generation_id=first.generation_id)
    assert first.database.exists()
    assert first.database in recover_imports(settings).unregistered_entries
    report = import_report(settings, import_id=first.import_id)
    assert report.retired_generation_id == first.generation_id
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == second.generation_id


def test_prune_refuses_symlinked_release_file(tmp_path: Path) -> None:
    """Do not follow or unlink a symlink posing as a retained generation."""
    from pfmsoft.eve_argus.static import prune_generation

    settings = get_settings(tmp_path)
    active = import_release(settings, source=Source())
    paths = StaticSettings.from_application(settings)
    link = paths.releases / "linked.sqlite"
    link.symlink_to(active.database)
    with open_database(paths.catalog, read_only=False) as catalog:
        catalog.execute(
            "INSERT INTO releases VALUES ('linked', 'source', 1, 'tranquility', "
            "'linked.sqlite', 'hash', 'today')"
        )
    with pytest.raises(ValueError, match="path"):
        prune_generation(settings, generation_id="linked")
    assert link.is_symlink()
    assert active.database.is_file()


def test_prune_upgrades_catalog_one_without_losing_reports(tmp_path: Path) -> None:
    """Upgrade an older catalog only during explicit offline pruning."""
    from pfmsoft.eve_argus.static import import_report_summary, prune_generation

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    import_release(settings, source=Source())
    paths = StaticSettings.from_application(settings)
    with sqlite3.connect(paths.catalog) as catalog:
        catalog.execute("ALTER TABLE import_reports DROP COLUMN retired_generation_id")
        catalog.execute("PRAGMA user_version=1")
    assert (
        import_report(settings, import_id=first.import_id).retired_generation_id is None
    )
    assert (
        import_report_summary(settings, import_id=first.import_id).retired_generation_id
        is None
    )
    prune_generation(settings, generation_id=first.generation_id)
    assert (
        import_report(settings, import_id=first.import_id).retired_generation_id
        == first.generation_id
    )
    assert (
        import_report_summary(settings, import_id=first.import_id).retired_generation_id
        == first.generation_id
    )
    with open_database(paths.catalog) as catalog:
        assert catalog.execute("PRAGMA user_version").fetchone()[0] == 2


def test_prune_catalog_failure_does_not_remove_file_or_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Roll back provenance and schema updates before attempting file removal."""
    from pfmsoft.eve_argus.static import catalog, prune_generation

    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    import_release(settings, source=Source())
    paths = StaticSettings.from_application(settings)
    with sqlite3.connect(paths.catalog) as connection:
        connection.execute(
            "ALTER TABLE import_reports DROP COLUMN retired_generation_id"
        )
        connection.execute("PRAGMA user_version=1")
        connection.execute(
            "CREATE TRIGGER reject_prune BEFORE DELETE ON releases "
            "BEGIN SELECT RAISE(ABORT, 'prune denied'); END"
        )
    unlink = Mock()
    monkeypatch.setattr(catalog.os, "unlink", unlink)
    with pytest.raises(sqlite3.IntegrityError, match="prune denied"):
        prune_generation(settings, generation_id=first.generation_id)
    unlink.assert_not_called()
    assert first.database.is_file()
    report = import_report(settings, import_id=first.import_id)
    assert report.generation_id == first.generation_id
    with open_database(paths.catalog) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1


def test_import_rejects_a_different_tenant(tmp_path: Path) -> None:
    """Never publish another tenant's data into the configured application."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    with pytest.raises(ValueError, match="tenant"):
        import_release(settings, source=Source(tenant="serenity"))
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == first.generation_id
    failed = next(
        report for report in list_import_reports(settings) if report.status == "failed"
    )
    assert failed.error_message and "serenity" in failed.error_message
    assert failed.dataset_counts == {
        "marketGroups": 0,
        "types": 0,
        "groups": 0,
        "categories": 0,
        "metaGroups": 0,
        "mapRegions": 0,
        "mapSolarSystems": 0,
        "industryActivities": 0,
        "typeMaterials": 0,
        "blueprints": 0,
    }
    assert failed.fallbacks == ()


def test_activation_and_reads_reject_mismatched_catalog_tenants(tmp_path: Path) -> None:
    """Do not select or read a catalog entry belonging to another tenant."""
    settings = get_settings(tmp_path)
    first = import_release(settings, source=Source())
    second = import_release(settings, source=Source())
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog, read_only=False) as catalog:
        catalog.execute(
            "UPDATE releases SET tenant='serenity' WHERE generation_id=?",
            (first.generation_id,),
        )
    with pytest.raises(ValueError, match="tenant"):
        select_release(settings, generation_id=first.generation_id)
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == second.generation_id
    with open_database(paths.catalog, read_only=False) as catalog:
        catalog.execute(
            "UPDATE releases SET tenant='serenity' WHERE generation_id=?",
            (second.generation_id,),
        )
    with pytest.raises(ValueError, match="tenant"):
        with open_static_snapshot(settings):
            pass


def test_configured_nondefault_tenant_can_import_and_read(tmp_path: Path) -> None:
    """Use resolved tenant configuration rather than hardcoding Tranquility."""
    settings = get_settings(tmp_path)
    child = settings.eve_link_settings.eve_sd_settings.application_directory
    child.mkdir(parents=True)
    (child / "config.toml").write_text(
        'default_tenant = "serenity"\n', encoding="utf-8"
    )
    settings = get_settings(tmp_path)
    result = import_release(settings, source=Source(tenant="serenity"))
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == result.generation_id
        assert snapshot.type(34).name == "Mineral"
