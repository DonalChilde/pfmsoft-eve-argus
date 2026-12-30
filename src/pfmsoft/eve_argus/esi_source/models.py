"""Validated ESI response models and typed source outcomes."""

from datetime import date as Date
from datetime import datetime
from enum import StrEnum

import msgspec
from pfmsoft.eve_link import EsiResult

from pfmsoft.eve_argus.esi_source.errors import EsiSourceError


class CostIndicesActivity(StrEnum):
    """Supported industry cost-index activities."""

    COPYING = "copying"
    DUPLICATING = "duplicating"
    INVENTION = "invention"
    MANUFACTURING = "manufacturing"
    NONE = "none"
    REACTION = "reaction"
    RESEARCHING_MATERIAL_EFFICIENCY = "researching_material_efficiency"
    RESEARCHING_TECHNOLOGY = "researching_technology"
    RESEARCHING_TIME_EFFICIENCY = "researching_time_efficiency"
    REVERSE_ENGINEERING = "reverse_engineering"


class UniverseNameCategory(StrEnum):
    """Supported categories in universe-name responses."""

    ALLIANCE = "alliance"
    CHARACTER = "character"
    CONSTELLATION = "constellation"
    CORPORATION = "corporation"
    FACTION = "faction"
    INVENTORY_TYPE = "inventory_type"
    REGION = "region"
    SOLAR_SYSTEM = "solar_system"
    STATION = "station"


class IndustryJobStatus(StrEnum):
    """Supported corporation industry-job statuses."""

    ACTIVE = "active"
    CANCELLED = "cancelled"
    DELIVERED = "delivered"
    PAUSED = "paused"
    READY = "ready"
    REVERTED = "reverted"


class MarketOrderRange(StrEnum):
    """Supported market-order ranges."""

    STATION = "station"
    REGION = "region"
    SOLAR_SYSTEM = "solarsystem"
    ONE = "1"
    TWO = "2"
    THREE = "3"
    FOUR = "4"
    FIVE = "5"
    TEN = "10"
    TWENTY = "20"
    THIRTY = "30"
    FORTY = "40"


BlueprintLocationFlag = StrEnum(
    "BlueprintLocationFlag",
    {
        name.upper(): name
        for name in (
            "AssetSafety AutoFit Bonus Booster BoosterBay Capsule "
            "CapsuleerDeliveries Cargo CorpDeliveries CorpSAG1 CorpSAG2 "
            "CorpSAG3 CorpSAG4 CorpSAG5 CorpSAG6 CorpSAG7 "
            "CorporationGoalDeliveries CrateLoot Deliveries DroneBay "
            "DustBattle DustDatabank ExpeditionHold FighterBay FighterTube0 "
            "FighterTube1 FighterTube2 FighterTube3 FighterTube4 FleetHangar "
            "FrigateEscapeBay Hangar HangarAll HiSlot0 HiSlot1 HiSlot2 HiSlot3 "
            "HiSlot4 HiSlot5 HiSlot6 HiSlot7 HiddenModifiers Implant Impounded "
            "InfrastructureHangar JunkyardReprocessed JunkyardTrashed LoSlot0 "
            "LoSlot1 LoSlot2 LoSlot3 LoSlot4 LoSlot5 LoSlot6 LoSlot7 Locked "
            "MedSlot0 MedSlot1 MedSlot2 MedSlot3 MedSlot4 MedSlot5 MedSlot6 "
            "MedSlot7 MobileDepotHold MoonMaterialBay OfficeFolder Pilot "
            "PlanetSurface QuafeBay QuantumCoreRoom Reward RigSlot0 RigSlot1 "
            "RigSlot2 RigSlot3 RigSlot4 RigSlot5 RigSlot6 RigSlot7 "
            "SecondaryStorage ServiceSlot0 ServiceSlot1 ServiceSlot2 "
            "ServiceSlot3 ServiceSlot4 ServiceSlot5 ServiceSlot6 ServiceSlot7 "
            "ShipHangar ShipOffline Skill SkillInTraining SpecializedAmmoHold "
            "SpecializedAsteroidHold SpecializedCommandCenterHold "
            "SpecializedFuelBay SpecializedGasHold SpecializedIceHold "
            "SpecializedIndustrialShipHold SpecializedLargeShipHold "
            "SpecializedMaterialBay SpecializedMediumShipHold "
            "SpecializedMineralHold SpecializedOreHold "
            "SpecializedPlanetaryCommoditiesHold SpecializedSalvageHold "
            "SpecializedShipHold SpecializedSmallShipHold StructureActive "
            "StructureFuel StructureInactive StructureOffline SubSystemBay "
            "SubSystemSlot0 SubSystemSlot1 SubSystemSlot2 SubSystemSlot3 "
            "SubSystemSlot4 SubSystemSlot5 SubSystemSlot6 SubSystemSlot7 "
            "Unlocked Wallet Wardrobe"
        ).split()
    },
    module=__name__,
)


class _ResponseModel(msgspec.Struct, kw_only=True, forbid_unknown_fields=True):
    """Base for response data validated against the pinned ESI schema."""


class ResponseMetadata(_ResponseModel):
    """Source timestamps represented as UTC ISO 8601 strings."""

    received_at: str
    expires_at: str | None = None


class MarketHistory_Day(_ResponseModel):
    """One daily market-history record."""

    average: float
    date: Date
    highest: float
    lowest: float
    order_count: int
    volume: int


class SystemCostIndices_Activity(_ResponseModel):
    """One system industry cost index."""

    activity: CostIndicesActivity
    cost_index: float


class SystemCostIndices_System(_ResponseModel):
    """Industry cost indices for one solar system."""

    solar_system_id: int
    cost_indices: list[SystemCostIndices_Activity]


class RegionMarketOrders_Order(_ResponseModel):
    """One regional market order."""

    duration: int
    is_buy_order: bool
    issued: datetime
    location_id: int
    min_volume: int
    order_id: int
    price: float
    range: MarketOrderRange
    system_id: int
    type_id: int
    volume_remain: int
    volume_total: int


class MarketPrices_Price(_ResponseModel):
    """One adjusted or average market price."""

    type_id: int
    average_price: float | None = None
    adjusted_price: float | None = None


class UniverseNames_Name(_ResponseModel):
    """One resolved universe name."""

    category: UniverseNameCategory
    id: int
    name: str


class CorporationIndustryJobs_Job(_ResponseModel):
    """One corporation industry job."""

    activity_id: int
    blueprint_id: int
    blueprint_location_id: int
    blueprint_type_id: int
    duration: int
    end_date: datetime
    facility_id: int
    installer_id: int
    job_id: int
    location_id: int
    output_location_id: int
    runs: int
    start_date: datetime
    status: IndustryJobStatus
    completed_character_id: int | None = None
    completed_date: datetime | None = None
    cost: float | None = None
    licensed_runs: int | None = None
    pause_date: datetime | None = None
    probability: float | None = None
    product_type_id: int | None = None
    successful_runs: int | None = None


class CorporationBlueprints_Blueprint(_ResponseModel):
    """One corporation blueprint record."""

    item_id: int
    type_id: int
    location_id: int
    location_flag: BlueprintLocationFlag
    quantity: int
    time_efficiency: int
    material_efficiency: int
    runs: int


class MarketHistoryResponse(_ResponseModel):
    """Market history for one region and inventory type."""

    metadata: ResponseMetadata
    region_id: int
    type_id: int
    history: list[MarketHistory_Day]


class SystemCostIndicesResponse(_ResponseModel):
    """Industry cost indices for all solar systems."""

    metadata: ResponseMetadata
    systems: list[SystemCostIndices_System]


class RegionMarketOrdersResponse(_ResponseModel):
    """All market orders returned for one region."""

    metadata: ResponseMetadata
    region_id: int
    orders: list[RegionMarketOrders_Order]


class MarketPricesResponse(_ResponseModel):
    """Market prices returned by the global prices endpoint."""

    metadata: ResponseMetadata
    prices: list[MarketPrices_Price]


class UniverseNamesResponse(_ResponseModel):
    """Resolved names and requested IDs for one complete lookup."""

    metadata: ResponseMetadata
    requested_ids: list[int]
    names: list[UniverseNames_Name]


class CorporationIndustryJobsResponse(_ResponseModel):
    """Industry jobs for one corporation."""

    metadata: ResponseMetadata
    corporation_id: int
    jobs: list[CorporationIndustryJobs_Job]


class CorporationBlueprintsResponse(_ResponseModel):
    """Blueprints for one corporation."""

    metadata: ResponseMetadata
    corporation_id: int
    blueprints: list[CorporationBlueprints_Blueprint]


class UniverseTypeIdsResponse(_ResponseModel):
    """All type IDs in the EVE universe."""

    metadata: ResponseMetadata
    type_ids: list[int]


class RegionMarketTypeIdsResponse(_ResponseModel):
    """Type IDs available in one region's market."""

    metadata: ResponseMetadata
    region_id: int
    type_ids: list[int]


class RequestIdentity(msgspec.Struct, frozen=True, kw_only=True):
    """Validated operation parameters correlated with one raw result."""

    operation_id: str
    path_parameters: dict[str, object]
    query_parameters: dict[str, object]
    request_body: object | None


class FetchSuccess[T](msgspec.Struct, frozen=True, kw_only=True):
    """A converted response and its original correlated result."""

    value: T
    raw_result: EsiResult
    request_identity: RequestIdentity


class FetchFailure(msgspec.Struct, frozen=True, kw_only=True):
    """An individual failed request or response conversion."""

    raw_result: EsiResult
    error: EsiSourceError
    request_identity: RequestIdentity | None


type FetchOutcome[T] = FetchSuccess[T] | FetchFailure
