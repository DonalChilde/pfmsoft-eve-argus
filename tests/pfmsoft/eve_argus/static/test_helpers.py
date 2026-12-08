"""Tests for static dataset helpers."""

import pytest

from pfmsoft.eve_argus.esd.eve_sde_msgspec import converters
from pfmsoft.eve_argus.static.helpers import types_in_blueprint


def test_types_in_blueprint_without_activities() -> None:
    """Include the blueprint itself even when it has no activities."""
    blueprint = converters.blueprints(
        {"blueprintTypeID": 100, "maxProductionLimit": 1, "activities": {}}
    )

    assert types_in_blueprint(blueprint) == {100}


@pytest.mark.parametrize(
    "activity_name",
    (
        "copying",
        "invention",
        "manufacturing",
        "reaction",
        "research_material",
        "research_time",
    ),
)
def test_types_in_blueprint_includes_each_activity(activity_name: str) -> None:
    """Every activity contributes materials, and product activities add products."""
    activity: dict[str, object] = {
        "time": 60,
        "materials": [{"typeID": 1, "quantity": 10}],
        "skills": [{"typeID": 2, "level": 3}],
    }
    if activity_name in ("invention", "manufacturing", "reaction"):
        activity["products"] = [{"typeID": 3, "quantity": 4}]
    blueprint = converters.blueprints(
        {
            "blueprintTypeID": 100,
            "maxProductionLimit": 1,
            "activities": {activity_name: activity},
        }
    )

    expected = {100, 1, 3} if "products" in activity else {100, 1}
    assert types_in_blueprint(blueprint) == expected


def test_types_in_blueprint_handles_empty_and_unset_collections() -> None:
    """Present activities may have empty or unset child collections."""
    blueprint = converters.blueprints(
        {
            "blueprintTypeID": 100,
            "maxProductionLimit": 1,
            "activities": {
                "copying": {"time": 0},
                "research_time": {"time": 0, "materials": [], "skills": []},
            },
        }
    )

    assert types_in_blueprint(blueprint) == {100}


def test_types_in_blueprint_deduplicates_across_activities_and_roles() -> None:
    """Repeated IDs appear once, including references to the blueprint itself."""
    blueprint = converters.blueprints(
        {
            "blueprintTypeID": 100,
            "maxProductionLimit": 1,
            "activities": {
                "manufacturing": {
                    "time": 60,
                    "materials": [{"typeID": 1, "quantity": 10}],
                    "skills": [{"typeID": 1, "level": 3}],
                    "products": [{"typeID": 100, "quantity": 1}],
                },
                "invention": {
                    "time": 30,
                    "materials": [{"typeID": 1, "quantity": 5}],
                    "products": [{"typeID": 2, "quantity": 1}],
                },
            },
        }
    )

    assert types_in_blueprint(blueprint) == {100, 1, 2}
