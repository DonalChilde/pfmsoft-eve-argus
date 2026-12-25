"""Release-pinned market-history selection and active-type discovery."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum

from pfmsoft.eve_link import EsiFailure, EveLink

from pfmsoft.eve_argus.esi import fetch as EsiFetch
from pfmsoft.eve_argus.esi import validate as EsiValidate
from pfmsoft.eve_argus.helpers.market_groups import filter_type_ids_by_market_path
from pfmsoft.eve_argus.models.types import Language
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import (
    BlueprintRecord,
    MarketGroupPath,
    RegionRecord,
    TypeMaterialsRecord,
    TypeRecord,
    open_static_snapshot,
)
from pfmsoft.eve_argus.static.market_paths import (
    DerivedMarketGroup,
    LegacyPublishedMarketType,
)

type SelectionType = LegacyPublishedMarketType | TypeRecord


class SelectionMode(StrEnum):
    """Source of market-history type IDs."""

    EXPLICIT = "explicit"
    VALIDATED = "validated"
    ACTIVE = "active"
    MARKET = "market"
    INDUSTRY = "industry"
    SCRAPMETAL = "scrapmetal"


class HistorySelectionError(ValueError):
    """A market-history selection does not meet its requested criteria."""


class HistoryTypeSelectionError(HistorySelectionError):
    """Explicitly validated type IDs are absent, unpublished, or nonmarket."""


@dataclass(frozen=True, slots=True, kw_only=True)
class HistorySelectionRequest:
    """Region and type criteria, independent of input presentation.

    Explicit and validated modes require type IDs and do not accept group
    filters. Other modes derive their candidates and must not supply type IDs.
    """

    region_ids: tuple[int, ...]
    mode: SelectionMode
    type_ids: frozenset[int] = frozenset()
    include: frozenset[int] = frozenset()
    exclude: frozenset[int] = frozenset()


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoryStaticSelection:
    """Static selection data copied from one release after its lock is released."""

    release_id: str
    request: HistorySelectionRequest
    regions: dict[int, RegionRecord]
    types: dict[int, TypeRecord]
    selected_ids: set[int]
    excluded_ids: set[int]
    unpublished_ids: set[int]
    market_ids: set[int]
    industry_ids: set[int]
    language: Language | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoryRegionSelection:
    """A region's selected types and exclusions from its discovered candidates.

    `nonmarket_count` includes unknown IDs; group-filter exclusions are not
    counted. Counts and unknown IDs apply to active and industry modes.
    """

    type_ids: set[int]
    unknown_ids: tuple[int, ...] = ()
    unpublished_count: int = 0
    nonmarket_count: int = 0


async def active_type_ids(
    esi_link: EveLink,
    *,
    region_id: int,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> set[int]:
    """Discover regional active types through ESI's paginated request flow.

    Raises:
        ValueError: If ESI returns a failed response or invalid type data.
    """
    response = await EsiFetch.market_types(
        esi_link,
        region_id=region_id,
        compatibility_date=compatibility_date,
        language=language,
    )
    if isinstance(response.result, EsiFailure):
        raise ValueError(
            response.result.error.message.strip()
            or "ESI request failed without an error reason from eve-link."
        )
    return set(EsiValidate.market_types(response).type_ids)


def select_market_type_ids(
    *,
    market_groups: Mapping[int, DerivedMarketGroup | MarketGroupPath],
    types: Mapping[int, SelectionType],
    include: set[int],
    exclude: set[int],
) -> set[int]:
    """Validate native paths or legacy groups and select published market types.

    Raises:
        ValueError: If datasets are missing, filters are unknown, or published
            type/group references are inconsistent.
    """
    if not market_groups or not types:
        raise ValueError("Static market groups and published types must be populated.")
    unknown = (include | exclude) - market_groups.keys()
    if unknown:
        raise ValueError(f"Unknown market group IDs: {sorted(unknown)}")

    published_ids = {key for key, record in types.items() if record.published is True}
    for type_id in published_ids:
        record = types[type_id]
        if _type_id(record) != type_id:
            raise ValueError(f"Static type key {type_id} disagrees with record ID.")
        group_id = _market_group_id(record)
        if isinstance(group_id, int) and group_id not in market_groups:
            raise ValueError(f"Missing market group {group_id} for type {type_id}.")
    members: dict[int, set[int]] = {}
    for type_id in published_ids:
        group_id = _market_group_id(types[type_id])
        if isinstance(group_id, int):
            members.setdefault(group_id, set()).add(type_id)
    selected: set[int] = set()
    excluded: set[int] = set()
    for group_id, group in market_groups.items():
        if isinstance(group, DerivedMarketGroup):
            path_ids, path_names = group.path_ids, group.path_names
            type_ids = set(group.type_ids)
        else:
            path_ids, path_names = group
            type_ids = members.get(group_id, set())
        if (
            not path_ids
            or len(path_ids) != len(path_names)
            or path_ids[-1] != group_id
            or not set(path_ids) <= market_groups.keys()
        ):
            raise ValueError(f"Invalid market path for group {group_id}.")
        for type_id in type_ids:
            if (
                type_id in published_ids
                and _market_group_id(types[type_id]) != group_id
            ):
                raise ValueError(
                    f"Market group {group_id} has an inconsistent reference to type {type_id}."
                )
        if not include or not include.isdisjoint(path_ids):
            selected.update(type_ids)
        if not exclude.isdisjoint(path_ids):
            excluded.update(type_ids)
    return (selected - excluded) & published_ids


def validate_market_type_ids(
    type_ids: Collection[int], *, types: Mapping[int, SelectionType]
) -> None:
    """Check that every requested type is published and market-listed."""
    unknown = sorted(type_id for type_id in type_ids if type_id not in types)
    known = [types[type_id] for type_id in type_ids if type_id in types]
    unpublished = sorted(
        _type_id(record) for record in known if record.published is not True
    )
    nonmarket = sorted(
        _type_id(record)
        for record in known
        if record.published is True and not isinstance(_market_group_id(record), int)
    )
    problems = [
        f"{label} type IDs: {ids}"
        for label, ids in (
            ("unknown", unknown),
            ("unpublished", unpublished),
            ("nonmarket", nonmarket),
        )
        if ids
    ]
    if problems:
        raise HistoryTypeSelectionError(
            "Invalid selection types: " + "; ".join(problems)
        )


def _type_id(record: SelectionType) -> int:
    return record.type_id if isinstance(record, TypeRecord) else record.typeID


def _market_group_id(record: SelectionType) -> object:
    return (
        record.market_group_id
        if isinstance(record, TypeRecord)
        else record.marketGroupID
    )


def _industry_type_ids(blueprints: Mapping[int, BlueprintRecord]) -> set[int]:
    result: set[int] = set()
    for blueprint in blueprints.values():
        result.add(blueprint.blueprint_type_id)
        for activity in blueprint.activities.values():
            result.update(item.type_id for item in activity.materials or ())
            result.update(item.type_id for item in activity.products or ())
    return result


def _material_type_ids(materials: Mapping[int, TypeMaterialsRecord]) -> set[int]:
    return set(materials) | {
        material.material_type_id
        for record in materials.values()
        for material in record.materials
    }


def _validate_regions(
    request: HistorySelectionRequest,
    regions: Mapping[int, RegionRecord],
) -> None:
    unknown_regions = set(request.region_ids) - regions.keys()
    single_pair = (
        request.mode is SelectionMode.EXPLICIT
        and len(set(request.region_ids)) == 1
        and len(request.type_ids) == 1
    )
    if unknown_regions and not single_pair:
        raise HistorySelectionError(f"Unknown region IDs: {sorted(unknown_regions)}")


def _prepare_argus_selection(
    settings: EveArgusSettings, *, request: HistorySelectionRequest
) -> HistoryStaticSelection:
    with open_static_snapshot(settings) as snapshot:
        regions: dict[int, RegionRecord] = dict(snapshot.regions())
        _validate_regions(request, regions)
        types: dict[int, TypeRecord] = dict(snapshot.types())
        if request.mode is SelectionMode.VALIDATED:
            validate_market_type_ids(request.type_ids, types=types)
        selected_ids = set(request.type_ids)
        excluded_ids: set[int] = set()
        if (
            request.mode in (SelectionMode.MARKET, SelectionMode.SCRAPMETAL)
            or request.include
            or request.exclude
        ):
            groups = snapshot.market_group_paths()
            try:
                selected_ids = select_market_type_ids(
                    market_groups=groups,
                    types=types,
                    include=set(request.include),
                    exclude=set(request.exclude),
                )
            except ValueError as error:
                raise HistorySelectionError(str(error)) from error
            if request.exclude:
                excluded_ids = select_market_type_ids(
                    market_groups=groups,
                    types=types,
                    include=set(request.exclude),
                    exclude=set(),
                )
        unpublished_ids = {
            type_id for type_id, record in types.items() if record.published is not True
        }
        market_ids = {
            type_id
            for type_id, record in types.items()
            if isinstance(_market_group_id(record), int)
        }
        industry_ids: set[int] = set()
        if request.mode is SelectionMode.INDUSTRY:
            blueprints = snapshot.blueprints()
            if not blueprints:
                raise HistorySelectionError(
                    "Static blueprints dataset must be populated."
                )
            industry_ids = _industry_type_ids(blueprints)
        if request.mode is SelectionMode.SCRAPMETAL:
            materials = snapshot.type_materials()
            if not materials:
                raise HistorySelectionError(
                    "Static type materials dataset must be populated."
                )
            selected_ids &= _material_type_ids(materials)
        return HistoryStaticSelection(
            release_id=snapshot.release_id,
            request=request,
            regions=regions,
            types=types,
            selected_ids=selected_ids,
            excluded_ids=excluded_ids,
            unpublished_ids=unpublished_ids,
            market_ids=market_ids,
            industry_ids=industry_ids,
            language=settings.language,
        )


def prepare_history_selection(
    settings: EveArgusSettings,
    *,
    request: HistorySelectionRequest,
    argus_static: bool = False,
) -> HistoryStaticSelection:
    """Copy and validate selection inputs under one short-lived release lock.

    Explicit IDs are unrestricted; validated IDs must be published and
    market-listed. A single explicit pair may refer to an unknown region.
    No ESI requests are made, and the static lock is released before returning.
    The opt-in Argus path does not acquire the legacy lock or fall back to Eve-SD.

    Raises:
        HistorySelectionError: If selection options or requested IDs are invalid.
        ValueError: If static records are corrupt or incompatible.
    """
    if not request.region_ids:
        raise HistorySelectionError("Select at least one region.")
    if type(request.mode) is not SelectionMode:
        raise HistorySelectionError("Invalid history selection mode.")
    explicit = request.mode in (SelectionMode.EXPLICIT, SelectionMode.VALIDATED)
    if explicit and not request.type_ids:
        raise HistorySelectionError("Select at least one type ID.")
    if not explicit and request.type_ids:
        raise HistorySelectionError("Type IDs cannot be combined with this mode.")
    if explicit and (request.include or request.exclude):
        raise HistorySelectionError(
            "Market-group filters cannot be combined with explicit type IDs."
        )
    if argus_static:
        return _prepare_argus_selection(settings, request=request)
    from pfmsoft.eve_argus.application._legacy_industry_inputs import legacy_blueprint
    from pfmsoft.eve_argus.application._legacy_materials import legacy_materials
    from pfmsoft.eve_argus.application._legacy_regions import legacy_region
    from pfmsoft.eve_argus.application._legacy_types import legacy_type
    from pfmsoft.eve_argus.eve_sde_msgspec import converters
    from pfmsoft.eve_argus.static.snapshot import open_snapshot

    with open_snapshot(settings) as snapshot:
        regions: dict[int, RegionRecord] = {}
        for key, record in snapshot.records(
            "mapRegions", converter=converters.mapRegions
        ):
            if key != record.regionID:
                raise ValueError(f"Static region key {key!r} disagrees with record ID.")
            regions[record.regionID] = legacy_region(record)
        _validate_regions(request, regions)
        types: dict[int, TypeRecord] = {}
        for key, record in snapshot.records("types", converter=converters.types):
            if key != record.typeID:
                raise ValueError(f"Static type key {key!r} disagrees with record ID.")
            types[record.typeID] = legacy_type(record)
        if request.mode is SelectionMode.VALIDATED:
            validate_market_type_ids(request.type_ids, types=types)
        selected_ids = set(request.type_ids)
        excluded_ids: set[int] = set()
        if (
            request.mode in (SelectionMode.MARKET, SelectionMode.SCRAPMETAL)
            or request.include
            or request.exclude
        ):
            groups = snapshot.market_groups()
            try:
                selected_ids = select_market_type_ids(
                    market_groups=groups,
                    types=types,
                    include=set(request.include),
                    exclude=set(request.exclude),
                )
            except ValueError as error:
                raise HistorySelectionError(str(error)) from error
            if request.exclude:
                excluded_ids = filter_type_ids_by_market_path(
                    groups, include=set(request.exclude)
                )
        unpublished_ids = {
            type_id for type_id, record in types.items() if record.published is not True
        }
        market_ids = {
            type_id
            for type_id, record in types.items()
            if isinstance(_market_group_id(record), int)
        }
        industry_ids: set[int] = set()
        if request.mode is SelectionMode.INDUSTRY:
            blueprint_records = snapshot.records(
                "blueprints", converter=converters.blueprints
            )
            if not blueprint_records:
                raise HistorySelectionError(
                    "Static blueprints dataset must be populated."
                )
            blueprints: dict[int, BlueprintRecord] = {}
            for key, blueprint in blueprint_records:
                if key != blueprint.blueprintTypeID:
                    raise ValueError(
                        f"Static blueprint key {key!r} disagrees with record ID."
                    )
                blueprints[blueprint.blueprintTypeID] = legacy_blueprint(blueprint)
            industry_ids = _industry_type_ids(blueprints)
        if request.mode is SelectionMode.SCRAPMETAL:
            material_records = snapshot.records(
                "typeMaterials", converter=converters.typeMaterials
            )
            type_materials: dict[int, TypeMaterialsRecord] = {}
            for key, record in material_records:
                if key != record.typeID:
                    raise ValueError(
                        f"Static type-material key {key!r} disagrees with record ID."
                    )
                type_materials[record.typeID] = legacy_materials(record)
            if not type_materials:
                raise HistorySelectionError(
                    "Static type materials dataset must be populated."
                )
            selected_ids &= _material_type_ids(type_materials)
        return HistoryStaticSelection(
            release_id=snapshot.release_id,
            request=request,
            regions=regions,
            types=types,
            selected_ids=selected_ids,
            excluded_ids=excluded_ids,
            unpublished_ids=unpublished_ids,
            market_ids=market_ids,
            industry_ids=industry_ids,
            language=settings.language,
        )


async def resolve_history_region(
    selection: HistoryStaticSelection,
    *,
    region_id: int,
    esi_link: EveLink | None = None,
    compatibility_date: str | None = None,
) -> HistoryRegionSelection:
    """Resolve one region's IDs, discovering active types only when requested.

    The caller owns the optional ESI client. Unknown, unpublished and nonmarket
    active/industry candidates are excluded and reported in the result. The
    static lock is not held during discovery.

    Raises:
        HistorySelectionError: If the region was not selected or active mode
            was requested without an ESI client.
        ValueError: If active-type discovery returns invalid data.
    """
    request = selection.request
    if region_id not in request.region_ids:
        raise HistorySelectionError(f"Region {region_id} was not selected.")
    if request.mode is SelectionMode.ACTIVE:
        if esi_link is None:
            raise HistorySelectionError("Active selection requires an ESI client.")
        candidates = set(
            await active_type_ids(
                esi_link,
                region_id=region_id,
                compatibility_date=compatibility_date,
                language=selection.language,
            )
        )
    elif request.mode is SelectionMode.INDUSTRY:
        candidates = set(selection.industry_ids)
    else:
        return HistoryRegionSelection(type_ids=set(selection.selected_ids))

    unpublished_count = len(candidates & selection.unpublished_ids)
    candidates -= selection.unpublished_ids
    unknown_ids = tuple(sorted(candidates - selection.types.keys()))
    nonmarket_count = len(candidates - selection.market_ids)
    candidates &= selection.market_ids
    if request.include:
        candidates &= selection.selected_ids
    candidates -= selection.excluded_ids
    return HistoryRegionSelection(
        type_ids=candidates,
        unknown_ids=unknown_ids,
        unpublished_count=unpublished_count,
        nonmarket_count=nonmarket_count,
    )
