"""Helpers directly related to the static database."""

import msgspec

from pfmsoft.eve_argus.esd.eve_sde_msgspec.models import (
    BlueprintsRecord,
    blueprints_InventionActivity,
    blueprints_ProductionActivity,
)


def types_in_blueprint(blueprint: BlueprintsRecord) -> set[int]:
    """Return the blueprint, material, and product type IDs, excluding skills.

    Includes all activities, ignoring missing activities and child collections.
    """
    types = {blueprint.blueprintTypeID}
    activities = blueprint.activities
    for activity in (
        activities.copying,
        activities.invention,
        activities.manufacturing,
        activities.reaction,
        activities.research_material,
        activities.research_time,
    ):
        if isinstance(activity, msgspec.UnsetType):
            continue
        if isinstance(activity.materials, list):
            types.update(material.typeID for material in activity.materials)
        if isinstance(
            activity, (blueprints_InventionActivity, blueprints_ProductionActivity)
        ) and isinstance(activity.products, list):
            types.update(product.typeID for product in activity.products)
    return types
