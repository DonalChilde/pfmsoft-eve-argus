"""Typed request builders for the supported ESI operations."""

import msgspec
from pfmsoft.eve_link import EsiRequest
from pfmsoft.eve_link.models import EsiAuthorization, JsonValue

from pfmsoft.eve_argus.esi_source.constants import (
    ESI_COMPATIBILITY_DATE,
    UNIVERSE_NAMES_BATCH_SIZE,
)
from pfmsoft.eve_argus.esi_source.errors import EsiInputError
from pfmsoft.eve_argus.models.types import Language, LanguageEnum


def _language_header(
    language: Language | None,
) -> dict[str, JsonValue] | msgspec.UnsetType:
    if language is not None and (
        not isinstance(language, str) or language not in LanguageEnum
    ):
        raise EsiInputError(f"Unsupported ESI language: {language}")
    return msgspec.UNSET if language is None else {"Accept-Language": language}


def _positive_id(value: int, name: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise EsiInputError(f"{name} ID must be a positive integer.")


def _request(
    operation_id: str,
    *,
    language: Language | None = None,
    path_parameters: dict[str, JsonValue] | msgspec.UnsetType = msgspec.UNSET,
    query_parameters: dict[str, JsonValue] | msgspec.UnsetType = msgspec.UNSET,
    request_body: JsonValue | msgspec.UnsetType = msgspec.UNSET,
    authorization: EsiAuthorization | msgspec.UnsetType = msgspec.UNSET,
) -> EsiRequest:
    return EsiRequest(
        operation_id=operation_id,
        compatibility_date=ESI_COMPATIBILITY_DATE,
        header_parameters=_language_header(language),
        path_parameters=path_parameters,
        query_parameters=query_parameters,
        request_body=request_body,
        authorization=authorization,
    )


def market_history(
    *,
    region_id: int,
    type_id: int,
    language: Language | None = None,
) -> EsiRequest:
    """Build one regional market-history request."""
    _positive_id(region_id, "Region")
    _positive_id(type_id, "Type")
    return _request(
        "GetMarketsRegionIdHistory",
        language=language,
        path_parameters={"region_id": region_id},
        query_parameters={"type_id": type_id},
    )


def system_cost_indices(*, language: Language | None = None) -> EsiRequest:
    """Build a request for industry system cost indices."""
    return _request("GetIndustrySystems", language=language)


def region_market_orders(
    *,
    region_id: int,
    language: Language | None = None,
) -> EsiRequest:
    """Build a request for all market orders in one region."""
    _positive_id(region_id, "Region")
    return _request(
        "GetMarketsRegionIdOrders",
        language=language,
        path_parameters={"region_id": region_id},
        query_parameters={"order_type": "all"},
    )


def markets_prices(*, language: Language | None = None) -> EsiRequest:
    """Build a global market-prices request."""
    return _request("GetMarketsPrices", language=language)


def _universe_names(
    ids: list[int],
    *,
    language: Language | None = None,
) -> EsiRequest:
    if not ids or len(ids) > UNIVERSE_NAMES_BATCH_SIZE:
        raise EsiInputError(
            f"Universe-name request must contain 1 to {UNIVERSE_NAMES_BATCH_SIZE} IDs."
        )
    for item_id in ids:
        _positive_id(item_id, "Universe name")
    return _request("PostUniverseNames", language=language, request_body=ids)


def corporation_industry_jobs(
    *,
    corporation_id: int,
    character_id: int,
    credential_name: str,
    language: Language | None = None,
) -> EsiRequest:
    """Build an authenticated corporation industry-jobs request."""
    _positive_id(corporation_id, "Corporation")
    _positive_id(character_id, "Character")
    if not isinstance(credential_name, str) or not credential_name.strip():
        raise EsiInputError("ESI credential name must not be empty.")
    return _request(
        "GetCorporationsCorporationIdIndustryJobs",
        language=language,
        path_parameters={"corporation_id": corporation_id},
        query_parameters={"include_completed": True},
        authorization=EsiAuthorization(
            character_id=character_id,
            credential_name=credential_name,
        ),
    )


def corporation_blueprints(
    *,
    corporation_id: int,
    character_id: int,
    credential_name: str,
    language: Language | None = None,
) -> EsiRequest:
    """Build an authenticated corporation blueprints request."""
    _positive_id(corporation_id, "Corporation")
    _positive_id(character_id, "Character")
    if not isinstance(credential_name, str) or not credential_name.strip():
        raise EsiInputError("ESI credential name must not be empty.")
    return _request(
        "GetCorporationsCorporationIdBlueprints",
        language=language,
        path_parameters={"corporation_id": corporation_id},
        authorization=EsiAuthorization(
            character_id=character_id,
            credential_name=credential_name,
        ),
    )


def universe_type_ids(*, language: Language | None = None) -> EsiRequest:
    """Build a request for all EVE universe type IDs."""
    return _request("GetUniverseTypes", language=language)


def market_types(
    *,
    region_id: int,
    language: Language | None = None,
) -> EsiRequest:
    """Build a request for market type IDs in one region."""
    _positive_id(region_id, "Region")
    return _request(
        "GetMarketsRegionIdTypes",
        language=language,
        path_parameters={"region_id": region_id},
    )
