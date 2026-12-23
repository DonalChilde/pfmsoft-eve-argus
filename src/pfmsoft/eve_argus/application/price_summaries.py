"""Collect regional and system price summaries from stored market orders."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from whenever import Instant

from pfmsoft.eve_argus.dynamic import read as dynamic_read
from pfmsoft.eve_argus.dynamic.models import MarketOrdersResponse
from pfmsoft.eve_argus.dynamic.order_summary import (
    FILTER_FACTOR_DEFAULT,
    calculate_dataset_summaries,
    validate_summary_options,
)
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    MapRegionsRecord,
    MapSolarSystemsRecord,
)
from pfmsoft.eve_argus.helpers.connection_helpers import db_connection_manager
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.reports.price_summaries import (
    PriceSummariesReport,
    collect_price_summaries,
)
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.snapshot import open_snapshot


class InvalidPriceRegionError(ValueError):
    """A requested region is invalid or absent from the static release."""


class InvalidPriceSystemError(ValueError):
    """A requested system is invalid or absent from the static release."""


@dataclass(slots=True, kw_only=True, frozen=True)
class PriceScope:
    """A region-wide or system-specific report scope."""

    region_id: int
    region_name: str
    system_id: int | None
    system_name: str | None

    @property
    def name(self) -> str:
        """Return the scope's region or system name."""
        return self.region_name if self.system_id is None else self.system_name or ""


@dataclass(slots=True, kw_only=True, frozen=True)
class PriceSummarySource:
    """A resolved scope and its latest stored regional order response."""

    scope: PriceScope
    response: MarketOrdersResponse


@dataclass(slots=True, kw_only=True, frozen=True)
class PriceSummariesPrepared:
    """Selected sources in region, system, then hub order, before loading books."""

    sources: tuple[PriceSummarySource, ...]


@dataclass(slots=True, kw_only=True, frozen=True)
class PriceSummaryStarted:
    """A scope is about to be calculated from its stored order snapshot."""

    source: PriceSummarySource


@dataclass(slots=True, kw_only=True, frozen=True)
class PriceSummaryFinished:
    """A scope's report has been collected."""

    report: PriceSummariesReport


type PriceSummaryEvent = (
    PriceSummariesPrepared | PriceSummaryStarted | PriceSummaryFinished
)


def _resolve_scopes(
    *,
    region_ids: Sequence[int],
    system_ids: Sequence[int],
    hubs: bool,
    regions: Mapping[int, MapRegionsRecord],
    systems: Mapping[int, MapSolarSystemsRecord],
) -> list[PriceScope]:
    scopes: list[PriceScope] = []
    seen: set[tuple[int, int | None]] = set()

    def add_region(selected_region_id: int) -> None:
        if selected_region_id <= 0 or selected_region_id not in regions:
            raise InvalidPriceRegionError(
                f"Unknown or invalid region ID {selected_region_id}."
            )
        key = (selected_region_id, None)
        if key not in seen:
            region = regions[selected_region_id]
            scopes.append(
                PriceScope(
                    region_id=selected_region_id,
                    region_name=region.name.en,
                    system_id=None,
                    system_name=None,
                )
            )
            seen.add(key)

    def add_system(selected_system_id: int) -> None:
        if selected_system_id <= 0 or selected_system_id not in systems:
            raise InvalidPriceSystemError(
                f"Unknown or invalid system ID {selected_system_id}."
            )
        system = systems[selected_system_id]
        region = regions.get(system.regionID)
        if region is None:
            raise ValueError(
                f"System {system.name.en} ({selected_system_id}) references missing "
                f"region {system.regionID} in static data."
            )
        key = (system.regionID, selected_system_id)
        if key not in seen:
            scopes.append(
                PriceScope(
                    region_id=system.regionID,
                    region_name=region.name.en,
                    system_id=selected_system_id,
                    system_name=system.name.en,
                )
            )
            seen.add(key)

    for selected_region_id in region_ids:
        add_region(selected_region_id)
    for selected_system_id in system_ids:
        add_system(selected_system_id)
    if hubs:
        for hub in MARKET_HUBS:
            system = systems.get(hub.system_id)
            if system is None:
                raise ValueError(
                    f"Configured hub system {hub.system_name} ({hub.system_id}) "
                    "is missing from static data."
                )
            if system.regionID != hub.region_id:
                raise ValueError(
                    f"Configured hub {hub.system_name} has inconsistent static "
                    "region data."
                )
            add_system(hub.system_id)
    return scopes


def collect_regional_price_summaries(
    settings: EveArgusSettings,
    *,
    region_ids: Sequence[int] = (),
    system_ids: Sequence[int] = (),
    hubs: bool = False,
    filter_factor: Decimal = FILTER_FACTOR_DEFAULT,
    generated_at: Instant | None = None,
    on_event: Callable[[PriceSummaryEvent], None] | None = None,
) -> tuple[PriceSummariesReport, ...]:
    """Collect selected prices without refreshing data or writing report files.

    Region, system, and hub scopes are deduplicated. Reports are grouped by
    the first appearance of each region; scopes within a region retain their
    selection order. Each region uses its latest stored orders and is read
    once. The caller may supply a timestamp for freshness checks.

    Opens and closes a read-only order connection and a static snapshot. The
    snapshot holds the dynamic database's static lifecycle write lock during
    collection and synchronous callbacks. A prepared event lists every source
    before order books or static type data are loaded. Callback errors propagate.

    Raises:
        InvalidPriceRegionError: If a requested region is invalid or unknown.
        InvalidPriceSystemError: If a requested system is invalid or unknown.
        ValueError: If options, source data, or static references are invalid,
            or a selected region has no stored orders.
    """
    if not region_ids and not system_ids and not hubs:
        raise ValueError("Select at least one region or system, or use hubs.")
    validate_summary_options(
        system_id=None, location_id=None, filter_factor=filter_factor
    )
    timestamp = generated_at if generated_at is not None else Instant.now()
    with (
        db_connection_manager(
            settings.argus_dynamic_database, read_only=True
        ) as dynamic,
        open_snapshot(settings) as static,
    ):
        regions = {
            record.regionID: record
            for _, record in static.records(
                "mapRegions", converter=converters.mapRegions
            )
        }
        systems = {
            record.solarSystemID: record
            for _, record in static.records(
                "mapSolarSystems", converter=converters.mapSolarSystems
            )
        }
        scopes = _resolve_scopes(
            region_ids=region_ids,
            system_ids=system_ids,
            hubs=hubs,
            regions=regions,
            systems=systems,
        )
        region_scope_ids = list(dict.fromkeys(scope.region_id for scope in scopes))
        responses_by_region = {
            region_id: dynamic_read.market_orders_responses(
                dynamic, region_id=region_id
            )
            for region_id in region_scope_ids
        }
        missing_region_ids = [
            region_id
            for region_id, responses in responses_by_region.items()
            if not responses
        ]
        if missing_region_ids:
            missing = ", ".join(
                f"{regions[region_id].name.en} ({region_id})"
                for region_id in missing_region_ids
            )
            fetch_hints = "; ".join(
                f"eve-argus fetch market-orders --region-id {region_id}"
                for region_id in missing_region_ids
            )
            raise ValueError(
                f"No stored regional market orders for: {missing}. "
                f"Fetch source orders with: {fetch_hints}"
            )
        sources = tuple(
            PriceSummarySource(
                scope=scope, response=responses_by_region[scope.region_id][0]
            )
            for scope in scopes
        )
        if on_event is not None:
            on_event(PriceSummariesPrepared(sources=sources))
        types = {
            record.typeID: record
            for _, record in static.records("types", converter=converters.types)
        }
        market_groups = static.market_groups()
        reports: list[PriceSummariesReport] = []
        for region_id in region_scope_ids:
            response = responses_by_region[region_id][0]
            orders = dynamic_read.market_orders(
                dynamic, response_metadata_id=response.response_metadata_id
            )
            for source in (
                item for item in sources if item.scope.region_id == region_id
            ):
                if on_event is not None:
                    on_event(PriceSummaryStarted(source=source))
                report = collect_price_summaries(
                    summaries=calculate_dataset_summaries(
                        orders,
                        system_id=source.scope.system_id,
                        filter_factor=filter_factor,
                    ),
                    response=response,
                    region_name=source.scope.region_name,
                    system_name=source.scope.system_name,
                    types=types,
                    market_groups=market_groups,
                    static_release_id=static.release_id,
                    generated_at=timestamp,
                    filter_factor=filter_factor,
                )
                reports.append(report)
                if on_event is not None:
                    on_event(PriceSummaryFinished(report=report))
        return tuple(reports)
