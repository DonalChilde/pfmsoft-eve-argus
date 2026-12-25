"""Collect PI operations data from stored orders, history, and static data."""

from contextlib import ExitStack

from whenever import Instant

from pfmsoft.eve_argus.application.history_summary import read_history_summary_inputs
from pfmsoft.eve_argus.dynamic import read as dynamic_read
from pfmsoft.eve_argus.dynamic.models import BuySellOrders, MarketOrdersDataset
from pfmsoft.eve_argus.dynamic.order_summary import calculate_dataset_summaries
from pfmsoft.eve_argus.helpers.connection_helpers import db_connection_manager
from pfmsoft.eve_argus.pi.catalog import load_catalog
from pfmsoft.eve_argus.reports.history_summary import (
    HistorySummaryInput,
    collect_history_summary_report,
)
from pfmsoft.eve_argus.reports.pi_market_inputs import resolve_jita_hub
from pfmsoft.eve_argus.reports.pi_operations import PiOperationsReport
from pfmsoft.eve_argus.reports.price_summaries import collect_price_summaries
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import open_static_snapshot


def collect_planetary_operations(
    settings: EveArgusSettings,
    *,
    generated_at: Instant | None = None,
    argus_static: bool = False,
) -> PiOperationsReport:
    """Collect a release-pinned PI report without refreshing or writing data.

    Opens and closes its own read-only order/history connections and static
    snapshot. The legacy snapshot holds the dynamic database's static lifecycle
    write lock during collection. The opt-in Argus snapshot does not take that
    lock or fall back to Eve-SD. Missing history produces empty history rows;
    missing regional orders are an error. The optional timestamp controls report
    generation and freshness checks.

    Raises:
        ValueError: If stored orders are missing or static/report data is invalid.
    """
    hub = resolve_jita_hub()
    catalog = load_catalog()
    timestamp = generated_at if generated_at is not None else Instant.now()
    fetch_orders = f"Fetch source orders with 'eve-argus fetch market-orders --region-id {hub.region_id}'."
    if not settings.argus_dynamic_database.exists():
        raise ValueError(f"No stored market orders database. {fetch_orders}")
    with ExitStack() as stack:
        dynamic = stack.enter_context(
            db_connection_manager(settings.argus_dynamic_database, read_only=True)
        )
        responses = dynamic_read.market_orders_responses(
            dynamic, region_id=hub.region_id
        )
        if not responses:
            raise ValueError(
                f"No stored {hub.region_name} market orders. {fetch_orders}"
            )
        response = responses[0]
        books: dict[int, BuySellOrders] = {}
        for type_id in catalog:
            rows = dynamic_read.market_orders_filtered(
                dynamic, response.response_metadata_id, type_id=type_id
            )
            books[type_id] = BuySellOrders(
                buy_orders=tuple(row for row in rows if row.is_buy_order),
                sell_orders=tuple(row for row in rows if not row.is_buy_order),
            )
        orders = MarketOrdersDataset(
            response_metadata_id=response.response_metadata_id,
            received_at=response.received_at,
            expires_at=response.expires_at,
            argus_expires_at=response.argus_expires_at,
            region_id=response.region_id,
            records=books,
        )
        if argus_static:
            argus = stack.enter_context(open_static_snapshot(settings))
            types = argus.types()
            group_ids = {
                record.market_group_id
                for record in types.values()
                if record.market_group_id is not None
            }
            groups = argus.market_group_paths(group_ids=group_ids) if group_ids else {}
            release_id = argus.release_id
        else:
            from pfmsoft.eve_argus.application._legacy_types import legacy_type
            from pfmsoft.eve_argus.eve_sde_msgspec import converters
            from pfmsoft.eve_argus.static.snapshot import open_snapshot

            legacy = stack.enter_context(open_snapshot(settings))
            types = {
                record.typeID: legacy_type(record)
                for _, record in legacy.records("types", converter=converters.types)
            }
            groups = legacy.market_group_paths()
            release_id = legacy.release_id
        jita, forge = (
            collect_price_summaries(
                summaries=calculate_dataset_summaries(orders, system_id=system_id),
                response=response,
                region_name=hub.region_name,
                system_name=system_name,
                types=types,
                market_groups=groups,
                static_release_id=release_id,
                generated_at=timestamp,
            )
            for system_id, system_name in (
                (hub.system_id, hub.system_name),
                (None, None),
            )
        )
        history_path = settings.market_history_database
        if history_path.exists():
            history = stack.enter_context(
                db_connection_manager(history_path, read_only=True)
            )
            history_inputs = read_history_summary_inputs(
                connection=history,
                region_id=hub.region_id,
                type_ids=tuple(catalog),
                period_days=10,
                start_date=None,
            )
        else:
            history_inputs = tuple(
                HistorySummaryInput(
                    type_id=type_id, dates=(), records=(), latest_record=None
                )
                for type_id in catalog
            )
        return PiOperationsReport(
            materials=tuple(catalog.values()),
            jita=jita,
            forge=forge,
            history=collect_history_summary_report(
                region_id=hub.region_id,
                region_name=hub.region_name,
                period_days=10,
                start_date=None,
                summaries=history_inputs,
                types=types,
                market_groups=groups,
                static_release_id=release_id,
                generated_at=timestamp,
            ),
        )
