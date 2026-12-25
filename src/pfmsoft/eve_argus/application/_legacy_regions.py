"""Convert legacy source regions to Argus static records."""

from pfmsoft.eve_argus.application._legacy_types import _optional
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import MapRegionsRecord
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import Position3D, RegionRecord
from pfmsoft.eve_argus.static.snapshot import StaticSnapshot


def legacy_region(record: MapRegionsRecord) -> RegionRecord:
    """Convert one legacy region using its English translations."""
    description = _optional(record.description)
    return RegionRecord(
        region_id=record.regionID,
        name=record.name.en,
        constellation_ids=tuple(record.constellationIDs),
        nebula_id=record.nebulaID,
        position=Position3D(
            x=record.position.x, y=record.position.y, z=record.position.z
        ),
        description=description.en if description is not None else None,
        faction_id=_optional(record.factionID),
        wormhole_class_id=_optional(record.wormholeClassID),
    )


def legacy_region_names(snapshot: StaticSnapshot) -> dict[int, str]:
    """Read English region names from a pinned legacy snapshot."""
    return {
        record.regionID: record.name.en
        for _, record in snapshot.records("mapRegions", converter=converters.mapRegions)
    }


def legacy_solar_system_scopes(snapshot: StaticSnapshot) -> dict[int, tuple[int, str]]:
    """Read each system's region and English name from a pinned legacy snapshot."""
    return {
        record.solarSystemID: (record.regionID, record.name.en)
        for _, record in snapshot.records(
            "mapSolarSystems", converter=converters.mapSolarSystems
        )
    }


def load_legacy_region_ids(settings: EveArgusSettings) -> set[int]:
    """Read legacy region IDs under the snapshot lock."""
    from pfmsoft.eve_argus.static.snapshot import open_snapshot

    with open_snapshot(settings) as snapshot:
        return {
            record.regionID
            for _, record in snapshot.records(
                "mapRegions", converter=converters.mapRegions
            )
        }
