"""Convert legacy source types to complete Argus static records."""

import msgspec

from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import TypesRecord
from pfmsoft.eve_argus.static import TypeRecord
from pfmsoft.eve_argus.static.snapshot import StaticSnapshot


def _optional[T](value: T | msgspec.UnsetType) -> T | None:
    return None if value is msgspec.UNSET else value


def legacy_type(record: TypesRecord) -> TypeRecord:
    """Convert one legacy type using its English translations."""
    description = _optional(record.description)
    return TypeRecord(
        type_id=record.typeID,
        group_id=record.groupID,
        name=record.name.en,
        base_price=_optional(record.basePrice),
        capacity=_optional(record.capacity),
        description=description.en if description is not None else None,
        faction_id=_optional(record.factionID),
        graphic_id=_optional(record.graphicID),
        icon_id=_optional(record.iconID),
        is_dynamic_type=_optional(record.isDynamicType),
        is_repackable=_optional(record.isRepackable),
        market_group_id=_optional(record.marketGroupID),
        mass=_optional(record.mass),
        meta_group_id=_optional(record.metaGroupID),
        meta_level=_optional(record.metaLevel),
        packaged_volume=_optional(record.packagedVolume),
        portion_size=_optional(record.portionSize),
        published=_optional(record.published),
        race_id=_optional(record.raceID),
        radius=_optional(record.radius),
        ship_tree_group_id=_optional(record.shipTreeGroupID),
        sound_id=_optional(record.soundID),
        tech_level=_optional(record.techLevel),
        variation_parent_type_id=_optional(record.variationParentTypeID),
        volume=_optional(record.volume),
    )


def legacy_types(snapshot: StaticSnapshot) -> dict[int, TypeRecord]:
    """Convert all types from a pinned legacy snapshot."""
    return {
        record.typeID: legacy_type(record)
        for _, record in snapshot.records("types", converter=converters.types)
    }


def legacy_types_by_key(snapshot: StaticSnapshot) -> dict[int, TypeRecord]:
    """Convert types keyed by their validated legacy dataset keys."""
    types: dict[int, TypeRecord] = {}
    for key, record in snapshot.records("types", converter=converters.types):
        if not isinstance(key, int):
            raise ValueError(f"Invalid static type key {key!r}.")
        types[key] = legacy_type(record)
    return types
