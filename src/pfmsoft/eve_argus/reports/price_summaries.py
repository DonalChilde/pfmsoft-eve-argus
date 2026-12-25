"""Collect region- or system-scoped prices from stored market-order snapshots."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Literal

from whenever import Instant

from pfmsoft.eve_argus.dynamic.models import (
    MarketOrdersResponse,
    OrderSummaryDataset,
    OrderSummaryRecord,
    ResponseMetadata,
)
from pfmsoft.eve_argus.dynamic.order_summary import (
    FILTER_FACTOR_DEFAULT,
    validate_summary_options,
)
from pfmsoft.eve_argus.eve_sde_msgspec.models import TypesRecord
from pfmsoft.eve_argus.static import MarketGroupPath, TypeRecord
from pfmsoft.eve_argus.static.derived_market_groups import (
    DerivedMarketGroup,
    resolve_market_path,
)


@dataclass(slots=True, kw_only=True, frozen=True)
class PriceSummaryMetrics:
    """Calculated depth, valid-order totals/average, and excluded-outlier counts."""

    five_price: Decimal
    five_orders: int
    five_items: int
    lowest: Decimal
    highest: Decimal
    average: Decimal
    total_items: int
    total_orders: int
    filtered_items: int
    filtered_orders: int


@dataclass(slots=True, kw_only=True, frozen=True)
class PriceSummaryRow:
    """One type's prices, retaining nullable buy and sell sides independently."""

    type_id: int
    type_name: str
    market_group_id: int | None
    market_group_name: str | None
    market_path_ids: tuple[int, ...] | None
    market_path_names: tuple[str, ...] | None
    buy_summary: PriceSummaryMetrics | None
    sell_summary: PriceSummaryMetrics | None


@dataclass(slots=True, kw_only=True, frozen=True)
class PriceSummariesReport(ResponseMetadata):
    """A price report tied to one source region snapshot."""

    schema_version: Literal[3]
    scope: Literal["region", "system"]
    region_id: int
    region_name: str
    system_id: int | None
    system_name: str | None
    filter_factor: Decimal
    generated_at: str
    static_release_id: str
    is_stale: bool | None
    records: tuple[PriceSummaryRow, ...]


def _collect_metrics(
    *,
    summary: OrderSummaryRecord | None,
    type_id: int,
    region_id: int,
    system_id: int | None,
    is_buy: bool,
) -> PriceSummaryMetrics | None:
    """Validate side identity and copy exact calculated metrics."""
    if summary is None:
        return None
    if (
        summary.type_id != type_id
        or summary.region_id != region_id
        or summary.system_id != system_id
        or summary.location_id is not None
        or summary.is_buy_summary != is_buy
    ):
        raise ValueError(f"Invalid summary identity, scope or side for type {type_id}.")
    return PriceSummaryMetrics(
        five_price=summary.five_price,
        five_orders=summary.five_orders,
        five_items=summary.five_items,
        lowest=summary.lowest,
        highest=summary.highest,
        average=summary.average,
        total_items=summary.total_items,
        total_orders=summary.total_orders,
        filtered_items=summary.filtered_items,
        filtered_orders=summary.filtered_orders,
    )


def collect_price_summaries(
    *,
    summaries: OrderSummaryDataset,
    response: MarketOrdersResponse,
    region_name: str,
    system_name: str | None,
    types: Mapping[int, TypesRecord | TypeRecord],
    market_groups: Mapping[int, DerivedMarketGroup | MarketGroupPath],
    static_release_id: str,
    generated_at: Instant,
    filter_factor: Decimal = FILTER_FACTOR_DEFAULT,
) -> PriceSummariesReport:
    """Validate and enrich a calculated dataset for its declared scope.

    Types without either buy or sell summaries are omitted. Argus expiry takes
    precedence over source expiry when determining freshness.
    Market groups may be native static paths or legacy derived groups.

    Raises:
        ValueError: If scope, provenance, summary identity, or static references
            disagree.
    """
    validate_summary_options(
        system_id=summaries.system_id,
        location_id=None,
        filter_factor=filter_factor,
    )
    if summaries.location_id is not None:
        raise ValueError("Price summaries do not support station-scoped datasets.")
    if (summaries.system_id is None) != (system_name is None):
        raise ValueError("System ID and system name must either both be set or unset.")
    for key, value in asdict(response).items():
        if getattr(summaries, key) != value:
            raise ValueError(f"Summary response and dataset disagree on {key}.")
    Instant.parse_iso(summaries.received_at)
    for expiry in (summaries.expires_at, summaries.argus_expires_at):
        if expiry is not None:
            Instant.parse_iso(expiry)

    rows: list[PriceSummaryRow] = []
    for type_id, sides in sorted(summaries.records.items()):
        if sides.buy_summary is None and sides.sell_summary is None:
            continue
        group_id, group_name, path_ids, path_names = resolve_market_path(
            type_id=type_id, types=types, market_groups=market_groups
        )
        type_record = types[type_id]
        rows.append(
            PriceSummaryRow(
                type_id=type_id,
                type_name=(
                    type_record.name
                    if isinstance(type_record, TypeRecord)
                    else type_record.name.en
                ),
                market_group_id=group_id,
                market_group_name=group_name,
                market_path_ids=path_ids,
                market_path_names=path_names,
                buy_summary=_collect_metrics(
                    summary=sides.buy_summary,
                    type_id=type_id,
                    region_id=summaries.region_id,
                    system_id=summaries.system_id,
                    is_buy=True,
                ),
                sell_summary=_collect_metrics(
                    summary=sides.sell_summary,
                    type_id=type_id,
                    region_id=summaries.region_id,
                    system_id=summaries.system_id,
                    is_buy=False,
                ),
            )
        )

    expiry = summaries.argus_expires_at or summaries.expires_at
    return PriceSummariesReport(
        schema_version=3,
        scope="region" if summaries.system_id is None else "system",
        region_id=summaries.region_id,
        region_name=region_name,
        system_id=summaries.system_id,
        system_name=system_name,
        filter_factor=filter_factor,
        response_metadata_id=summaries.response_metadata_id,
        received_at=summaries.received_at,
        expires_at=summaries.expires_at,
        argus_expires_at=summaries.argus_expires_at,
        generated_at=generated_at.format_iso(),
        static_release_id=static_release_id,
        is_stale=Instant.parse_iso(expiry) <= generated_at
        if expiry is not None
        else None,
        records=tuple(rows),
    )
