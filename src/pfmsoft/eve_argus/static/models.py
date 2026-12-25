"""Argus static records and import diagnostics."""

from dataclasses import dataclass
from typing import Literal

from pfmsoft.eve_argus.models.types import Language

LANGUAGES: tuple[Language, ...] = ("en", "de", "fr", "ja", "ru", "zh", "es", "ko")

type MarketGroupPath = tuple[tuple[int, ...], tuple[str, ...]]
"""Root-to-leaf market-group IDs and their localized names."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Blueprint_Material:
    """One material consumed by an activity."""

    type_id: int
    quantity: int


@dataclass(frozen=True, slots=True, kw_only=True)
class Blueprint_Product:
    """One activity product and its optional invention probability."""

    type_id: int
    quantity: int
    probability: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Blueprint_Skill:
    """One required skill and its level."""

    type_id: int
    level: int


@dataclass(frozen=True, slots=True, kw_only=True)
class Blueprint_Activity:
    """Activity time and ordered optional material, product and skill lists."""

    time: int
    materials: tuple[Blueprint_Material, ...] | None
    products: tuple[Blueprint_Product, ...] | None
    skills: tuple[Blueprint_Skill, ...] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class BlueprintRecord:
    """One blueprint and its named activities."""

    blueprint_type_id: int
    max_production_limit: int
    activities: dict[str, Blueprint_Activity]


@dataclass(frozen=True, slots=True, kw_only=True)
class IndustryActivityRecord:
    """One official industry activity with its unlocalized name and description."""

    activity_id: int
    name: str
    description: str


@dataclass(frozen=True, slots=True, kw_only=True)
class TypeMaterials_Material:
    """One fixed reprocessing material."""

    material_type_id: int
    quantity: int


@dataclass(frozen=True, slots=True, kw_only=True)
class TypeMaterials_RandomizedMaterial:
    """One randomized reprocessing material and its quantity bounds."""

    material_type_id: int
    quantity_min: int
    quantity_max: int


@dataclass(frozen=True, slots=True, kw_only=True)
class TypeMaterialsRecord:
    """Ordered fixed and optional randomized materials for a source type."""

    type_id: int
    materials: tuple[TypeMaterials_Material, ...]
    randomized_materials: tuple[TypeMaterials_RandomizedMaterial, ...] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class CategoryRecord:
    """One localized source category."""

    category_id: int
    name: str
    published: bool
    icon_id: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class GroupRecord:
    """One localized source group and its category reference."""

    group_id: int
    category_id: int
    name: str
    anchorable: bool | None = None
    anchored: bool | None = None
    fittable_non_singleton: bool | None = None
    icon_id: int | None = None
    published: bool | None = None
    use_base_price: bool | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class MetaGroupColor:
    """RGB components of an official meta-group color."""

    r: float
    g: float
    b: float


@dataclass(frozen=True, slots=True, kw_only=True)
class MetaGroupRecord:
    """One localized source meta group."""

    meta_group_id: int
    name: str
    color: MetaGroupColor | None = None
    description: str | None = None
    icon_id: int | None = None
    icon_suffix: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Position2D:
    """Two-dimensional source coordinates."""

    x: float
    y: float


@dataclass(frozen=True, slots=True, kw_only=True)
class Position3D:
    """Three-dimensional source coordinates."""

    x: float
    y: float
    z: float


@dataclass(frozen=True, slots=True, kw_only=True)
class RegionRecord:
    """One localized source region with ordered constellation IDs."""

    region_id: int
    name: str
    constellation_ids: tuple[int, ...]
    nebula_id: int
    position: Position3D
    description: str | None = None
    faction_id: int | None = None
    wormhole_class_id: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SolarSystemRecord:
    """One localized source solar system and its map metadata."""

    solar_system_id: int
    constellation_id: int
    region_id: int
    name: str
    planet_ids: tuple[int, ...]
    stargate_ids: tuple[int, ...]
    position: Position3D
    radius: float
    security_status: float
    border: bool | None = None
    corridor: bool | None = None
    disallowed_anchor_categories: tuple[int, ...] | None = None
    disallowed_anchor_groups: tuple[int, ...] | None = None
    faction_id: int | None = None
    fringe: bool | None = None
    hub: bool | None = None
    international: bool | None = None
    luminosity: float | None = None
    position_2d: Position2D | None = None
    regional: bool | None = None
    security_class: str | None = None
    star_id: int | None = None
    visual_effect: str | None = None
    wormhole_class_id: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketGroupRecord:
    """One localized market-group source record."""

    market_group_id: int
    name: str
    has_types: bool
    description: str | None = None
    icon_id: int | None = None
    parent_group_id: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class TypeRecord:
    """One localized type source record, preserving absent optional values."""

    type_id: int
    group_id: int
    name: str
    base_price: float | None = None
    capacity: float | None = None
    description: str | None = None
    faction_id: int | None = None
    graphic_id: int | None = None
    icon_id: int | None = None
    is_dynamic_type: bool | None = None
    is_repackable: bool | None = None
    market_group_id: int | None = None
    mass: float | None = None
    meta_group_id: int | None = None
    meta_level: int | None = None
    packaged_volume: float | None = None
    portion_size: int | None = None
    published: bool | None = None
    race_id: int | None = None
    radius: float | None = None
    ship_tree_group_id: int | None = None
    sound_id: int | None = None
    tech_level: int | None = None
    variation_parent_type_id: int | None = None
    volume: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class TranslationFallback:
    """One import-time replacement of a missing requested translation."""

    dataset: str
    record_key: str
    field_path: str
    requested_language: Language
    outcome: Literal["english", "undefined"]


@dataclass(frozen=True, slots=True, kw_only=True)
class TranslationFallbackCount:
    """Fallback total for one dataset, requested language and outcome."""

    dataset: str
    requested_language: Language
    outcome: Literal["english", "undefined"]
    count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class SchemaComparison:
    """Structural schema comparison against the packaged application baseline."""

    matched: tuple[str, ...]
    changed: tuple[str, ...]
    missing: tuple[str, ...]

    @property
    def compatible(self) -> bool:
        """Indicate whether every supported schema matches."""
        return not self.changed and not self.missing
