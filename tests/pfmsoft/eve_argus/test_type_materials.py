"""Tests for type-material membership helpers."""

from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    TypeMaterialsRecord,
)
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    typeMaterials_TypeMaterialsMaterials as Materials,
)
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    typeMaterials_TypeMaterialsRandomizedMaterials as RandomizedMaterials,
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


def test_legacy_materials_convert_complete_ordered_records() -> None:
    """Preserve fixed and optional randomized material data."""
    from pfmsoft.eve_argus.application._legacy_materials import legacy_materials
    from pfmsoft.eve_argus.static import (
        TypeMaterials_Material,
        TypeMaterials_RandomizedMaterial,
    )
    from pfmsoft.eve_argus.static import (
        TypeMaterialsRecord as ArgusMaterials,
    )

    record = TypeMaterialsRecord(
        typeID=10,
        materials=[
            Materials(materialTypeID=20, quantity=5),
            Materials(materialTypeID=30, quantity=1),
        ],
        randomizedMaterials=[
            RandomizedMaterials(materialTypeID=40, quantityMin=0, quantityMax=2)
        ],
    )
    assert legacy_materials(record) == ArgusMaterials(
        type_id=10,
        materials=(
            TypeMaterials_Material(material_type_id=20, quantity=5),
            TypeMaterials_Material(material_type_id=30, quantity=1),
        ),
        randomized_materials=(
            TypeMaterials_RandomizedMaterial(
                material_type_id=40, quantity_min=0, quantity_max=2
            ),
        ),
    )
    assert (
        legacy_materials(
            TypeMaterialsRecord(typeID=10, materials=[])
        ).randomized_materials
        is None
    )
    assert (
        legacy_materials(
            TypeMaterialsRecord(typeID=10, materials=[], randomizedMaterials=[])
        ).randomized_materials
        == ()
    )
