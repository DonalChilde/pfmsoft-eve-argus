"""Tests for ESI response conversion."""

from datetime import date, datetime

import pytest
from pfmsoft.eve_link import EsiError, EsiFailure, EsiRequest, EsiResult

from pfmsoft.eve_argus.esi_source import requests, responses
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
    SystemCostIndicesResponse,
    UniverseTypeIdsResponse,
)
from tests.pfmsoft.eve_argus.esi_source.conftest import (
    request_record,
    successful_result,
)


@pytest.mark.parametrize(
    ("builder_name", "kwargs", "converter_name", "data", "model_type"),
    [
        (
            "market_history",
            {"region_id": 10000002, "type_id": 34},
            "market_history",
            [
                {
                    "date": "2026-11-19",
                    "average": 1.0,
                    "highest": 2.0,
                    "lowest": 0.5,
                    "order_count": 3,
                    "volume": 4,
                }
            ],
            MarketHistoryResponse,
        ),
        (
            "system_cost_indices",
            {},
            "system_cost_indices",
            [
                {
                    "solar_system_id": 30000142,
                    "cost_indices": [{"activity": "manufacturing", "cost_index": 0.1}],
                }
            ],
            SystemCostIndicesResponse,
        ),
        (
            "region_market_orders",
            {"region_id": 10000002},
            "region_market_orders",
            [
                {
                    "order_id": 1,
                    "type_id": 34,
                    "location_id": 60003760,
                    "system_id": 30000142,
                    "volume_total": 10,
                    "volume_remain": 5,
                    "min_volume": 1,
                    "price": 1.5,
                    "is_buy_order": False,
                    "duration": 90,
                    "issued": "2026-11-19T12:00:00Z",
                    "range": "station",
                }
            ],
            RegionMarketOrdersResponse,
        ),
        (
            "markets_prices",
            {},
            "markets_prices",
            [{"type_id": 34, "average_price": 1.0, "adjusted_price": 2.0}],
            MarketPricesResponse,
        ),
        (
            "corporation_industry_jobs",
            {"corporation_id": 1, "character_id": 2, "credential_name": "test"},
            "corporation_industry_jobs",
            [
                {
                    "job_id": 3,
                    "installer_id": 2,
                    "facility_id": 4,
                    "location_id": 5,
                    "activity_id": 1,
                    "blueprint_id": 6,
                    "blueprint_type_id": 7,
                    "blueprint_location_id": 8,
                    "output_location_id": 9,
                    "runs": 1,
                    "status": "active",
                    "duration": 60,
                    "start_date": "2026-11-19T12:00:00Z",
                    "end_date": "2026-11-19T13:00:00Z",
                }
            ],
            CorporationIndustryJobsResponse,
        ),
        (
            "corporation_blueprints",
            {"corporation_id": 1, "character_id": 2, "credential_name": "test"},
            "corporation_blueprints",
            [
                {
                    "item_id": 3,
                    "type_id": 4,
                    "location_id": 5,
                    "location_flag": "Hangar",
                    "quantity": -1,
                    "time_efficiency": 10,
                    "material_efficiency": 20,
                    "runs": -1,
                }
            ],
            CorporationBlueprintsResponse,
        ),
        (
            "universe_type_ids",
            {},
            "universe_type_ids",
            [34, 35],
            UniverseTypeIdsResponse,
        ),
        (
            "market_types",
            {"region_id": 10000002},
            "market_types",
            [34, 35],
            RegionMarketTypeIdsResponse,
        ),
    ],
)
def test_successful_responses_convert_to_typed_models(
    fixed_received_at: datetime,
    builder_name: str,
    kwargs: dict[str, object],
    converter_name: str,
    data: object,
    model_type: type[object],
) -> None:
    """Convert every supported response shape with source metadata."""
    request: EsiRequest = getattr(requests, builder_name)(**kwargs)
    result = successful_result(request, data, received_at=fixed_received_at)

    converted = getattr(responses, converter_name)(result)

    assert isinstance(converted, model_type)
    assert converted.metadata.received_at == "2026-11-19T12:00:00Z"
    assert converted.metadata.expires_at == "2026-11-19T13:00:00Z"


def test_response_models_validate_dates_and_enum_values() -> None:
    """Use typed date, activity, and location-flag fields."""
    history = responses.market_history(
        successful_result(
            requests.market_history(region_id=1, type_id=2),
            [
                {
                    "date": "2026-11-19",
                    "average": 1.0,
                    "highest": 2.0,
                    "lowest": 0.5,
                    "order_count": 3,
                    "volume": 4,
                }
            ],
        )
    )
    blueprints = responses.corporation_blueprints(
        successful_result(
            requests.corporation_blueprints(
                corporation_id=1,
                character_id=2,
                credential_name="test",
            ),
            [
                {
                    "item_id": 3,
                    "type_id": 4,
                    "location_id": 5,
                    "location_flag": "Hangar",
                    "quantity": -1,
                    "time_efficiency": 10,
                    "material_efficiency": 20,
                    "runs": -1,
                }
            ],
        )
    )

    assert history.history[0].date == date(2026, 11, 19)
    assert blueprints.blueprints[0].location_flag.value == "Hangar"


def test_failed_esi_result_raises_typed_request_error() -> None:
    """Do not convert a failed ESI result as successful data."""
    request = requests.market_history(region_id=1, type_id=2)
    result = EsiResult(
        input_index=0,
        request=request_record(request),
        result=EsiFailure(error=EsiError(code="http_error", message="unavailable")),
    )

    with pytest.raises(EsiRequestError) as exc_info:
        responses.market_history(result)

    assert exc_info.value.result is result


def test_missing_correlation_is_a_typed_response_error() -> None:
    """Preserve a raw result while reporting absent request identity."""
    result = successful_result(
        requests.market_history(region_id=1, type_id=2),
        [],
    )
    result.request = None

    with pytest.raises(EsiCorrelationError) as exc_info:
        responses.market_history(result)

    assert exc_info.value.result is result


def test_response_conversion_rejects_another_compatibility_date() -> None:
    """Do not validate a response against a schema date the package does not support."""
    result = successful_result(
        requests.market_history(region_id=1, type_id=2),
        [],
    )
    assert result.request is not None
    result.request["compatibility_date"] = "latest"

    with pytest.raises(EsiCorrelationError, match="compatibility date"):
        responses.market_history(result)


def test_missing_received_timestamp_is_a_typed_validation_error() -> None:
    """Reject a successful response that lacks required source metadata."""
    result = successful_result(
        requests.market_history(region_id=1, type_id=2),
        [],
        received_at=None,
    )

    with pytest.raises(EsiResponseValidationError, match="received"):
        responses.market_history(result)


def test_response_conversion_error_contains_endpoint_context() -> None:
    """Wrap invalid payload data with an endpoint-aware error."""
    result = successful_result(
        requests.market_history(region_id=1, type_id=2),
        [{"date": "not-a-date"}],
    )

    with pytest.raises(EsiResponseValidationError, match="GetMarketsRegionIdHistory"):
        responses.market_history(result)
