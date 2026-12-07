"""Tests for type-material membership helpers."""

from pfmsoft.eve_argus.esd.eve_sde_msgspec.models import (
    TypeMaterialsRecord,
)
from pfmsoft.eve_argus.esd.eve_sde_msgspec.models import (
    typeMaterials_TypeMaterialsMaterials as Materials,
)
from pfmsoft.eve_argus.helpers.type_materials import (
    types_in_type_materials,
    types_with_type_material,
)


def test_type_material_membership() -> None:
    """Include empty parents and deduplicate repeated component and parent IDs."""
    dataset = {
        10: TypeMaterialsRecord(
            typeID=10,
            materials=[
                Materials(materialTypeID=20, quantity=5),
                Materials(materialTypeID=30, quantity=1),
            ],
        ),
        20: TypeMaterialsRecord(
            typeID=20, materials=[Materials(materialTypeID=30, quantity=2)]
        ),
        40: TypeMaterialsRecord(typeID=40, materials=[]),
    }

    assert types_in_type_materials(dataset) == {10, 20, 30, 40}
    assert types_with_type_material(dataset) == {10, 20, 40}


def test_empty_type_material_membership() -> None:
    """Empty datasets have no primary or component types."""
    assert types_in_type_materials({}) == set()
    assert types_with_type_material({}) == set()
