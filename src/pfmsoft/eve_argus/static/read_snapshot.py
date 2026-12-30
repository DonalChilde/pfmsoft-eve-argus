"""Release-pinned, read-only queries over the Argus-owned static database."""

import json
import sqlite3
from collections import defaultdict
from collections.abc import Collection, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from pfmsoft.eve_argus.models.types import Language
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.database import open_database, validate_release_identity
from pfmsoft.eve_argus.static.market_paths import validate_market_group_paths
from pfmsoft.eve_argus.static.metadata import _compare_schemas
from pfmsoft.eve_argus.static.models import (
    LANGUAGES,
    Blueprint_Activity,
    Blueprint_Material,
    Blueprint_Product,
    Blueprint_Skill,
    BlueprintRecord,
    CategoryRecord,
    GroupRecord,
    IndustryActivityRecord,
    MarketGroupPath,
    MarketGroupRecord,
    MetaGroupColor,
    MetaGroupRecord,
    Position2D,
    Position3D,
    RegionRecord,
    SchemaComparison,
    SolarSystemRecord,
    TypeMaterials_Material,
    TypeMaterials_RandomizedMaterial,
    TypeMaterialsRecord,
    TypeRecord,
)
from pfmsoft.eve_argus.static.settings import StaticSettings, validate_tenant
from pfmsoft.eve_argus.static.validation import (
    _validate_schemas,
    _validate_supported_schemas,
)


def _optional_bool(value: int | None) -> bool | None:
    return None if value is None else bool(value)


def _check_published(published: bool | None) -> None:
    if published is not None and type(published) is not bool:
        raise ValueError("published must be bool or None")


def _ids(value: str) -> tuple[int, ...]:
    result = json.loads(value)
    if not isinstance(result, list) or not all(type(item) is int for item in result):
        raise ValueError("Invalid stored static identifier list")
    return tuple(result)


def _localized_name(row: sqlite3.Row, *, key: str) -> str:
    value = row["name"]
    if not isinstance(value, str):
        raise ValueError(f"Missing static name translation for {key} {row[key]}")
    return value


def _localized_description(row: sqlite3.Row, *, key: str) -> str | None:
    value = row["description"]
    if (value is not None and not isinstance(value, str)) or (
        (value is not None) != bool(row["description_present"])
    ):
        raise ValueError(f"Invalid static description translation for {key} {row[key]}")
    return value


def _type_record(row: sqlite3.Row) -> TypeRecord:
    return TypeRecord(
        type_id=row["type_id"],
        group_id=row["group_id"],
        name=_localized_name(row, key="type_id"),
        description=_localized_description(row, key="type_id"),
        base_price=row["base_price"],
        capacity=row["capacity"],
        faction_id=row["faction_id"],
        graphic_id=row["graphic_id"],
        icon_id=row["icon_id"],
        is_dynamic_type=None
        if row["is_dynamic_type"] is None
        else bool(row["is_dynamic_type"]),
        is_repackable=None
        if row["is_repackable"] is None
        else bool(row["is_repackable"]),
        market_group_id=row["market_group_id"],
        mass=row["mass"],
        meta_group_id=row["meta_group_id"],
        meta_level=row["meta_level"],
        packaged_volume=row["packaged_volume"],
        portion_size=row["portion_size"],
        published=None if row["published"] is None else bool(row["published"]),
        race_id=row["race_id"],
        radius=row["radius"],
        ship_tree_group_id=row["ship_tree_group_id"],
        sound_id=row["sound_id"],
        tech_level=row["tech_level"],
        variation_parent_type_id=row["variation_parent_type_id"],
        volume=row["volume"],
    )


def _group_record(row: sqlite3.Row) -> MarketGroupRecord:
    return MarketGroupRecord(
        market_group_id=row["market_group_id"],
        parent_group_id=row["parent_group_id"],
        has_types=bool(row["has_types"]),
        icon_id=row["icon_id"],
        name=_localized_name(row, key="market_group_id"),
        description=_localized_description(row, key="market_group_id"),
    )


@dataclass(slots=True)
class _SnapshotState:
    closed: bool = False
    paths_validated: bool = False
    schemas_checked: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class ArgusSnapshot:
    """One immutable generation and one captured application language.

    Instances are owned by ``open_static_snapshot``. They must not be used
    after its context closes. Record reads require the packaged schema baseline;
    schema comparison remains available for incompatible retained generations.
    No dynamic database or source handle is exposed.
    """

    generation_id: str
    release_id: str
    database: Path
    _language: Language
    _connection: sqlite3.Connection
    _state: _SnapshotState = field(
        default_factory=_SnapshotState, repr=False, compare=False
    )

    def _check_open(self) -> None:
        if self._state.closed:
            raise RuntimeError("Static snapshot is closed")

    def _check(self) -> None:
        self._check_open()
        if not self._state.schemas_checked:
            version = self._connection.execute("PRAGMA user_version").fetchone()[0]
            _validate_supported_schemas(self._connection, version=version)
            self._state.schemas_checked = True

    def _resolve_language(self, language: Language | None) -> Language:
        self._check()
        resolved = self._language if language is None else language
        if resolved not in LANGUAGES:
            raise ValueError(f"Unsupported static language: {resolved}")
        return resolved

    def _check_market_paths(self) -> None:
        self._check()
        if not self._state.paths_validated:
            validate_market_group_paths(self._connection)
            self._state.paths_validated = True

    def _require_dataset(self, dataset: str, *, version: int) -> None:
        self._check()
        if self._connection.execute("PRAGMA user_version").fetchone()[0] < version:
            raise LookupError(
                f"Static dataset {dataset} is unavailable in generation "
                f"{self.generation_id}; import a newer generation."
            )

    def schema_compatibility(self, candidate: Mapping[str, object]) -> SchemaComparison:
        """Compare candidate schemas with datasets retained by this generation.

        Older generations can contain fewer datasets. This method compares only
        their retained datasets; it does not check the application baseline.
        """
        self._check_open()
        version = self._connection.execute("PRAGMA user_version").fetchone()[0]
        datasets = _validate_schemas(self._connection, version=version)
        retained = {
            row["dataset"]: json.loads(row["schema_json"])
            for row in self._connection.execute(
                "SELECT dataset, schema_json FROM dataset_schemas"
            )
        }
        return _compare_schemas(candidate, baseline=retained, datasets=datasets)

    def categories(
        self, *, published: bool | None = True, language: Language | None = None
    ) -> dict[int, CategoryRecord]:
        """Read localized categories keyed by their source IDs.

        Args:
            published: Publication flag to match, or None for every category.
            language: Language override, or None for the captured language.
        """
        selected = self._resolve_language(language)
        _check_published(published)
        self._require_dataset("categories", version=2)
        condition = "" if published is None else "WHERE c.published=?"
        parameters = (selected,) if published is None else (selected, published)
        return {
            row["category_id"]: CategoryRecord(
                category_id=row["category_id"],
                name=_localized_name(row, key="category_id"),
                icon_id=row["icon_id"],
                published=bool(row["published"]),
            )
            for row in self._connection.execute(
                "SELECT c.*, l.name FROM categories c "
                "LEFT JOIN category_translations l "
                "ON l.category_id=c.category_id AND l.language=? "
                f"{condition} ORDER BY c.category_id",
                parameters,
            )
        }

    def industry_activities(self) -> dict[int, IndustryActivityRecord]:
        """Read unlocalized industry activities keyed by their source IDs."""
        self._require_dataset("industryActivities", version=4)
        return {
            row["activity_id"]: IndustryActivityRecord(
                activity_id=row["activity_id"],
                name=row["name"],
                description=row["description"],
            )
            for row in self._connection.execute(
                "SELECT activity_id, name, description FROM industry_activities "
                "ORDER BY activity_id"
            )
        }

    def type_materials(self) -> dict[int, TypeMaterialsRecord]:
        """Read ordered fixed and randomized materials keyed by source type ID."""
        self._require_dataset("typeMaterials", version=5)
        fixed: dict[int, list[TypeMaterials_Material]] = defaultdict(list)
        randomized: dict[int, list[TypeMaterials_RandomizedMaterial]] = defaultdict(
            list
        )
        for row in self._connection.execute(
            "SELECT type_id, material_type_id, quantity FROM type_material_fixed "
            "ORDER BY type_id, position"
        ):
            fixed[row["type_id"]].append(
                TypeMaterials_Material(
                    material_type_id=row["material_type_id"], quantity=row["quantity"]
                )
            )
        for row in self._connection.execute(
            "SELECT type_id, material_type_id, quantity_min, quantity_max "
            "FROM type_material_randomized ORDER BY type_id, position"
        ):
            randomized[row["type_id"]].append(
                TypeMaterials_RandomizedMaterial(
                    material_type_id=row["material_type_id"],
                    quantity_min=row["quantity_min"],
                    quantity_max=row["quantity_max"],
                )
            )
        return {
            row["type_id"]: TypeMaterialsRecord(
                type_id=row["type_id"],
                materials=tuple(fixed.get(row["type_id"], ())),
                randomized_materials=(
                    tuple(randomized.get(row["type_id"], ()))
                    if row["randomized_present"]
                    else None
                ),
            )
            for row in self._connection.execute(
                "SELECT type_id, randomized_present FROM type_materials ORDER BY type_id"
            )
        }

    def blueprints(self) -> dict[int, BlueprintRecord]:
        """Read complete blueprints with ordered activity inputs and outputs."""
        self._require_dataset("blueprints", version=6)
        materials: dict[tuple[int, str], list[Blueprint_Material]] = defaultdict(list)
        products: dict[tuple[int, str], list[Blueprint_Product]] = defaultdict(list)
        skills: dict[tuple[int, str], list[Blueprint_Skill]] = defaultdict(list)
        for row in self._connection.execute(
            "SELECT * FROM blueprint_materials ORDER BY blueprint_type_id, activity, position"
        ):
            materials[row["blueprint_type_id"], row["activity"]].append(
                Blueprint_Material(type_id=row["type_id"], quantity=row["quantity"])
            )
        for row in self._connection.execute(
            "SELECT * FROM blueprint_products ORDER BY blueprint_type_id, activity, position"
        ):
            products[row["blueprint_type_id"], row["activity"]].append(
                Blueprint_Product(
                    type_id=row["type_id"],
                    quantity=row["quantity"],
                    probability=row["probability"],
                )
            )
        for row in self._connection.execute(
            "SELECT * FROM blueprint_skills ORDER BY blueprint_type_id, activity, position"
        ):
            skills[row["blueprint_type_id"], row["activity"]].append(
                Blueprint_Skill(type_id=row["type_id"], level=row["level"])
            )
        activities: dict[int, dict[str, Blueprint_Activity]] = defaultdict(dict)
        for row in self._connection.execute(
            "SELECT * FROM blueprint_activities ORDER BY blueprint_type_id, activity"
        ):
            blueprint_id, activity = row["blueprint_type_id"], row["activity"]
            key = (blueprint_id, activity)
            activities[blueprint_id][activity] = Blueprint_Activity(
                time=row["time"],
                materials=tuple(materials.get(key, ()))
                if row["materials_present"]
                else None,
                products=tuple(products.get(key, ()))
                if row["products_present"]
                else None,
                skills=tuple(skills.get(key, ())) if row["skills_present"] else None,
            )
        return {
            row["blueprint_type_id"]: BlueprintRecord(
                blueprint_type_id=row["blueprint_type_id"],
                max_production_limit=row["max_production_limit"],
                activities=activities.get(row["blueprint_type_id"], {}),
            )
            for row in self._connection.execute(
                "SELECT * FROM blueprints ORDER BY blueprint_type_id"
            )
        }

    def groups(
        self, *, published: bool | None = True, language: Language | None = None
    ) -> dict[int, GroupRecord]:
        """Read localized inventory groups keyed by their source IDs.

        Args:
            published: Publication flag to match, or None for every group.
                Groups without a flag are returned only for None.
            language: Language override, or None for the captured language.
        """
        selected = self._resolve_language(language)
        _check_published(published)
        self._require_dataset("groups", version=2)
        condition = "" if published is None else "WHERE g.published=?"
        parameters = (selected,) if published is None else (selected, published)
        return {
            row["group_id"]: GroupRecord(
                group_id=row["group_id"],
                category_id=row["category_id"],
                name=_localized_name(row, key="group_id"),
                icon_id=row["icon_id"],
                anchorable=_optional_bool(row["anchorable"]),
                anchored=_optional_bool(row["anchored"]),
                fittable_non_singleton=_optional_bool(row["fittable_non_singleton"]),
                published=_optional_bool(row["published"]),
                use_base_price=_optional_bool(row["use_base_price"]),
            )
            for row in self._connection.execute(
                "SELECT g.*, l.name FROM groups g "
                "LEFT JOIN group_translations l "
                "ON l.group_id=g.group_id AND l.language=? "
                f"{condition} ORDER BY g.group_id",
                parameters,
            )
        }

    def meta_groups(
        self, *, language: Language | None = None
    ) -> dict[int, MetaGroupRecord]:
        """Read localized meta groups keyed by their source IDs."""
        selected = self._resolve_language(language)
        self._require_dataset("metaGroups", version=2)
        return {
            row["meta_group_id"]: MetaGroupRecord(
                meta_group_id=row["meta_group_id"],
                name=_localized_name(row, key="meta_group_id"),
                description=_localized_description(row, key="meta_group_id"),
                icon_id=row["icon_id"],
                icon_suffix=row["icon_suffix"],
                color=(
                    None
                    if row["color_r"] is None
                    else MetaGroupColor(
                        r=row["color_r"], g=row["color_g"], b=row["color_b"]
                    )
                ),
            )
            for row in self._connection.execute(
                "SELECT g.*, l.name, l.description FROM meta_groups g "
                "LEFT JOIN meta_group_translations l "
                "ON l.meta_group_id=g.meta_group_id AND l.language=? "
                "ORDER BY g.meta_group_id",
                (selected,),
            )
        }

    def regions(self, *, language: Language | None = None) -> dict[int, RegionRecord]:
        """Read localized regions keyed by their source IDs."""
        selected = self._resolve_language(language)
        self._require_dataset("mapRegions", version=3)
        return {
            row["region_id"]: RegionRecord(
                region_id=row["region_id"],
                name=_localized_name(row, key="region_id"),
                constellation_ids=_ids(row["constellation_ids"]),
                nebula_id=row["nebula_id"],
                faction_id=row["faction_id"],
                wormhole_class_id=row["wormhole_class_id"],
                description=_localized_description(row, key="region_id"),
                position=Position3D(
                    x=row["position_x"], y=row["position_y"], z=row["position_z"]
                ),
            )
            for row in self._connection.execute(
                "SELECT r.*, l.name, l.description FROM regions r "
                "LEFT JOIN region_translations l "
                "ON l.region_id=r.region_id AND l.language=? "
                "ORDER BY r.region_id",
                (selected,),
            )
        }

    def solar_systems(
        self, *, language: Language | None = None
    ) -> dict[int, SolarSystemRecord]:
        """Read localized solar systems keyed by their source IDs."""
        selected = self._resolve_language(language)
        self._require_dataset("mapSolarSystems", version=3)
        return {
            row["solar_system_id"]: SolarSystemRecord(
                solar_system_id=row["solar_system_id"],
                name=_localized_name(row, key="solar_system_id"),
                constellation_id=row["constellation_id"],
                region_id=row["region_id"],
                planet_ids=_ids(row["planet_ids"]),
                stargate_ids=_ids(row["stargate_ids"]),
                position=Position3D(
                    x=row["position_x"], y=row["position_y"], z=row["position_z"]
                ),
                position_2d=(
                    None
                    if row["position_2d_x"] is None
                    else Position2D(x=row["position_2d_x"], y=row["position_2d_y"])
                ),
                border=_optional_bool(row["border"]),
                corridor=_optional_bool(row["corridor"]),
                fringe=_optional_bool(row["fringe"]),
                hub=_optional_bool(row["hub"]),
                international=_optional_bool(row["international"]),
                regional=_optional_bool(row["regional"]),
                disallowed_anchor_categories=(
                    None
                    if row["disallowed_anchor_categories"] is None
                    else _ids(row["disallowed_anchor_categories"])
                ),
                disallowed_anchor_groups=(
                    None
                    if row["disallowed_anchor_groups"] is None
                    else _ids(row["disallowed_anchor_groups"])
                ),
                faction_id=row["faction_id"],
                luminosity=row["luminosity"],
                radius=row["radius"],
                security_class=row["security_class"],
                security_status=row["security_status"],
                star_id=row["star_id"],
                visual_effect=row["visual_effect"],
                wormhole_class_id=row["wormhole_class_id"],
            )
            for row in self._connection.execute(
                "SELECT s.*, l.name FROM solar_systems s "
                "LEFT JOIN solar_system_translations l "
                "ON l.solar_system_id=s.solar_system_id AND l.language=? "
                "ORDER BY s.solar_system_id",
                (selected,),
            )
        }

    def type(self, type_id: int, *, language: Language | None = None) -> TypeRecord:
        """Read a complete localized type, or raise LookupError."""
        selected = self._resolve_language(language)
        row = self._connection.execute(
            "SELECT t.*, l.name, l.description FROM types t "
            "LEFT JOIN type_translations l "
            "ON l.type_id=t.type_id AND l.language=? WHERE t.type_id=?",
            (selected, type_id),
        ).fetchone()
        if row is None:
            raise LookupError(f"Unknown static type: {type_id}")
        return _type_record(row)

    def types(
        self, *, published: bool | None = True, language: Language | None = None
    ) -> dict[int, TypeRecord]:
        """Read localized types keyed by their source IDs.

        Args:
            published: Publication flag to match, or None for every type.
                Types without a flag are returned only for None.
            language: Language override, or None for the captured language.
        """
        selected = self._resolve_language(language)
        _check_published(published)
        condition = "" if published is None else "WHERE t.published=?"
        parameters = (selected,) if published is None else (selected, published)
        return {
            row["type_id"]: _type_record(row)
            for row in self._connection.execute(
                "SELECT t.*, l.name, l.description FROM types t "
                "LEFT JOIN type_translations l "
                "ON l.type_id=t.type_id AND l.language=? "
                f"{condition} ORDER BY t.type_id",
                parameters,
            )
        }

    def market_group(
        self, group_id: int, *, language: Language | None = None
    ) -> MarketGroupRecord:
        """Read one complete localized market group, or raise LookupError."""
        selected = self._resolve_language(language)
        row = self._connection.execute(
            "SELECT g.*, l.name, l.description FROM market_groups g "
            "LEFT JOIN market_group_translations l "
            "ON l.market_group_id=g.market_group_id AND l.language=? "
            "WHERE g.market_group_id=?",
            (selected, group_id),
        ).fetchone()
        if row is None:
            raise LookupError(f"Unknown static market group: {group_id}")
        return _group_record(row)

    def market_groups(
        self, *, language: Language | None = None
    ) -> dict[int, MarketGroupRecord]:
        """Read complete market groups keyed by their native IDs."""
        selected = self._resolve_language(language)
        return {
            row["market_group_id"]: _group_record(row)
            for row in self._connection.execute(
                "SELECT g.*, l.name, l.description FROM market_groups g "
                "LEFT JOIN market_group_translations l "
                "ON l.market_group_id=g.market_group_id AND l.language=? "
                "ORDER BY g.market_group_id",
                (selected,),
            )
        }

    def published_type_ids(self) -> set[int]:
        """Read published type IDs without constructing type records."""
        self._check()
        return {
            row[0]
            for row in self._connection.execute(
                "SELECT type_id FROM types WHERE published=1"
            )
        }

    def market_type_ids(self, *, published: bool | None = True) -> set[int]:
        """Read IDs of types assigned to a market group.

        Args:
            published: Publication flag to match, or None for every grouped type.
        """
        self._check()
        _check_published(published)
        condition = "" if published is None else "AND published=?"
        parameters = () if published is None else (published,)
        return {
            row[0]
            for row in self._connection.execute(
                f"SELECT type_id FROM types WHERE market_group_id IS NOT NULL {condition}",
                parameters,
            )
        }

    def type_names(
        self,
        type_ids: set[int] | None = None,
        *,
        published: bool | None = True,
        language: Language | None = None,
    ) -> dict[int, str]:
        """Read localized type names keyed by type ID.

        Unknown IDs and IDs excluded by the publication filter are omitted.

        Args:
            type_ids: IDs to read, or None for every type.
            published: Publication flag to match, or None for every type.
            language: Language override, or None for the captured language.

        Raises:
            ValueError: If an argument is invalid or a selected type has no name
                in the requested language.
        """
        selected = self._resolve_language(language)
        _check_published(published)
        conditions: list[str] = []
        parameters: list[object] = [selected]
        if type_ids is not None:
            conditions.append("t.type_id IN (SELECT value FROM json_each(?))")
            parameters.append(json.dumps(sorted(type_ids)))
        if published is not None:
            conditions.append("t.published=?")
            parameters.append(published)
        condition = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        return {
            row["type_id"]: _localized_name(row, key="type_id")
            for row in self._connection.execute(
                "SELECT t.type_id, l.name FROM types t "
                "LEFT JOIN type_translations l "
                "ON l.type_id=t.type_id AND l.language=? "
                f"{condition} ORDER BY t.type_id",
                parameters,
            )
        }

    def resolve_type_market_path(
        self, type_id: int, *, language: Language | None = None
    ) -> MarketGroupPath | None:
        """Return root-to-leaf IDs and names, or None for an ungrouped type."""
        selected = self._resolve_language(language)
        group_id = self.type(type_id, language=selected).market_group_id
        if group_id is None:
            return None
        return self.market_group_path(group_id, language=selected)

    def market_group_path(
        self, group_id: int, *, language: Language | None = None
    ) -> MarketGroupPath:
        """Read a group's precomputed root-to-leaf IDs and localized names."""
        selected = self._resolve_language(language)
        self.market_group(group_id, language=selected)
        self._check_market_paths()
        rows = tuple(
            self._connection.execute(
                "SELECT p.ancestor_group_id, l.name FROM market_group_paths p "
                "LEFT JOIN market_group_translations l "
                "ON l.market_group_id=p.ancestor_group_id AND l.language=? "
                "WHERE p.market_group_id=? ORDER BY p.position",
                (selected, group_id),
            )
        )
        if not rows:
            raise ValueError(f"Missing derived market path for group {group_id}")
        if any(row[1] is None for row in rows):
            raise ValueError(f"Missing market path translation for group {group_id}")
        return tuple(row[0] for row in rows), tuple(row[1] for row in rows)

    def market_group_paths(
        self,
        *,
        group_ids: Collection[int] | None = None,
        language: Language | None = None,
    ) -> dict[int, MarketGroupPath]:
        """Read localized root-to-leaf paths for all or selected market groups.

        Args:
            group_ids: IDs to include, or None for every group. An empty
                collection selects no groups.
            language: Language override, or None for the captured language.

        Raises:
            LookupError: If a selected group does not exist.
            ValueError: If paths, required translations, or language are invalid.
        """
        selected = self._resolve_language(language)
        requested = None if group_ids is None else set(group_ids)
        paths: dict[int, tuple[list[int], list[str]]] = {}
        for row in self._connection.execute(
            "SELECT g.*, l.name, l.description FROM market_groups g "
            "LEFT JOIN market_group_translations l "
            "ON l.market_group_id=g.market_group_id AND l.language=? "
            "ORDER BY g.market_group_id",
            (selected,),
        ):
            group_id = row["market_group_id"]
            if requested is None or group_id in requested:
                _group_record(row)
                paths[group_id] = ([], [])
        if requested is not None:
            missing = requested - paths.keys()
            if missing:
                raise LookupError(f"Unknown static market group: {min(missing)}")
        self._check_market_paths()
        for row in self._connection.execute(
            "SELECT p.market_group_id, p.ancestor_group_id, l.name "
            "FROM market_group_paths p LEFT JOIN market_group_translations l "
            "ON l.market_group_id=p.ancestor_group_id AND l.language=? "
            "ORDER BY p.market_group_id, p.position",
            (selected,),
        ):
            group_id = row["market_group_id"]
            if group_id not in paths:
                continue
            name = row["name"]
            if name is None:
                raise ValueError(
                    f"Missing market path translation for group {group_id}"
                )
            ids, names = paths[group_id]
            ids.append(row["ancestor_group_id"])
            names.append(name)
        return {
            group_id: (tuple(ids), tuple(names))
            for group_id, (ids, names) in paths.items()
        }

    def market_group_type_ids(
        self, group_id: int, *, descendants: bool = False
    ) -> set[int]:
        """Read published IDs for a group, optionally including descendants."""
        self._check()
        if type(descendants) is not bool:
            raise ValueError("descendants must be bool")
        self.market_group(group_id)
        if descendants:
            self._check_market_paths()
            query = (
                "SELECT t.type_id FROM types t JOIN market_group_paths p "
                "ON p.market_group_id=t.market_group_id "
                "WHERE p.ancestor_group_id=? AND t.published=1"
            )
        else:
            query = "SELECT type_id FROM types WHERE market_group_id=? AND published=1"
        return {row[0] for row in self._connection.execute(query, (group_id,))}

    def market_group_memberships(
        self, *, language: Language | None = None
    ) -> dict[int, set[int]]:
        """Return directly assigned published type IDs for every group.

        Groups without published types map to an empty set. Descendants are
        not included. The selected language must have valid group translations.

        Args:
            language: Language override, or None for the captured language.

        Raises:
            ValueError: If a published type references a missing market group
                or a required group translation or language is invalid.
        """
        members: dict[int, set[int]] = {
            group_id: set() for group_id in self.market_groups(language=language)
        }
        for group_id, type_id in self._connection.execute(
            "SELECT market_group_id, type_id FROM types "
            "WHERE published=1 AND market_group_id IS NOT NULL"
        ):
            if group_id not in members:
                raise ValueError(
                    f"Type {type_id} refers to missing market group {group_id}"
                )
            members[group_id].add(type_id)
        return members


@contextmanager
def open_static_snapshot(settings: EveArgusSettings) -> Generator[ArgusSnapshot]:
    """Capture the active generation without creating files or taking write locks."""
    paths = StaticSettings.from_application(settings)
    if not paths.catalog.is_file():
        raise FileNotFoundError(f"Static catalog does not exist: {paths.catalog}")
    with open_database(paths.catalog) as catalog:
        release = catalog.execute(
            "SELECT r.* FROM releases r JOIN active_release a USING (generation_id)"
        ).fetchone()
        if release is None:
            raise LookupError("No active Argus static release")
    validate_tenant(settings, tenant=release["tenant"])
    database = paths.releases / release["database_path"]
    with open_database(database) as connection:
        validate_release_identity(connection, catalog_row=release, path=database)
        snapshot = ArgusSnapshot(
            generation_id=release["generation_id"],
            release_id=release["release_id"],
            database=database,
            _language=settings.language,
            _connection=connection,
        )
        try:
            yield snapshot
        finally:
            snapshot._state.closed = True
