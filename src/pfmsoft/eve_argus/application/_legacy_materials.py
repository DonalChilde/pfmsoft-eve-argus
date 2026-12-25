"""Convert legacy source materials to Argus static records."""

import msgspec

from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    TypeMaterialsRecord as LegacyTypeMaterialsRecord,
)
from pfmsoft.eve_argus.static import (
    TypeMaterials_Material,
    TypeMaterials_RandomizedMaterial,
    TypeMaterialsRecord,
)


def legacy_materials(record: LegacyTypeMaterialsRecord) -> TypeMaterialsRecord:
    """Convert fixed and optional randomized material lists."""
    randomized = record.randomizedMaterials
    return TypeMaterialsRecord(
        type_id=record.typeID,
        materials=tuple(
            TypeMaterials_Material(
                material_type_id=material.materialTypeID, quantity=material.quantity
            )
            for material in record.materials
        ),
        randomized_materials=(
            None
            if randomized is msgspec.UNSET
            else tuple(
                TypeMaterials_RandomizedMaterial(
                    material_type_id=material.materialTypeID,
                    quantity_min=material.quantityMin,
                    quantity_max=material.quantityMax,
                )
                for material in randomized
            )
        ),
    )
