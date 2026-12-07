"""Verify the bundled SDE converters handle representative type records."""

import msgspec
import pytest

from pfmsoft.eve_argus.esd.eve_sde_msgspec import converters, models


def test_type_converter_preserves_localized_and_missing_fields() -> None:
    """Convert valid localized records without conflating omitted fields with null."""
    record = converters.types(
        {
            "typeID": 34,
            "groupID": 18,
            "name": {"en": "Tritanium"},
            "published": True,
        }
    )

    assert isinstance(record, models.TypesRecord)
    assert record.typeID == 34
    assert record.name.en == "Tritanium"
    assert record.marketGroupID is msgspec.UNSET


def test_type_converter_rejects_incompatible_record() -> None:
    """Reject records with incompatible field types."""
    with pytest.raises(msgspec.ValidationError):
        converters.types(
            {
                "typeID": 34,
                "groupID": "not an integer",
                "name": {"en": "Tritanium"},
            }
        )
