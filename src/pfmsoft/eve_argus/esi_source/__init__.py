"""Typed ESI acquisition and response conversion for Eve-Argus.

The package builds requests for one pinned ESI compatibility date and executes
them through an injected EveLink client. It validates responses but does not
own transport setup, persistence, or application workflows.
"""

from pfmsoft.eve_argus.esi_source.constants import ESI_COMPATIBILITY_DATE
from pfmsoft.eve_argus.esi_source.errors import (
    EsiCorrelationError,
    EsiInputError,
    EsiRequestError,
    EsiResponseValidationError,
    EsiSourceError,
    ObserverError,
    UniverseNamesAggregateError,
)
from pfmsoft.eve_argus.esi_source.models import (
    BlueprintLocationFlag,
    CorporationBlueprintsResponse,
    CorporationIndustryJobsResponse,
    CostIndicesActivity,
    FetchFailure,
    FetchOutcome,
    FetchSuccess,
    IndustryJobStatus,
    MarketHistoryResponse,
    MarketOrderRange,
    MarketPricesResponse,
    RegionMarketOrdersResponse,
    RegionMarketTypeIdsResponse,
    RequestIdentity,
    ResponseMetadata,
    SystemCostIndicesResponse,
    UniverseNameCategory,
    UniverseNamesResponse,
    UniverseTypeIdsResponse,
)
from pfmsoft.eve_argus.esi_source.source import EsiSource, ProgressReporter

__all__ = [
    "ESI_COMPATIBILITY_DATE",
    "BlueprintLocationFlag",
    "CostIndicesActivity",
    "CorporationBlueprintsResponse",
    "CorporationIndustryJobsResponse",
    "EsiCorrelationError",
    "EsiInputError",
    "EsiRequestError",
    "EsiResponseValidationError",
    "EsiSource",
    "EsiSourceError",
    "FetchFailure",
    "FetchOutcome",
    "FetchSuccess",
    "IndustryJobStatus",
    "MarketHistoryResponse",
    "MarketOrderRange",
    "MarketPricesResponse",
    "ObserverError",
    "ProgressReporter",
    "RegionMarketOrdersResponse",
    "RegionMarketTypeIdsResponse",
    "RequestIdentity",
    "ResponseMetadata",
    "SystemCostIndicesResponse",
    "UniverseNamesAggregateError",
    "UniverseNamesResponse",
    "UniverseNameCategory",
    "UniverseTypeIdsResponse",
    "requests",
    "responses",
]

from pfmsoft.eve_argus.esi_source import requests, responses
