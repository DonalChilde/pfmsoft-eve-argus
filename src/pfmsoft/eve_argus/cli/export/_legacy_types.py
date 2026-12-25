"""Legacy Eve-SD reads and conversions for the types export."""

import msgspec

from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    CategoriesRecord,
    GroupsRecord,
    Localized,
    MetaGroupsRecord,
    TypesRecord,
)
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup
from pfmsoft.eve_argus.static.snapshot import open_snapshot


def legacy_rows(
    settings: EveArgusSettings, *, include_unpublished: bool
) -> tuple[str, list[dict[str, object]]]:
    """Read the legacy type dataset and resolve its linked names."""
    with open_snapshot(settings) as snapshot:
        release_id = snapshot.release_id
        dataset = {
            record.typeID: record
            for _, record in snapshot.records(
                "types",
                converter=converters.types,
                published=None if include_unpublished else True,
            )
        }
        groups = {
            record.groupID: record
            for _, record in snapshot.records("groups", converter=converters.groups)
        }
        categories = {
            record.categoryID: record
            for _, record in snapshot.records(
                "categories", converter=converters.categories
            )
        }
        market_groups = snapshot.market_groups()
        meta_groups = {
            record.metaGroupID: record
            for _, record in snapshot.records(
                "metaGroups", converter=converters.metaGroups
            )
        }

    return release_id, [
        _build_row(
            record=dataset[type_id],
            release_id=release_id,
            groups=groups,
            categories=categories,
            market_groups=market_groups,
            meta_groups=meta_groups,
        )
        for type_id in sorted(dataset)
    ]


def _build_row(
    *,
    record: TypesRecord,
    release_id: str,
    groups: dict[int, GroupsRecord],
    categories: dict[int, CategoriesRecord],
    market_groups: dict[int, DerivedMarketGroup],
    meta_groups: dict[int, MetaGroupsRecord],
) -> dict[str, object]:
    """Add names for a type's referenced group, category, and market metadata."""
    group = groups.get(record.groupID)
    if group is None:
        raise ValueError(
            f"types in release {release_id}: type {record.typeID} refers to "
            f"missing group {record.groupID}"
        )
    category = categories.get(group.categoryID)
    if category is None:
        raise ValueError(
            f"groups in release {release_id}: group {group.groupID} refers to "
            f"missing category {group.categoryID}"
        )
    market_group = (
        market_groups.get(record.marketGroupID)
        if isinstance(record.marketGroupID, int)
        else None
    )
    meta_group = (
        meta_groups.get(record.metaGroupID)
        if isinstance(record.metaGroupID, int)
        else None
    )
    if isinstance(record.marketGroupID, int) and market_group is None:
        raise ValueError(
            f"types in release {release_id}: type {record.typeID} refers to "
            f"missing market group {record.marketGroupID}"
        )
    if isinstance(record.metaGroupID, int) and meta_group is None:
        raise ValueError(
            f"types in release {release_id}: type {record.typeID} refers to "
            f"missing meta group {record.metaGroupID}"
        )
    if market_group is not None and not market_group.path_names:
        raise ValueError(
            f"Derived market group {record.marketGroupID} for release {release_id} "
            "has an empty path"
        )
    values: dict[str, object] = {
        field.name: getattr(record, field.name)
        for field in msgspec.structs.fields(TypesRecord)
    }
    for key, value in values.items():
        if isinstance(value, msgspec.UnsetType):
            values[key] = None
        elif isinstance(value, Localized):
            values[key] = value.en
    return {
        **values,
        "group_name": group.name.en,
        "categoryID": group.categoryID,
        "category_name": category.name.en,
        "market_group_name": market_group.path_names[-1] if market_group else "",
        "meta_group_name": meta_group.name.en if meta_group is not None else "",
        "market_group_path": (
            "/".join(market_group.path_names) if market_group is not None else ""
        ),
    }
