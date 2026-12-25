"""Fetch functions for ESI endpoints."""

from itertools import batched

import msgspec
from pfmsoft.eve_link import EsiRequest, EsiResult, EveLink
from pfmsoft.eve_link.models import EsiAuthorization, JsonValue

from pfmsoft.eve_argus.models.types import Language, LanguageEnum


def _language_header(
    language: Language | None,
) -> dict[str, JsonValue] | msgspec.UnsetType:
    if language is not None and language not in LanguageEnum:
        raise ValueError(f"Unsupported ESI language: {language}")
    return msgspec.UNSET if language is None else {"Accept-Language": language}


async def _run(esi_link: EveLink, request: EsiRequest) -> EsiResult:
    """Consume the complete single-request job, including terminal errors."""
    async with esi_link.run(request) as job:
        results = [result async for result in job.results()]
    if len(results) != 1:
        raise RuntimeError(f"Expected one ESI result, received {len(results)}.")
    return results[0]


async def market_history(
    esi_link: EveLink,
    *,
    region_id: int,
    type_id: int,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> EsiResult:
    """Fetch market history from ESI."""
    return await _run(
        esi_link,
        EsiRequest(
            operation_id="GetMarketsRegionIdHistory",
            compatibility_date=compatibility_date,
            header_parameters=_language_header(language),
            path_parameters={"region_id": region_id},
            query_parameters={"type_id": type_id},
        ),
    )


async def system_cost_indices(
    esi_link: EveLink,
    *,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> EsiResult:
    """Fetch system cost indices from ESI."""
    return await _run(
        esi_link,
        EsiRequest(
            operation_id="GetIndustrySystems",
            compatibility_date=compatibility_date,
            header_parameters=_language_header(language),
        ),
    )


async def region_market_orders(
    esi_link: EveLink,
    *,
    region_id: int,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> EsiResult:
    """Fetch market orders for a region."""
    return await _run(
        esi_link,
        EsiRequest(
            operation_id="GetMarketsRegionIdOrders",
            compatibility_date=compatibility_date,
            header_parameters=_language_header(language),
            path_parameters={"region_id": region_id},
            query_parameters={"order_type": "all"},
        ),
    )


async def markets_prices(
    esi_link: EveLink,
    *,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> EsiResult:
    """Fetch market prices from ESI."""
    return await _run(
        esi_link,
        EsiRequest(
            operation_id="GetMarketsPrices",
            compatibility_date=compatibility_date,
            header_parameters=_language_header(language),
        ),
    )


async def universe_names(
    esi_link: EveLink,
    *,
    ids: set[int],
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> list[EsiResult]:
    """Fetch universe names in batches of at most 950."""
    headers = _language_header(language)
    requests = [
        EsiRequest(
            operation_id="PostUniverseNames",
            compatibility_date=compatibility_date,
            header_parameters=headers,
            request_body=list(batch),
        )
        for batch in batched(ids, 950, strict=False)
    ]
    if not requests:
        return []
    async with esi_link.run(requests) as job:
        return [result async for result in job.results()]


async def corporation_industry_jobs(
    esi_link: EveLink,
    *,
    corporation_id: int,
    character_id: int,
    credential_name: str,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> EsiResult:
    """Fetch corporation industry jobs."""
    return await _run(
        esi_link,
        EsiRequest(
            operation_id="GetCorporationsCorporationIdIndustryJobs",
            compatibility_date=compatibility_date,
            header_parameters=_language_header(language),
            path_parameters={"corporation_id": corporation_id},
            query_parameters={"include_completed": True},
            authorization=EsiAuthorization(
                character_id=character_id,
                credential_name=credential_name,
            ),
        ),
    )


async def corporation_blueprints(
    esi_link: EveLink,
    *,
    corporation_id: int,
    character_id: int,
    credential_name: str,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> EsiResult:
    """Fetch corporation blueprints."""
    return await _run(
        esi_link,
        EsiRequest(
            operation_id="GetCorporationsCorporationIdBlueprints",
            compatibility_date=compatibility_date,
            header_parameters=_language_header(language),
            path_parameters={"corporation_id": corporation_id},
            authorization=EsiAuthorization(
                character_id=character_id,
                credential_name=credential_name,
            ),
        ),
    )


async def universe_type_ids(
    esi_link: EveLink,
    *,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> EsiResult:
    """Fetch universe type IDs."""
    return await _run(
        esi_link,
        EsiRequest(
            operation_id="GetUniverseTypes",
            compatibility_date=compatibility_date,
            header_parameters=_language_header(language),
        ),
    )


async def market_types(
    esi_link: EveLink,
    *,
    region_id: int,
    compatibility_date: str | None = None,
    language: Language | None = None,
) -> EsiResult:
    """Fetch market types for a region."""
    return await _run(
        esi_link,
        EsiRequest(
            operation_id="GetMarketsRegionIdTypes",
            compatibility_date=compatibility_date,
            header_parameters=_language_header(language),
            path_parameters={"region_id": region_id},
        ),
    )
