"""Convert legacy static records for industry planning."""

import msgspec

from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    BlueprintsRecord,
    TypesRecord,
    blueprints_InventionActivity,
    blueprints_ProductionActivity,
)
from pfmsoft.eve_argus.static.models import (
    Blueprint_Activity,
    Blueprint_Material,
    Blueprint_Product,
    Blueprint_Skill,
    BlueprintRecord,
    TypeRecord,
)


def _optional[T](value: T | msgspec.UnsetType) -> T | None:
    return None if value is msgspec.UNSET else value


def legacy_type(record: TypesRecord) -> TypeRecord:
    """Convert a legacy type into the planner's static type."""
    return TypeRecord(
        type_id=record.typeID,
        group_id=record.groupID,
        name=record.name.en,
        market_group_id=_optional(record.marketGroupID),
        meta_group_id=_optional(record.metaGroupID),
        meta_level=_optional(record.metaLevel),
        packaged_volume=_optional(record.packagedVolume),
        portion_size=_optional(record.portionSize),
        published=_optional(record.published),
        tech_level=_optional(record.techLevel),
        volume=_optional(record.volume),
    )


def legacy_blueprint(record: BlueprintsRecord) -> BlueprintRecord:
    """Convert a legacy blueprint into the planner's static blueprint."""
    activities: dict[str, Blueprint_Activity] = {}
    for kind in (
        "copying",
        "invention",
        "manufacturing",
        "reaction",
        "research_material",
        "research_time",
    ):
        activity = getattr(record.activities, kind)
        if activity is msgspec.UNSET:
            continue
        materials = (
            tuple(
                Blueprint_Material(type_id=m.typeID, quantity=m.quantity)
                for m in activity.materials
            )
            if activity.materials is not msgspec.UNSET
            else None
        )
        skills = (
            tuple(
                Blueprint_Skill(type_id=s.typeID, level=s.level)
                for s in activity.skills
            )
            if activity.skills is not msgspec.UNSET
            else None
        )
        products: tuple[Blueprint_Product, ...] | None = None
        if isinstance(
            activity, (blueprints_InventionActivity, blueprints_ProductionActivity)
        ):
            if activity.products is not msgspec.UNSET:
                products = tuple(
                    Blueprint_Product(
                        type_id=p.typeID,
                        quantity=p.quantity,
                        probability=_optional(p.probability)
                        if isinstance(activity, blueprints_InventionActivity)
                        else None,
                    )
                    for p in activity.products
                )
        activities[kind] = Blueprint_Activity(
            time=activity.time, materials=materials, products=products, skills=skills
        )
    return BlueprintRecord(
        blueprint_type_id=record.blueprintTypeID,
        max_production_limit=record.maxProductionLimit,
        activities=activities,
    )
