"""Tests for ESI source request builders."""

from collections.abc import Callable
from typing import cast

import msgspec
import pytest
from pfmsoft.eve_link import EsiRequest
from pfmsoft.eve_link.models import EsiAuthorization

from pfmsoft.eve_argus.esi_source import requests
from pfmsoft.eve_argus.esi_source.constants import ESI_COMPATIBILITY_DATE
from pfmsoft.eve_argus.models.types import Language


@pytest.mark.parametrize(
    ("builder", "kwargs", "operation_id"),
    [
        (
            requests.market_history,
            {"region_id": 10000002, "type_id": 34},
            "GetMarketsRegionIdHistory",
        ),
        (requests.system_cost_indices, {}, "GetIndustrySystems"),
        (
            requests.region_market_orders,
            {"region_id": 10000002},
            "GetMarketsRegionIdOrders",
        ),
        (requests.markets_prices, {}, "GetMarketsPrices"),
        (
            requests.corporation_industry_jobs,
            {
                "corporation_id": 1,
                "character_id": 2,
                "credential_name": "test",
            },
            "GetCorporationsCorporationIdIndustryJobs",
        ),
        (
            requests.corporation_blueprints,
            {
                "corporation_id": 1,
                "character_id": 2,
                "credential_name": "test",
            },
            "GetCorporationsCorporationIdBlueprints",
        ),
        (requests.universe_type_ids, {}, "GetUniverseTypes"),
        (
            requests.market_types,
            {"region_id": 10000002},
            "GetMarketsRegionIdTypes",
        ),
    ],
)
def test_request_builders_pin_schema_and_operation(
    builder: Callable[..., EsiRequest],
    kwargs: dict[str, object],
    operation_id: str,
) -> None:
    """Every public builder uses the one supported schema date."""
    request = builder(**kwargs)

    assert request.operation_id == operation_id
    assert request.compatibility_date == ESI_COMPATIBILITY_DATE


def test_market_history_request_builds_endpoint_parameters() -> None:
    """Build the expected market-history request and language header."""
    request = requests.market_history(
        region_id=10000002,
        type_id=34,
        language="de",
    )

    assert request.path_parameters == {"region_id": 10000002}
    assert request.query_parameters == {"type_id": 34}
    assert request.header_parameters == {"Accept-Language": "de"}


def test_region_orders_request_selects_all_orders() -> None:
    """Request both buy and sell orders for the region."""
    request = requests.region_market_orders(region_id=10000002)

    assert request.query_parameters == {"order_type": "all"}


def test_authenticated_requests_preserve_authorization_identity() -> None:
    """Use EveLink's credential selector without passing token material."""
    request = requests.corporation_blueprints(
        corporation_id=1,
        character_id=2,
        credential_name="primary",
    )

    assert request.authorization == EsiAuthorization(
        character_id=2,
        credential_name="primary",
    )


def test_language_is_validated_before_request_construction() -> None:
    """Reject an unsupported language locally."""
    with pytest.raises(ValueError, match="language"):
        requests.markets_prices(language=cast(Language, "invalid"))


@pytest.mark.parametrize(
    ("builder", "kwargs"),
    [
        (requests.market_history, {"region_id": 0, "type_id": 34}),
        (requests.market_history, {"region_id": 1, "type_id": -1}),
        (requests.region_market_orders, {"region_id": 0}),
        (requests.market_types, {"region_id": -1}),
        (
            requests.corporation_blueprints,
            {"corporation_id": 0, "character_id": 2, "credential_name": "test"},
        ),
    ],
)
def test_request_builders_reject_invalid_ids(
    builder: Callable[..., EsiRequest], kwargs: dict[str, object]
) -> None:
    """Reject invalid identifiers before EveLink receives a request."""
    with pytest.raises(ValueError, match="ID"):
        builder(**kwargs)


def test_authenticated_request_rejects_empty_credential_name() -> None:
    """Reject an empty credential selector."""
    with pytest.raises(ValueError, match="credential"):
        requests.corporation_industry_jobs(
            corporation_id=1,
            character_id=2,
            credential_name=" ",
        )


def test_requests_without_language_omit_language_header() -> None:
    """Leave the optional language header unset when not requested."""
    request = requests.markets_prices()

    assert isinstance(request.header_parameters, msgspec.UnsetType)
