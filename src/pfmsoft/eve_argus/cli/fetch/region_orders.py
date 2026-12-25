"""Fetch market orders for explicit regions and configured hub regions."""

import asyncio
import logging
import sqlite3
from pathlib import Path
from typing import Annotated

import typer
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console

from pfmsoft.eve_argus.application.market_orders import (
    MarketOrdersResult,
    MarketOrdersStarted,
)
from pfmsoft.eve_argus.application.market_orders import (
    fetch_market_orders as fetch_market_orders_operation,
)
from pfmsoft.eve_argus.cli.fetch._helpers import report_update_result
from pfmsoft.eve_argus.cli.fetch._selection_file import (
    load_selection_file,
    validate_region_ids,
)
from pfmsoft.eve_argus.cli.helpers import (
    LegacyStaticOption,
    get_eve_argus_settings_from_context,
    validate_static_source_options,
)
from pfmsoft.eve_argus.eve_argus import EveArgusResources
from pfmsoft.eve_argus.fetch_esi.update import UpdateStatus
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import open_static_snapshot

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)


@app.command(name="market-orders")
def fetch_market_orders(
    ctx: typer.Context,
    region_id: Annotated[
        list[int] | None,
        typer.Option(
            "--region-id",
            help="Region ID; repeat in processing order.",
        ),
    ] = None,
    from_file: Annotated[
        Path | None,
        typer.Option(
            "--from",
            help="JSON file with a 'region_ids' list; fetched after --region-id.",
            dir_okay=False,
        ),
    ] = None,
    hubs: Annotated[
        bool, typer.Option("--hubs", help="Append all defined market hub regions.")
    ] = False,
    argus_static: Annotated[
        bool,
        typer.Option(
            "--argus-static",
            help="Validate file regions against the active Argus generation.",
        ),
    ] = False,
    legacy_static: LegacyStaticOption = False,
    quiet: Annotated[
        bool,
        typer.Option(
            "--quiet",
            help="Suppress progress messages, but not errors.",
            show_default=True,
        ),
    ] = False,
) -> None:
    """Store regional orders without precomputing price summaries.

    Explicit regions are processed first, then regions from the --from file,
    then hub regions. File regions must exist in the static database. Duplicate
    regions are fetched only once. A failed update stops further processing.
    """
    validate_static_source_options(
        argus_static=argus_static, legacy_static=legacy_static
    )
    region_ids = list(region_id or ())
    file_region_ids: tuple[int, ...] = ()
    if from_file is not None:
        try:
            file_region_ids = load_selection_file(
                from_file, require_type_ids=False
            ).region_ids
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="--from") from error
        region_ids.extend(file_region_ids)
    if hubs:
        region_ids.extend(hub.region_id for hub in MARKET_HUBS)
    if not region_ids:
        raise typer.BadParameter(
            "Provide at least one --region-id, use --from, or use --hubs."
        )
    settings = get_eve_argus_settings_from_context(ctx)
    if file_region_ids:
        try:
            if argus_static:
                with open_static_snapshot(settings) as snapshot:
                    regions = set(snapshot.regions())
            else:
                from pfmsoft.eve_argus.eve_sde_msgspec import converters
                from pfmsoft.eve_argus.static.snapshot import open_snapshot

                with open_snapshot(settings) as snapshot:
                    regions = {
                        region.regionID
                        for _, region in snapshot.records(
                            "mapRegions", converter=converters.mapRegions
                        )
                    }
        except (
            OSError,
            sqlite3.Error,
            SdeError,
            ValueError,
            LookupError,
            RuntimeError,
        ) as error:
            logger.error("Market-order region selection failed: %s", error)
            Console(stderr=True).print(f"Error: {error}", markup=False)
            raise typer.Exit(code=1) from error
        try:
            validate_region_ids(file_region_ids, known_region_ids=regions)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="--from") from error
    messenger = Console(stderr=True, quiet=quiet)
    errors = Console(stderr=True)
    asyncio.run(
        _fetch_region_orders(
            settings=settings,
            region_ids=list(dict.fromkeys(region_ids)),
            messenger=messenger,
            errors=errors,
        )
    )


async def _fetch_region_orders(
    *,
    settings: EveArgusSettings,
    region_ids: list[int],
    messenger: Console,
    errors: Console,
) -> None:
    """Fetch selected regions with shared resources and report update results."""

    def report_progress(event: MarketOrdersStarted | MarketOrdersResult) -> None:
        if isinstance(event, MarketOrdersStarted):
            messenger.print(f"Checking market data for region {event.region_id}...")
            return
        result = event.update
        response = (
            result.previous_state
            if result.status is UpdateStatus.SKIPPED
            else result.new_state
        )
        report_update_result(
            result,
            messenger=(
                errors
                if result.status is UpdateStatus.FAILED or response is None
                else messenger
            ),
            dataset_name=f"market orders for region {event.region_id}",
        )
        if event.order_count is not None:
            messenger.print(f"\tStored orders: {event.order_count:,}")

    async with EveArgusResources(settings) as resources:
        await fetch_market_orders_operation(
            resources,
            region_ids=region_ids,
            compatibility_date=settings.compatibility_date,
            language=settings.language,
            on_event=report_progress,
        )
