"""Validate and convert successful ESI results."""

from collections.abc import Mapping
from datetime import UTC, datetime

import msgspec
from pfmsoft.eve_link import EsiResult, EsiSuccess

from pfmsoft.eve_argus.esi_source.constants import ESI_COMPATIBILITY_DATE
from pfmsoft.eve_argus.esi_source.errors import (
    EsiCorrelationError,
    EsiRequestError,
    EsiResponseValidationError,
)
from pfmsoft.eve_argus.esi_source.models import (
    CorporationBlueprintsResponse,
    CorporationIndustryJobsResponse,
    MarketHistoryResponse,
    MarketPricesResponse,
    RegionMarketOrdersResponse,
    RegionMarketTypeIdsResponse,
    RequestIdentity,
    ResponseMetadata,
    SystemCostIndicesResponse,
    UniverseNamesResponse,
    UniverseTypeIdsResponse,
)


def request_identity(result: EsiResult, operation_id: str) -> RequestIdentity:
    """Validate and return the sanitized request identity for a result."""
    request = result.request
    if not isinstance(request, dict):
        raise EsiCorrelationError(result, "ESI result has no request correlation.")
    correlated_operation = request.get("operation_id")
    if correlated_operation != operation_id:
        raise EsiCorrelationError(
            result,
            f"Expected request operation {operation_id!r}, "
            f"received {correlated_operation!r}.",
        )
    compatibility_date = request.get("compatibility_date")
    if compatibility_date != ESI_COMPATIBILITY_DATE:
        raise EsiCorrelationError(
            result,
            "ESI result does not use the supported compatibility date "
            f"{ESI_COMPATIBILITY_DATE!r}.",
        )
    path_parameters = _parameter_mapping(result, request, "path_parameters")
    query_parameters = _parameter_mapping(result, request, "query_parameters")
    request_body = request.get("request_body")
    return RequestIdentity(
        operation_id=operation_id,
        path_parameters=dict(path_parameters),
        query_parameters=dict(query_parameters),
        request_body=request_body,
    )


def _parameter_mapping(
    result: EsiResult,
    request: dict[str, object],
    name: str,
) -> Mapping[str, object]:
    value = request.get(name, {})
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise EsiCorrelationError(
            result,
            f"ESI result has malformed {name} request correlation.",
        )
    return value


def _required_id(
    result: EsiResult,
    parameters: Mapping[str, object],
    name: str,
) -> int:
    value = parameters.get(name)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise EsiCorrelationError(
            result,
            f"ESI result is missing a valid {name} request ID.",
        )
    return value


def _required_ids(result: EsiResult, identity: RequestIdentity) -> list[int]:
    value = identity.request_body
    if not isinstance(value, list) or not value:
        raise EsiCorrelationError(
            result,
            "Universe-name result is missing its requested ID list.",
        )
    if any(
        not isinstance(item, int) or isinstance(item, bool) or item <= 0
        for item in value
    ):
        raise EsiCorrelationError(
            result,
            "Universe-name result has malformed requested IDs.",
        )
    return value


def _success(result: EsiResult, operation_id: str) -> EsiSuccess:
    if not isinstance(result.result, EsiSuccess):
        raise EsiRequestError(result, operation_id)
    return result.result


def _timestamp(
    result: EsiResult,
    operation_id: str,
    value: datetime | None,
    name: str,
    *,
    required: bool,
) -> str | None:
    if value is None:
        if required:
            raise EsiResponseValidationError(
                result, operation_id, f"missing required {name} timestamp."
            )
        return None
    if value.utcoffset() is None:
        raise EsiResponseValidationError(
            result, operation_id, f"{name} timestamp has no timezone."
        )
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _metadata(result: EsiResult, operation_id: str) -> ResponseMetadata:
    success = _success(result, operation_id)
    received_at = _timestamp(
        result,
        operation_id,
        success.received_at,
        "received_at",
        required=True,
    )
    assert received_at is not None
    return ResponseMetadata(
        received_at=received_at,
        expires_at=_timestamp(
            result,
            operation_id,
            success.expires_at,
            "expires_at",
            required=False,
        ),
    )


def _validate[M: msgspec.Struct](
    result: EsiResult,
    operation_id: str,
    model: type[M],
    values: dict[str, object],
) -> M:
    try:
        return msgspec.convert(values, type=model, strict=True)
    except msgspec.ValidationError as error:
        raise EsiResponseValidationError(
            result,
            operation_id,
            str(error),
        ) from error


def market_history(result: EsiResult) -> MarketHistoryResponse:
    """Convert one successful regional market-history result."""
    operation_id = "GetMarketsRegionIdHistory"
    identity = request_identity(result, operation_id)
    success = _success(result, operation_id)
    return _validate(
        result,
        operation_id,
        MarketHistoryResponse,
        {
            "metadata": _metadata(result, operation_id),
            "region_id": _required_id(result, identity.path_parameters, "region_id"),
            "type_id": _required_id(result, identity.query_parameters, "type_id"),
            "history": success.data,
        },
    )


def system_cost_indices(result: EsiResult) -> SystemCostIndicesResponse:
    """Convert system industry cost indices."""
    operation_id = "GetIndustrySystems"
    request_identity(result, operation_id)
    success = _success(result, operation_id)
    return _validate(
        result,
        operation_id,
        SystemCostIndicesResponse,
        {
            "metadata": _metadata(result, operation_id),
            "systems": success.data,
        },
    )


def region_market_orders(result: EsiResult) -> RegionMarketOrdersResponse:
    """Convert all market orders returned for one region."""
    operation_id = "GetMarketsRegionIdOrders"
    identity = request_identity(result, operation_id)
    success = _success(result, operation_id)
    return _validate(
        result,
        operation_id,
        RegionMarketOrdersResponse,
        {
            "metadata": _metadata(result, operation_id),
            "region_id": _required_id(result, identity.path_parameters, "region_id"),
            "orders": success.data,
        },
    )


def markets_prices(result: EsiResult) -> MarketPricesResponse:
    """Convert global market prices."""
    operation_id = "GetMarketsPrices"
    request_identity(result, operation_id)
    success = _success(result, operation_id)
    return _validate(
        result,
        operation_id,
        MarketPricesResponse,
        {
            "metadata": _metadata(result, operation_id),
            "prices": success.data,
        },
    )


def universe_names(result: EsiResult) -> UniverseNamesResponse:
    """Convert one universe-name request chunk."""
    operation_id = "PostUniverseNames"
    identity = request_identity(result, operation_id)
    success = _success(result, operation_id)
    return _validate(
        result,
        operation_id,
        UniverseNamesResponse,
        {
            "metadata": _metadata(result, operation_id),
            "requested_ids": _required_ids(result, identity),
            "names": success.data,
        },
    )


def corporation_industry_jobs(
    result: EsiResult,
) -> CorporationIndustryJobsResponse:
    """Convert corporation industry jobs."""
    operation_id = "GetCorporationsCorporationIdIndustryJobs"
    identity = request_identity(result, operation_id)
    success = _success(result, operation_id)
    return _validate(
        result,
        operation_id,
        CorporationIndustryJobsResponse,
        {
            "metadata": _metadata(result, operation_id),
            "corporation_id": _required_id(
                result, identity.path_parameters, "corporation_id"
            ),
            "jobs": success.data,
        },
    )


def corporation_blueprints(result: EsiResult) -> CorporationBlueprintsResponse:
    """Convert corporation blueprints."""
    operation_id = "GetCorporationsCorporationIdBlueprints"
    identity = request_identity(result, operation_id)
    success = _success(result, operation_id)
    return _validate(
        result,
        operation_id,
        CorporationBlueprintsResponse,
        {
            "metadata": _metadata(result, operation_id),
            "corporation_id": _required_id(
                result, identity.path_parameters, "corporation_id"
            ),
            "blueprints": success.data,
        },
    )


def universe_type_ids(result: EsiResult) -> UniverseTypeIdsResponse:
    """Convert the complete universe type-ID response."""
    operation_id = "GetUniverseTypes"
    request_identity(result, operation_id)
    success = _success(result, operation_id)
    return _validate(
        result,
        operation_id,
        UniverseTypeIdsResponse,
        {
            "metadata": _metadata(result, operation_id),
            "type_ids": success.data,
        },
    )


def market_types(result: EsiResult) -> RegionMarketTypeIdsResponse:
    """Convert type IDs available in a region's market."""
    operation_id = "GetMarketsRegionIdTypes"
    identity = request_identity(result, operation_id)
    success = _success(result, operation_id)
    return _validate(
        result,
        operation_id,
        RegionMarketTypeIdsResponse,
        {
            "metadata": _metadata(result, operation_id),
            "region_id": _required_id(result, identity.path_parameters, "region_id"),
            "type_ids": success.data,
        },
    )
