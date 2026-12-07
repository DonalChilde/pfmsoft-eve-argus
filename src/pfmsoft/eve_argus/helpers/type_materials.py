"""Collect primary and component type IDs from fixed type-material records."""

from collections.abc import Mapping

from pfmsoft.eve_argus.esd.eve_sde_msgspec.models import TypeMaterialsRecord


def types_in_type_materials(
    type_materials: Mapping[int, TypeMaterialsRecord],
) -> set[int]:
    """Return the set of types that appear in the type materials dataset.

    Includes parent types with empty material lists and all component materials.
    """
    return types_with_type_material(type_materials) | {
        material.materialTypeID
        for record in type_materials.values()
        for material in record.materials
    }


def types_with_type_material(
    type_materials: Mapping[int, TypeMaterialsRecord],
) -> set[int]:
    """Return the set of types that have a type material record in the dataset."""
    return set(type_materials)
