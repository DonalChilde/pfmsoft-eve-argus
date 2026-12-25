"""Convert legacy static records for industry planning."""

import msgspec

from pfmsoft.eve_argus.application._legacy_types import _optional
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    BlueprintsRecord,
    blueprints_InventionActivity,
    blueprints_ProductionActivity,
)
from pfmsoft.eve_argus.static import (
    Blueprint_Activity,
    Blueprint_Material,
    Blueprint_Product,
    Blueprint_Skill,
    BlueprintRecord,
    IndustryActivityRecord,
)
from pfmsoft.eve_argus.static.snapshot import StaticSnapshot


def legacy_industry_activities(
    snapshot: StaticSnapshot,
) -> dict[int, IndustryActivityRecord]:
    """Convert industry activities keyed by their validated legacy dataset keys."""
    activities: dict[int, IndustryActivityRecord] = {}
    for key, record in snapshot.records(
        "industryActivities", converter=converters.industryActivities
    ):
        if not isinstance(key, int):
            raise ValueError(f"Invalid static industry activity key {key!r}.")
        activities[key] = IndustryActivityRecord(
            activity_id=record.activityID,
            name=record.name,
            description=record.description,
        )
    return activities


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


def decode_legacy_blueprint(
    record: dict[str, object], *, release_id: str
) -> BlueprintRecord:
    """Validate a selected legacy blueprint and report its source release."""
    try:
        return legacy_blueprint(converters.blueprints(record))
    except msgspec.ValidationError as error:
        raise ValueError(
            f"Cannot validate blueprints for release {release_id}: "
            f"{error}. Update Argus or roll back to a compatible retained release."
        ) from error
