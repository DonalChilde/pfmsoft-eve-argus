"""Offline conversion of official source records into immutable Argus databases."""

import hashlib
import json
import logging
import math
import sqlite3
from collections.abc import Iterable, Mapping
from contextlib import AbstractContextManager
from typing import Protocol, cast
from uuid import uuid4

from pfmsoft.eve_sd.errors import DatasetNotFoundError, SdeError

from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.catalog import (
    ImportedRelease,
    maintenance,
    save_report,
    timestamp,
    write_report,
)
from pfmsoft.eve_argus.static.database import create_database, open_database
from pfmsoft.eve_argus.static.localization import prepare_translations
from pfmsoft.eve_argus.static.market_paths import market_group_id_paths
from pfmsoft.eve_argus.static.metadata import (
    SUPPORTED_DATASETS,
    SUPPORTED_SDE_BUILD_NUMBER,
    SUPPORTED_SDE_RELEASE_ID,
    check_schemas,
)
from pfmsoft.eve_argus.static.models import LANGUAGES, TranslationFallback
from pfmsoft.eve_argus.static.settings import validate_tenant

logger = logging.getLogger(__name__)

_SOURCE_ERRORS = (
    OSError,
    sqlite3.Error,
    SdeError,
    ValueError,
    TypeError,
    LookupError,
    RuntimeError,
    OverflowError,
)


def _log_fallback_summary(
    *, import_id: str, status: str, fallbacks: list[TranslationFallback]
) -> None:
    english = sum(item.outcome == "english" for item in fallbacks)
    undefined = sum(item.outcome == "undefined" for item in fallbacks)
    logger.info(
        "Static import %s %s: %d translation fallbacks (%d English, %d Undefined); "
        "details are in the import report.",
        import_id,
        status,
        len(fallbacks),
        english,
        undefined,
    )


class ReleaseSource(Protocol):
    """Pinned official source boundary, owned by the caller."""

    @property
    def release_id(self) -> str:
        """Pinned official release identity."""
        ...

    @property
    def build_number(self) -> int:
        """Pinned official build number."""
        ...

    @property
    def tenant(self) -> str:
        """Official source tenant."""
        ...

    def schema(self, dataset: str) -> dict[str, object]:
        """Read an official dataset schema from the pinned release."""
        ...

    def records(self, dataset: str) -> Iterable[Mapping[str, object]]:
        """Read raw records without generated source models."""
        ...


_GROUP_COLUMNS = {
    "market_group_id": "marketGroupID",
    "parent_group_id": "parentGroupID",
    "has_types": "hasTypes",
    "icon_id": "iconID",
}
_TYPE_COLUMNS = {
    "type_id": "typeID",
    "group_id": "groupID",
    "base_price": "basePrice",
    "capacity": "capacity",
    "faction_id": "factionID",
    "graphic_id": "graphicID",
    "icon_id": "iconID",
    "is_dynamic_type": "isDynamicType",
    "is_repackable": "isRepackable",
    "market_group_id": "marketGroupID",
    "mass": "mass",
    "meta_group_id": "metaGroupID",
    "meta_level": "metaLevel",
    "packaged_volume": "packagedVolume",
    "portion_size": "portionSize",
    "published": "published",
    "race_id": "raceID",
    "radius": "radius",
    "ship_tree_group_id": "shipTreeGroupID",
    "sound_id": "soundID",
    "tech_level": "techLevel",
    "variation_parent_type_id": "variationParentTypeID",
    "volume": "volume",
}
_CATEGORY_COLUMNS = {
    "category_id": "categoryID",
    "icon_id": "iconID",
    "published": "published",
}
_INVENTORY_GROUP_COLUMNS = {
    "group_id": "groupID",
    "category_id": "categoryID",
    "anchorable": "anchorable",
    "anchored": "anchored",
    "fittable_non_singleton": "fittableNonSingleton",
    "icon_id": "iconID",
    "published": "published",
    "use_base_price": "useBasePrice",
}
_META_GROUP_COLUMNS = {"meta_group_id": "metaGroupID", "icon_id": "iconID"}
_REGION_COLUMNS = {
    "region_id": "regionID",
    "faction_id": "factionID",
    "nebula_id": "nebulaID",
    "wormhole_class_id": "wormholeClassID",
}
_SOLAR_SYSTEM_COLUMNS = {
    "solar_system_id": "solarSystemID",
    "constellation_id": "constellationID",
    "region_id": "regionID",
    "border": "border",
    "corridor": "corridor",
    "faction_id": "factionID",
    "fringe": "fringe",
    "hub": "hub",
    "international": "international",
    "luminosity": "luminosity",
    "radius": "radius",
    "regional": "regional",
    "security_status": "securityStatus",
    "star_id": "starID",
    "wormhole_class_id": "wormholeClassID",
}
_DATASETS = {
    "marketGroups": (
        "market_groups",
        "market_group_translations",
        _GROUP_COLUMNS,
        "market_group_id",
        {"market_group_id", "has_types"},
        True,
    ),
    "types": (
        "types",
        "type_translations",
        _TYPE_COLUMNS,
        "type_id",
        {"type_id", "group_id"},
        True,
    ),
    "categories": (
        "categories",
        "category_translations",
        _CATEGORY_COLUMNS,
        "category_id",
        {"category_id", "published"},
        False,
    ),
    "groups": (
        "groups",
        "group_translations",
        _INVENTORY_GROUP_COLUMNS,
        "group_id",
        {"group_id", "category_id"},
        False,
    ),
    "metaGroups": (
        "meta_groups",
        "meta_group_translations",
        _META_GROUP_COLUMNS,
        "meta_group_id",
        {"meta_group_id"},
        True,
    ),
    "mapRegions": (
        "regions",
        "region_translations",
        _REGION_COLUMNS,
        "region_id",
        {"region_id", "nebula_id"},
        True,
    ),
    "mapSolarSystems": (
        "solar_systems",
        "solar_system_translations",
        _SOLAR_SYSTEM_COLUMNS,
        "solar_system_id",
        {
            "solar_system_id",
            "constellation_id",
            "region_id",
            "radius",
            "security_status",
        },
        False,
    ),
    "industryActivities": (
        "industry_activities",
        "",
        {"activity_id": "activityID"},
        "activity_id",
        {"activity_id"},
        False,
    ),
    "typeMaterials": (
        "type_materials",
        "",
        {"type_id": "typeID"},
        "type_id",
        {"type_id"},
        False,
    ),
    "blueprints": (
        "blueprints",
        "",
        {
            "blueprint_type_id": "blueprintTypeID",
            "max_production_limit": "maxProductionLimit",
        },
        "blueprint_type_id",
        {"blueprint_type_id", "max_production_limit"},
        False,
    ),
}
# Source fields stored outside the scalar column mapping.
_COMPLEX_FIELDS = {
    "marketGroups": {"name", "description"},
    "types": {"name", "description"},
    "categories": {"name"},
    "groups": {"name"},
    "metaGroups": {"name", "description", "color", "iconSuffix"},
    "mapRegions": {"name", "description", "position", "constellationIDs"},
    "mapSolarSystems": {
        "name",
        "position",
        "position2D",
        "planetIDs",
        "stargateIDs",
        "disallowedAnchorCategories",
        "disallowedAnchorGroups",
        "securityClass",
        "visualEffect",
    },
    "industryActivities": {"name", "description"},
    "typeMaterials": {"materials", "randomizedMaterials"},
    "blueprints": {"activities"},
}
_BOOLEANS = {
    "has_types",
    "is_dynamic_type",
    "is_repackable",
    "published",
    "anchorable",
    "anchored",
    "fittable_non_singleton",
    "use_base_price",
    "border",
    "corridor",
    "fringe",
    "hub",
    "international",
    "regional",
}
_NUMBERS = {
    "base_price",
    "capacity",
    "mass",
    "packaged_volume",
    "radius",
    "volume",
    "luminosity",
    "security_status",
}


def _values(
    record: Mapping[str, object],
    *,
    dataset: str,
    columns: Mapping[str, str],
    required: set[str],
    has_description: bool,
) -> dict[str, int | float | bool | None]:
    values: dict[str, int | float | bool | None] = {}
    for column, source_key in columns.items():
        value = record.get(source_key)
        if source_key not in record and column not in required:
            values[column] = None
        elif column in _BOOLEANS and type(value) is bool:
            values[column] = value
        elif column in _NUMBERS and type(value) in (int, float):
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"Invalid {dataset}.{source_key}: {value!r}")
            values[column] = float(value)
        elif column not in _BOOLEANS | _NUMBERS and type(value) is int:
            values[column] = value
        else:
            raise ValueError(f"Invalid {dataset}.{source_key}: {value!r}")
    if has_description:
        values["description_present"] = "description" in record
    return values


def _translations(
    record: Mapping[str, object],
    *,
    dataset: str,
    record_key: str,
    field: str,
    fallbacks: list[TranslationFallback],
) -> dict[str, str]:
    value = record.get(field)
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ValueError(f"Invalid {dataset} record {record_key}, field {field}")
    resolved, diagnostics = prepare_translations(
        value, dataset=dataset, record_key=record_key, field=field
    )
    fallbacks.extend(diagnostics)
    return dict(resolved)


def _map_values(
    record: Mapping[str, object], *, dataset: str
) -> dict[str, int | float | str | None]:
    result: dict[str, int | float | str | None] = {}
    positions = [("position", "position", ("x", "y", "z"), True)]
    arrays = [("constellationIDs", "constellation_ids", True)]
    if dataset == "mapSolarSystems":
        positions.append(("position2D", "position_2d", ("x", "y"), False))
        arrays = [
            ("planetIDs", "planet_ids", True),
            ("stargateIDs", "stargate_ids", True),
            ("disallowedAnchorCategories", "disallowed_anchor_categories", False),
            ("disallowedAnchorGroups", "disallowed_anchor_groups", False),
        ]
        for source_key, column in (
            ("securityClass", "security_class"),
            ("visualEffect", "visual_effect"),
        ):
            if source_key in record:
                value = record[source_key]
                if not isinstance(value, str):
                    raise ValueError(f"Invalid {dataset}.{source_key}: {value!r}")
                result[column] = value
            else:
                result[column] = None
    for source_key, prefix, dimensions, required in positions:
        value = record.get(source_key)
        if source_key not in record and not required:
            continue
        if not isinstance(value, dict) or set(value) != set(dimensions):
            raise ValueError(f"Invalid {dataset}.{source_key}: {value!r}")
        for dimension in dimensions:
            component = value[dimension]
            if type(component) not in (int, float) or not math.isfinite(component):
                raise ValueError(
                    f"Invalid {dataset}.{source_key}.{dimension}: {component!r}"
                )
            result[f"{prefix}_{dimension}"] = float(component)
    for source_key, column, required in arrays:
        value = record.get(source_key)
        if source_key not in record and not required:
            result[column] = None
        elif isinstance(value, list) and all(type(item) is int for item in value):
            result[column] = json.dumps(value, separators=(",", ":"))
        else:
            raise ValueError(f"Invalid {dataset}.{source_key}: {value!r}")
    return result


def _insert_type_materials(
    connection: sqlite3.Connection, *, record: Mapping[str, object], type_id: int
) -> None:
    for field, table, keys in (
        ("materials", "type_material_fixed", ("materialTypeID", "quantity")),
        (
            "randomizedMaterials",
            "type_material_randomized",
            ("materialTypeID", "quantityMin", "quantityMax"),
        ),
    ):
        if field == "randomizedMaterials" and field not in record:
            continue
        items = record.get(field)
        if not isinstance(items, list):
            raise ValueError(f"Invalid typeMaterials.{field}: {items!r}")
        for position, item in enumerate(items):
            if (
                not isinstance(item, dict)
                or set(item) != set(keys)
                or any(type(item[key]) is not int for key in keys)
            ):
                raise ValueError(f"Invalid typeMaterials.{field} item: {item!r}")
            connection.execute(
                f"INSERT INTO {table} VALUES ({', '.join('?' for _ in range(2 + len(keys)))})",
                (type_id, position, *(item[key] for key in keys)),
            )


def _insert_blueprint_activities(
    connection: sqlite3.Connection, *, record: Mapping[str, object], blueprint_id: int
) -> None:
    activities = record.get("activities")
    kinds = {
        "copying",
        "invention",
        "manufacturing",
        "reaction",
        "research_material",
        "research_time",
    }
    if not isinstance(activities, dict) or not activities.keys() <= kinds:
        raise ValueError(f"Invalid blueprints.activities: {activities!r}")
    for kind, activity in activities.items():
        fields = {"time", "materials", "skills"}
        if kind in {"invention", "manufacturing", "reaction"}:
            fields.add("products")
        if (
            not isinstance(activity, dict)
            or not activity.keys() <= fields
            or type(activity.get("time")) is not int
        ):
            raise ValueError(f"Invalid blueprints.{kind}: {activity!r}")
        connection.execute(
            "INSERT INTO blueprint_activities VALUES (?, ?, ?, ?, ?, ?)",
            (
                blueprint_id,
                kind,
                activity["time"],
                "materials" in activity,
                "products" in activity,
                "skills" in activity,
            ),
        )
        for field in ("materials", "products", "skills"):
            if field not in activity:
                continue
            items = activity[field]
            if not isinstance(items, list):
                raise ValueError(f"Invalid blueprints.{kind}.{field}: {items!r}")
            for position, item in enumerate(items):
                required = {"typeID", "level" if field == "skills" else "quantity"}
                optional = (
                    {"probability"}
                    if field == "products" and kind == "invention"
                    else set()
                )
                if (
                    not isinstance(item, dict)
                    or not required <= item.keys()
                    or not item.keys() <= required | optional
                    or any(type(item[key]) is not int for key in required)
                ):
                    raise ValueError(
                        f"Invalid blueprints.{kind}.{field} item: {item!r}"
                    )
                probability = item.get("probability")
                if "probability" in item and (
                    type(probability) not in (int, float)
                    or not math.isfinite(probability)
                ):
                    raise ValueError(f"Invalid blueprints probability: {probability!r}")
                values = (blueprint_id, kind, position, item["typeID"])
                if field == "products":
                    connection.execute(
                        "INSERT INTO blueprint_products VALUES (?, ?, ?, ?, ?, ?)",
                        (*values, item["quantity"], probability),
                    )
                else:
                    value = item["level" if field == "skills" else "quantity"]
                    connection.execute(
                        f"INSERT INTO blueprint_{field} VALUES (?, ?, ?, ?, ?)",
                        (*values, value),
                    )


def _insert_dataset(
    connection: sqlite3.Connection,
    *,
    source: ReleaseSource,
    dataset: str,
    allowed_fields: frozenset[str],
    counts: dict[str, int],
    fallbacks: list[TranslationFallback],
) -> str:
    table, translation_table, columns, identifier, required, has_description = (
        _DATASETS[dataset]
    )
    record_hashes: list[bytes] = []
    for record in source.records(dataset):
        unknown = record.keys() - allowed_fields
        if unknown:
            raise ValueError(f"Unexpected {dataset} record fields: {sorted(unknown)}")
        values = _values(
            record,
            dataset=dataset,
            columns=columns,
            required=required,
            has_description=has_description,
        )
        record_id = values[identifier]
        if dataset == "metaGroups":
            color = record.get("color")
            if "color" in record:
                if not isinstance(color, dict) or set(color) != {"r", "g", "b"}:
                    raise ValueError(f"Invalid metaGroups.color: {color!r}")
                for component in ("r", "g", "b"):
                    value = color[component]
                    if type(value) not in (int, float) or not math.isfinite(value):
                        raise ValueError(
                            f"Invalid metaGroups.color.{component}: {value!r}"
                        )
                    values[f"color_{component}"] = float(value)
            suffix = None
            if "iconSuffix" in record:
                value = record["iconSuffix"]
                if not isinstance(value, str):
                    raise ValueError(f"Invalid metaGroups.iconSuffix: {value!r}")
                suffix = value
        else:
            suffix = None
        insert_values: dict[str, int | float | bool | str | None] = dict(values)
        if dataset == "industryActivities":
            for field in ("name", "description"):
                value = record.get(field)
                if not isinstance(value, str):
                    raise ValueError(f"Invalid industryActivities.{field}: {value!r}")
                insert_values[field] = value
        if dataset == "typeMaterials":
            insert_values["randomized_present"] = "randomizedMaterials" in record
        if dataset == "metaGroups":
            insert_values["icon_suffix"] = suffix
        if dataset in {"mapRegions", "mapSolarSystems"}:
            insert_values.update(_map_values(record, dataset=dataset))
        connection.execute(
            f"INSERT INTO {table} ({', '.join(insert_values)}) "
            f"VALUES ({', '.join('?' for _ in insert_values)})",
            tuple(insert_values.values()),
        )
        if dataset == "typeMaterials":
            if not isinstance(record_id, int):
                raise ValueError(f"Invalid typeMaterials.typeID: {record_id!r}")
            _insert_type_materials(connection, record=record, type_id=record_id)
        if dataset == "blueprints":
            if not isinstance(record_id, int):
                raise ValueError(f"Invalid blueprints.blueprintTypeID: {record_id!r}")
            _insert_blueprint_activities(
                connection, record=record, blueprint_id=record_id
            )
        if dataset not in {"industryActivities", "typeMaterials", "blueprints"}:
            names = _translations(
                record,
                dataset=dataset,
                record_key=str(record_id),
                field="name",
                fallbacks=fallbacks,
            )
            descriptions = (
                _translations(
                    record,
                    dataset=dataset,
                    record_key=str(record_id),
                    field="description",
                    fallbacks=fallbacks,
                )
                if has_description and "description" in record
                else {}
            )
            if has_description:
                translation_rows = [
                    (record_id, language, names[language], descriptions.get(language))
                    for language in LANGUAGES
                ]
            else:
                translation_rows = [
                    (record_id, language, names[language]) for language in LANGUAGES
                ]
            placeholders = "?, ?, ?, ?" if has_description else "?, ?, ?"
            connection.executemany(
                f"INSERT INTO {translation_table} VALUES ({placeholders})",
                translation_rows,
            )
        counts[dataset] += 1
        record_hashes.append(
            hashlib.sha256(
                json.dumps(
                    dict(record), sort_keys=True, ensure_ascii=True, allow_nan=False
                ).encode()
            ).digest()
        )
    return hashlib.sha256(b"".join(sorted(record_hashes))).hexdigest()


def _derive_paths(connection: sqlite3.Connection) -> None:
    parents = {
        row["market_group_id"]: row["parent_group_id"]
        for row in connection.execute("SELECT * FROM market_groups")
    }
    for group_id, path in market_group_id_paths(parents).items():
        connection.executemany(
            "INSERT INTO market_group_paths VALUES (?, ?, ?)",
            [(group_id, position, ancestor) for position, ancestor in enumerate(path)],
        )


def _source_schemas(
    source: ReleaseSource, *, datasets: tuple[str, ...]
) -> dict[str, dict[str, object]]:
    schemas = {}
    for dataset in datasets:
        try:
            schemas[dataset] = source.schema(dataset)
        except DatasetNotFoundError:
            continue
    return schemas


def _validated_schema_fields(
    schemas: Mapping[str, Mapping[str, object]],
) -> dict[str, frozenset[str]]:
    fields: dict[str, frozenset[str]] = {}
    for dataset, schema in schemas.items():
        properties = schema.get("properties")
        if not isinstance(properties, dict):
            raise ValueError(f"Invalid static schema properties: {dataset}")
        property_map = cast("dict[object, object]", properties)
        keys: set[str] = set()
        for key in property_map:
            if not isinstance(key, str):
                raise ValueError(f"Invalid static schema properties: {dataset}")
            keys.add(key)
        allowed = frozenset(keys)
        converted = set(_DATASETS[dataset][2].values()) | _COMPLEX_FIELDS[dataset]
        unhandled = allowed - converted
        if unhandled:
            raise ValueError(
                f"Static converter does not support {dataset} schema fields: "
                f"{sorted(unhandled)}. Update Eve Argus before importing this source."
            )
        fields[dataset] = allowed
    return fields


def import_release(
    settings: EveArgusSettings, *, source: ReleaseSource
) -> ImportedRelease:
    """Prepare, verify and publish one source during user-requested downtime.

    The application must be stopped and restarted afterwards. Failed attempts
    keep their report and staging file; this function does not recover or prune.
    Source schemas are compared structurally, without validating every source
    record against JSON Schema or constructing generated Eve-SD models.
    """
    with maintenance(settings) as paths:
        import_id = uuid4().hex
        generation_id = uuid4().hex
        staging = paths.staging / f"{generation_id}.sqlite"
        final = paths.releases / f"{generation_id}.sqlite"
        counts = dict.fromkeys(SUPPORTED_DATASETS, 0)
        fallbacks: list[TranslationFallback] = []
        with open_database(paths.catalog, read_only=False) as catalog:
            catalog.execute(
                "INSERT INTO import_reports "
                "(import_id, source_release_id, source_build_number, tenant, "
                "started_at, status) VALUES (?, ?, ?, ?, ?, 'in_progress')",
                (
                    import_id,
                    source.release_id,
                    source.build_number,
                    source.tenant,
                    timestamp(),
                ),
            )
        try:
            validate_tenant(settings, tenant=source.tenant)
            schemas = _source_schemas(source, datasets=SUPPORTED_DATASETS)
            comparison = check_schemas(schemas)
            if not comparison.compatible:
                raise ValueError(
                    f"Unsupported static schemas for source release "
                    f"{source.release_id} (build {source.build_number}): "
                    f"changed={comparison.changed}, missing={comparison.missing}. "
                    f"Eve Argus supports release {SUPPORTED_SDE_RELEASE_ID} "
                    f"(build {SUPPORTED_SDE_BUILD_NUMBER}); update Eve Argus to "
                    "support this source or choose a compatible Eve-SD release. "
                    "The active generation, if any, remains selected."
                )
            schema_fields = _validated_schema_fields(schemas)
            create_database(staging, kind="release")
            with open_database(staging, read_only=False) as connection:
                dataset_hashes = {}
                for dataset, schema in schemas.items():
                    serialized = json.dumps(schema, sort_keys=True, allow_nan=False)
                    schema_hash = hashlib.sha256(serialized.encode()).hexdigest()
                    connection.execute(
                        "INSERT INTO dataset_schemas VALUES (?, ?, ?)",
                        (dataset, serialized, schema_hash),
                    )
                    try:
                        record_hash = _insert_dataset(
                            connection,
                            source=source,
                            dataset=dataset,
                            allowed_fields=schema_fields[dataset],
                            counts=counts,
                            fallbacks=fallbacks,
                        )
                    except OverflowError as error:
                        raise ValueError(
                            f"Out-of-range numeric value in {dataset}: {error}"
                        ) from error
                    dataset_hashes[dataset] = (schema_hash, record_hash)
                _derive_paths(connection)
                violation = connection.execute("PRAGMA foreign_key_check").fetchone()
                if violation is not None:
                    raise ValueError(
                        "Static import has unresolved record relationships: "
                        f"table {violation[0]}, rowid {violation[1]}, "
                        f"parent table {violation[2]}, foreign key {violation[3]}"
                    )
                source_hash = hashlib.sha256(
                    json.dumps(dataset_hashes, sort_keys=True).encode()
                ).hexdigest()
                imported_at = timestamp()
                connection.execute(
                    "INSERT INTO release_metadata VALUES (1, ?, ?, ?, ?, ?, ?, 6, 1, ?)",
                    (
                        source.release_id,
                        source.build_number,
                        source.tenant,
                        source_hash,
                        SUPPORTED_SDE_RELEASE_ID,
                        SUPPORTED_SDE_BUILD_NUMBER,
                        imported_at,
                    ),
                )
                if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("Static import database integrity check failed")
            paths.releases.mkdir(parents=True, exist_ok=True)
            final.hardlink_to(staging)
            staging.unlink()
            final.chmod(0o444)
            with open_database(paths.catalog, read_only=False) as catalog:
                catalog.execute(
                    "INSERT INTO releases VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        generation_id,
                        source.release_id,
                        source.build_number,
                        source.tenant,
                        final.name,
                        source_hash,
                        imported_at,
                    ),
                )
                catalog.execute(
                    "INSERT INTO active_release VALUES (1, ?) "
                    "ON CONFLICT(singleton) DO UPDATE SET generation_id=excluded.generation_id",
                    (generation_id,),
                )
                catalog.execute(
                    "UPDATE import_reports SET generation_id=? WHERE import_id=?",
                    (generation_id, import_id),
                )
                write_report(
                    catalog,
                    import_id=import_id,
                    status="completed",
                    counts=counts,
                    fallbacks=fallbacks,
                )
        except (
            OSError,
            sqlite3.Error,
            SdeError,
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
            OverflowError,
        ) as error:
            save_report(
                paths,
                import_id=import_id,
                status="failed",
                counts=counts,
                fallbacks=fallbacks,
                error=str(error),
            )
            _log_fallback_summary(
                import_id=import_id, status="failed", fallbacks=fallbacks
            )
            raise
        _log_fallback_summary(
            import_id=import_id, status="completed", fallbacks=fallbacks
        )
        return ImportedRelease(
            generation_id=generation_id,
            import_id=import_id,
            source_release_id=source.release_id,
            source_hash=source_hash,
            database=final,
        )


def import_from_source(
    settings: EveArgusSettings, *, source: AbstractContextManager[ReleaseSource]
) -> ImportedRelease:
    """Own a source context while importing one generation offline.

    Stop database users before importing and restart them afterwards. A failure
    before publication leaves the previous generation active. If source cleanup
    fails after publication, the error identifies the generation it activated.
    """
    result: ImportedRelease | None = None
    import_error: Exception | None = None
    try:
        with source as selected:
            try:
                result = import_release(settings, source=selected)
            except _SOURCE_ERRORS as error:
                import_error = error
                raise
            return result
    except _SOURCE_ERRORS as error:
        if result is not None:
            raise RuntimeError(
                f"Generation {result.generation_id} was made active, but source "
                f"cleanup failed: {error}"
            ) from error
        if import_error is not None and error is not import_error:
            raise RuntimeError(
                f"Static import failed: {import_error}. "
                f"Source cleanup also failed: {error}"
            ) from error
        raise
    if import_error is not None:
        raise import_error
    raise RuntimeError("The source closed before importing a generation.")
