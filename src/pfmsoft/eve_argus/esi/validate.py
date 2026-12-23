"""Validation functions for ESI responses."""

from itertools import chain
from typing import Any

from pfmsoft.eve_link import EsiResult, EsiSuccess

from pfmsoft.eve_argus.esi import models

# from pfmsoft.eve_argus.models.esi import esi_response_models as ERM


def _success(response: EsiResult) -> EsiSuccess:
    """Return a successful execution result."""
    if not isinstance(response.result, EsiSuccess):
        raise ValueError("Expected a successful ESI execution result.")
    return response.result


def _parameter(response: EsiResult, group: str, name: str) -> Any:
    """Read a submitted parameter from the correlated request."""
    if response.request is None or not isinstance(response.request.get(group), dict):
        raise ValueError(f"ESI result is missing {group}.")
    return response.request[group][name]


def _expires_at_from_response(response: EsiResult) -> str | None:
    """Extracts the expires_at timestamp from an ESI response."""
    expires_at = _success(response).expires_at
    if expires_at:
        return expires_at.isoformat().replace("+00:00", "Z")
    return None


def _received_at_from_response(response: EsiResult) -> str:
    """Extracts the received_at timestamp from an ESI response."""
    received_at = _success(response).received_at
    if received_at is None:
        raise ValueError("ESI result is missing its received timestamp.")
    return received_at.isoformat().replace("+00:00", "Z")


def market_history(response: EsiResult) -> models.GetMarketsRegionIdHistory:
    """Validates market history response from ESI."""
    response_dict: dict[str, Any] = {
        "received_at": _received_at_from_response(response),
        "expires_at": _expires_at_from_response(response),
        "region_id": _parameter(response, "path_parameters", "region_id"),
        "type_id": _parameter(response, "query_parameters", "type_id"),
        "history": _success(response).data,
    }
    history = models.GetMarketsRegionIdHistory.model_validate(response_dict)
    return history


def system_cost_indices(response: EsiResult) -> models.GetIndustrySystems:
    """Validates system cost indices response."""
    response_dict: dict[str, Any] = {
        "received_at": _received_at_from_response(response),
        "expires_at": _expires_at_from_response(response),
        "industry_systems": _success(response).data,
    }
    return models.GetIndustrySystems.model_validate(response_dict)


def region_market_orders(
    response: EsiResult,
) -> models.GetMarketsRegionIdOrders:
    """Validates region market orders."""
    response_dict: dict[str, Any] = {
        "received_at": _received_at_from_response(response),
        "expires_at": _expires_at_from_response(response),
        "region_id": _parameter(response, "path_parameters", "region_id"),
        "orders": _success(response).data,
    }
    return models.GetMarketsRegionIdOrders.model_validate(response_dict)


def markets_prices(response: EsiResult) -> models.GetMarketsPrices:
    """Validates market prices."""
    response_dict: dict[str, Any] = {
        "received_at": _received_at_from_response(response),
        "expires_at": _expires_at_from_response(response),
        "markets_prices": _success(response).data,
    }
    return models.GetMarketsPrices.model_validate(response_dict)


def universe_names(responses: list[EsiResult]) -> models.PostUniverseNames:
    """Validates universe names."""
    combined_response_data = list(
        chain.from_iterable(_success(r).data for r in responses)
    )
    response_dict: dict[str, Any] = {
        "received_at": _received_at_from_response(responses[0]),
        "expires_at": _expires_at_from_response(responses[0]),
        "names": combined_response_data,
    }
    return models.PostUniverseNames.model_validate(response_dict)


def corporation_industry_jobs(
    response: EsiResult,
) -> models.GetCorporationsCorporationIdIndustryJobs:
    """Validates corporation industry jobs."""
    response_dict: dict[str, Any] = {
        "received_at": _received_at_from_response(response),
        "expires_at": _expires_at_from_response(response),
        "corporation_id": _parameter(response, "path_parameters", "corporation_id"),
        "industry_jobs": _success(response).data,
    }
    return models.GetCorporationsCorporationIdIndustryJobs.model_validate(response_dict)


def corporation_blueprints(
    response: EsiResult,
) -> models.GetCorporationsCorporationIdBlueprints:
    """Validates corporation blueprints."""
    response_dict: dict[str, Any] = {
        "received_at": _received_at_from_response(response),
        "expires_at": _expires_at_from_response(response),
        "corporation_id": _parameter(response, "path_parameters", "corporation_id"),
        "blueprints": _success(response).data,
    }
    return models.GetCorporationsCorporationIdBlueprints.model_validate(response_dict)


def universe_type_ids(
    response: EsiResult,
) -> models.GetUniverseTypes:
    """Validates universe type IDs."""
    response_dict: dict[str, Any] = {
        "received_at": _received_at_from_response(response),
        "expires_at": _expires_at_from_response(response),
        "type_ids": _success(response).data,
    }
    return models.GetUniverseTypes.model_validate(response_dict)


def market_types(response: EsiResult) -> models.GetMarketsRegionIdTypes:
    """Validates market types for a region."""
    response_dict: dict[str, Any] = {
        "received_at": _received_at_from_response(response),
        "expires_at": _expires_at_from_response(response),
        "region_id": _parameter(response, "path_parameters", "region_id"),
        "type_ids": _success(response).data,
    }
    return models.GetMarketsRegionIdTypes.model_validate(response_dict)
