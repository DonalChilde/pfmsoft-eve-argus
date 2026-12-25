"""Prepare history-selection inputs from the legacy static snapshot."""

from pfmsoft.eve_argus.application._legacy_industry_inputs import legacy_blueprint
from pfmsoft.eve_argus.application._legacy_materials import legacy_materials
from pfmsoft.eve_argus.application._legacy_regions import legacy_region
from pfmsoft.eve_argus.application._legacy_types import legacy_type
from pfmsoft.eve_argus.application.market_history_selection import (
    HistorySelectionError,
    HistorySelectionRequest,
    HistoryStaticSelection,
    SelectionMode,
    _industry_type_ids,
    _market_group_id,
    _material_type_ids,
    _validate_regions,
    select_market_type_ids,
    validate_market_type_ids,
)
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.helpers.market_groups import filter_type_ids_by_market_path
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import (
    BlueprintRecord,
    RegionRecord,
    TypeMaterialsRecord,
    TypeRecord,
)


def prepare_legacy_history_selection(
    settings: EveArgusSettings, *, request: HistorySelectionRequest
) -> HistoryStaticSelection:
    """Validate and copy legacy selection data under its release lock."""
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
