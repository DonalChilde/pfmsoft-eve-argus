"""Market-group export records and legacy source conversion."""

from dataclasses import dataclass

from pfmsoft.eve_argus.settings import EveArgusSettings


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportMarketGroup:
    """Source-independent market-group export fields."""

    market_group_id: int
    description: str
    has_types: bool
    icon_id: int | None
    int_path: tuple[int, ...]
    name: str
    parent_group_id: int | None
    str_path: tuple[str, ...]
    types: tuple[int, ...]


def legacy_market_groups(
    settings: EveArgusSettings,
) -> tuple[str, dict[int, ExportMarketGroup]]:
    """Copy and validate legacy market-group data under the snapshot lock."""
    from pfmsoft.eve_argus.eve_sde_msgspec import converters
    from pfmsoft.eve_argus.eve_sde_msgspec.models import Localized
    from pfmsoft.eve_argus.static.snapshot import open_snapshot

    with open_snapshot(settings) as snapshot:
        release_id = snapshot.release_id
        derived = snapshot.market_groups()
        groups = snapshot.records("marketGroups", converter=converters.marketGroups)
        if {record.marketGroupID for _, record in groups} != derived.keys():
            raise ValueError(
                f"Derived market groups do not match release {release_id}. "
                "Fix the derived data or roll back to a compatible retained release."
            )
        dataset = {
            record.marketGroupID: ExportMarketGroup(
                market_group_id=record.marketGroupID,
                description=(
                    record.description.en
                    if isinstance(record.description, Localized)
                    else "NOT_DEFINED"
                ),
                has_types=record.hasTypes,
                icon_id=record.iconID if isinstance(record.iconID, int) else None,
                int_path=derived[record.marketGroupID].path_ids,
                name=record.name.en,
                parent_group_id=(
                    record.parentGroupID
                    if isinstance(record.parentGroupID, int)
                    else None
                ),
                str_path=derived[record.marketGroupID].path_names,
                types=derived[record.marketGroupID].type_ids,
            )
            for _, record in groups
        }
        return release_id, dataset
