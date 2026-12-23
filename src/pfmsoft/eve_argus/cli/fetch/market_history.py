"""Fetch market history with shared selection and regional execution."""

import asyncio
import logging
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)

from pfmsoft.eve_argus.application.market_history import (
    MarketHistoryEvent,
    MarketHistoryPairCompleted,
)
from pfmsoft.eve_argus.application.market_history import (
    fetch_market_history as fetch_market_history_operation,
)
from pfmsoft.eve_argus.cli.fetch._helpers import (
    report_market_history_failure,
    report_update_result,
)
from pfmsoft.eve_argus.cli.fetch._market_history_selection import (
    active_type_ids,
    select_market_type_ids,
)
from pfmsoft.eve_argus.cli.fetch._selection_file import (
    load_selection_file,
    validate_market_type_ids,
)
from pfmsoft.eve_argus.cli.helpers import get_eve_argus_settings_from_context
from pfmsoft.eve_argus.eve_argus import EveArgusResources
from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    MapRegionsRecord,
    TypeMaterialsRecord,
    TypesRecord,
)
from pfmsoft.eve_argus.fetch_esi import market_history_bulk as bulk
from pfmsoft.eve_argus.fetch_esi.update import UpdateStatus
from pfmsoft.eve_argus.helpers.market_groups import filter_type_ids_by_market_path
from pfmsoft.eve_argus.helpers.type_materials import types_in_type_materials
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.helpers import types_in_blueprint
from pfmsoft.eve_argus.static.snapshot import open_snapshot

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)


class ProgressStyle(StrEnum):
    """Available terminal reporting styles."""

    AUTO = "auto"
    LIVE = "live"
    PLAIN = "plain"


class SelectionMode(StrEnum):
    """Mutually exclusive sources of candidate types."""

    EXPLICIT = "explicit"
    FILE = "file"
    ACTIVE = "active"
    MARKET = "market"
    INDUSTRY = "industry"
    SCRAPMETAL = "scrapmetal"


@dataclass(slots=True, kw_only=True, frozen=True)
class HistoryFetchOptions:
    """Validated command options shared by each regional run."""

    region_ids: list[int]
    type_ids: set[int]
    selection: SelectionMode
    include: set[int]
    exclude: set[int]
    worker_count: int
    failure_limit: int
    progress: ProgressStyle
    quiet: bool
    stale_after_days: int = 6

    @property
    def single_pair(self) -> bool:
        """Whether explicit selection requests exactly one region/type pair."""
        return (
            self.selection is SelectionMode.EXPLICIT
            and len(self.region_ids) == 1
            and len(self.type_ids) == 1
        )


@dataclass(slots=True, kw_only=True, frozen=True)
class StaticSelection:
    """Release-pinned static inputs copied before any network requests."""

    regions: dict[int, MapRegionsRecord]
    types: dict[int, TypesRecord]
    selected_ids: set[int]
    excluded_ids: set[int]
    unpublished_ids: set[int]
    market_ids: set[int]
    industry_ids: set[int]


@app.command(name="market-history")
def fetch_market_history(
    ctx: typer.Context,
    region_id: Annotated[
        list[int] | None,
        typer.Option("--region-id", help="Region ID; repeat in processing order."),
    ] = None,
    type_id: Annotated[
        list[int] | None,
        typer.Option("--type-id", help="Explicit item type ID; repeat to combine."),
    ] = None,
    from_file: Annotated[
        Path | None,
        typer.Option(
            "--from",
            help=(
                "JSON file with 'region_ids' and 'type_ids' lists; regions follow "
                "--region-id, types are the selection."
            ),
            dir_okay=False,
        ),
    ] = None,
    hubs: Annotated[
        bool, typer.Option("--hubs", help="Append all defined market hub regions.")
    ] = False,
    active: Annotated[
        bool,
        typer.Option("--active", help="Discover published market-listed active types."),
    ] = False,
    market_types: Annotated[
        bool,
        typer.Option("--market-types", help="Select published market-listed types."),
    ] = False,
    industry_types: Annotated[
        bool,
        typer.Option(
            "--industry-types",
            help="Select published market-listed blueprint, material, and product types.",
        ),
    ] = False,
    scrapmetal: Annotated[
        bool,
        typer.Option(
            "--scrapmetal",
            help="Select published market-listed type-material parents and components.",
        ),
    ] = False,
    include: Annotated[
        list[int] | None,
        typer.Option(
            "--include", help="Include a market-group subtree; repeat to combine."
        ),
    ] = None,
    exclude: Annotated[
        list[int] | None,
        typer.Option(
            "--exclude", help="Exclude a market-group subtree; exclusions win."
        ),
    ] = None,
    worker_count: Annotated[
        int | None,
        typer.Option(
            "--workers",
            min=1,
            help=f"Concurrent update workers (default: MARKET_HISTORY_WORKER_COUNT = {bulk.MARKET_HISTORY_WORKER_COUNT}).",
            show_default=False,
        ),
    ] = None,
    failure_limit: Annotated[
        int | None,
        typer.Option(
            "--failure-limit",
            min=1,
            help=f"Failed updates before aborting a region (default: MARKET_HISTORY_FAILURE_LIMIT = {bulk.MARKET_HISTORY_FAILURE_LIMIT}).",
            show_default=False,
        ),
    ] = None,
    progress: Annotated[
        ProgressStyle,
        typer.Option(
            "--progress", help="Auto uses live progress on interactive terminals."
        ),
    ] = ProgressStyle.AUTO,
    stale_after_days: Annotated[
        int,
        typer.Option(
            "--stale-after-days",
            "-s",
            min=0,
            help=(
                "Only update responses received more than N days ago; "
                "missing responses are fetched. Expiry checks still apply. "
                "0 disables this filter."
            ),
        ),
    ] = 6,
    quiet: Annotated[
        bool,
        typer.Option("--quiet", help="Suppress progress messages, but not errors."),
    ] = False,
) -> None:
    """Fetch history using exactly one type-selection mode, region by region.

    Includes/excludes apply to active, market, industry, and scrapmetal selections,
    not explicit or --from type IDs. Regions are processed as --region-id, then
    --from, then hubs. --from types must be published and market-listed. Each
    region has an independent failure budget. --stale-after-days adds a received-age
    gate after selection without overriding existing expiration checks.
    """
    region_ids = list(region_id or ())
    file_type_ids: tuple[int, ...] = ()
    if from_file is not None:
        try:
            selection_file = load_selection_file(from_file, require_type_ids=True)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="--from") from error
        region_ids.extend(selection_file.region_ids)
        file_type_ids = selection_file.type_ids or ()
    if hubs:
        region_ids.extend(hub.region_id for hub in MARKET_HUBS)
    if not region_ids:
        raise typer.BadParameter(
            "Provide at least one --region-id, use --from, or use --hubs."
        )
    selections = [
        mode
        for mode, enabled in (
            (SelectionMode.EXPLICIT, bool(type_id)),
            (SelectionMode.FILE, from_file is not None),
            (SelectionMode.ACTIVE, active),
            (SelectionMode.MARKET, market_types),
            (SelectionMode.INDUSTRY, industry_types),
            (SelectionMode.SCRAPMETAL, scrapmetal),
        )
        if enabled
    ]
    if len(selections) != 1:
        raise typer.BadParameter(
            "Choose exactly one of --type-id, --from, --active, --market-types, "
            "--industry-types, or --scrapmetal."
        )
    selection = selections[0]
    if selection in (SelectionMode.EXPLICIT, SelectionMode.FILE) and (
        include or exclude
    ):
        raise typer.BadParameter(
            "--include and --exclude cannot be used with --type-id or --from."
        )
    options = HistoryFetchOptions(
        region_ids=list(dict.fromkeys(region_ids)),
        type_ids=set(type_id or file_type_ids),
        selection=selection,
        include=set(include or ()),
        exclude=set(exclude or ()),
        worker_count=(
            bulk.MARKET_HISTORY_WORKER_COUNT if worker_count is None else worker_count
        ),
        failure_limit=(
            bulk.MARKET_HISTORY_FAILURE_LIMIT
            if failure_limit is None
            else failure_limit
        ),
        progress=progress,
        quiet=quiet,
        stale_after_days=stale_after_days,
    )
    settings = get_eve_argus_settings_from_context(ctx)
    try:
        asyncio.run(_fetch_market_history(settings=settings, options=options))
    except (OSError, sqlite3.Error, SdeError, ValueError) as error:
        logger.error("Market-history fetch failed: %s", error)
        Console(stderr=True).print(f"Error: {error}", markup=False)
        raise typer.Exit(code=1) from error


def _load_static_selection(
    *, settings: EveArgusSettings, options: HistoryFetchOptions
) -> StaticSelection:
    """Load and validate all static inputs under one short-lived release lock."""
    with open_snapshot(settings) as snapshot:
        regions: dict[int, MapRegionsRecord] = {}
        for key, record in snapshot.records(
            "mapRegions", converter=converters.mapRegions
        ):
            if key != record.regionID:
                raise ValueError(f"Static region key {key!r} disagrees with record ID.")
            regions[record.regionID] = record
        unknown_regions = set(options.region_ids) - regions.keys()
        if unknown_regions and not options.single_pair:
            raise typer.BadParameter(f"Unknown region IDs: {sorted(unknown_regions)}")
        types: dict[int, TypesRecord] = {}
        for key, record in snapshot.records("types", converter=converters.types):
            if key != record.typeID:
                raise ValueError(f"Static type key {key!r} disagrees with record ID.")
            types[record.typeID] = record
        if options.selection is SelectionMode.FILE:
            try:
                validate_market_type_ids(options.type_ids, types=types)
            except ValueError as error:
                raise typer.BadParameter(str(error), param_hint="--from") from error
        selected_ids = options.type_ids
        excluded_ids: set[int] = set()
        if (
            options.selection in (SelectionMode.MARKET, SelectionMode.SCRAPMETAL)
            or options.include
            or options.exclude
        ):
            groups = snapshot.market_groups()
            try:
                selected_ids = select_market_type_ids(
                    market_groups=groups,
                    types=types,
                    include=options.include,
                    exclude=options.exclude,
                )
            except ValueError as error:
                raise typer.BadParameter(str(error)) from error
            if options.exclude:
                excluded_ids = filter_type_ids_by_market_path(
                    groups, include=options.exclude
                )
        unpublished_ids = {
            type_id for type_id, record in types.items() if record.published is not True
        }
        market_ids = {
            type_id
            for type_id, record in types.items()
            if isinstance(record.marketGroupID, int)
        }
        industry_ids: set[int] = set()
        if options.selection is SelectionMode.INDUSTRY:
            blueprints = snapshot.records("blueprints", converter=converters.blueprints)
            if not blueprints:
                raise typer.BadParameter("Static blueprints dataset must be populated.")
            for key, blueprint in blueprints:
                if key != blueprint.blueprintTypeID:
                    raise ValueError(
                        f"Static blueprint key {key!r} disagrees with record ID."
                    )
                industry_ids.update(types_in_blueprint(blueprint))
        if options.selection is SelectionMode.SCRAPMETAL:
            material_records = snapshot.records(
                "typeMaterials", converter=converters.typeMaterials
            )
            type_materials: dict[int, TypeMaterialsRecord] = {}
            for key, record in material_records:
                if key != record.typeID:
                    raise ValueError(
                        f"Static type-material key {key!r} disagrees with record ID."
                    )
                type_materials[record.typeID] = record
            if not type_materials:
                raise typer.BadParameter(
                    "Static type materials dataset must be populated."
                )
            selected_ids &= types_in_type_materials(type_materials)
        return StaticSelection(
            regions=regions,
            types=types,
            selected_ids=selected_ids,
            excluded_ids=excluded_ids,
            unpublished_ids=unpublished_ids,
            market_ids=market_ids,
            industry_ids=industry_ids,
        )


async def _fetch_market_history(
    *, settings: EveArgusSettings, options: HistoryFetchOptions
) -> None:
    """Validate selection, finish each regional run, then report overall totals."""
    messenger = Console(stderr=True, quiet=options.quiet)
    errors = Console(stderr=True)
    totals = bulk.MarketHistoryBulkResult(total=0)
    discovery_failed = 0
    static = _load_static_selection(settings=settings, options=options)
    regions = static.regions
    types = static.types
    selected_ids = static.selected_ids
    excluded_ids = static.excluded_ids
    unpublished_ids = static.unpublished_ids
    market_ids = static.market_ids
    industry_ids = static.industry_ids
    async with EveArgusResources(settings) as resources:
        for region_id in options.region_ids:
            region = regions.get(region_id)
            label = f"{region.name.en if region is not None else 'Unknown region'} ({region_id})"
            type_ids = selected_ids
            if options.selection is SelectionMode.ACTIVE:
                messenger.print(
                    f"Discovering active market types: {label}", markup=False
                )
                try:
                    type_ids = await active_type_ids(
                        resources.esi_link,
                        region_id=region_id,
                        compatibility_date=settings.compatibility_date,
                    )
                except Exception as error:
                    logger.exception(
                        "Active market-type discovery failed for region %s", region_id
                    )
                    errors.print(
                        f"Failed active-type discovery: {label}: "
                        f"{type(error).__name__}: {error}",
                        markup=False,
                    )
                    discovery_failed += 1
                    continue
            if options.selection in (SelectionMode.ACTIVE, SelectionMode.INDUSTRY):
                source = (
                    "active"
                    if options.selection is SelectionMode.ACTIVE
                    else "industry"
                )
                if options.selection is SelectionMode.INDUSTRY:
                    type_ids = industry_ids
                unpublished_count = len(type_ids & unpublished_ids)
                type_ids = type_ids - unpublished_ids
                unknown_ids = type_ids - types.keys()
                if unknown_ids:
                    errors.print(
                        f"Warning: {label} has {len(unknown_ids)} {source} type IDs "
                        f"missing from the static types dataset: {sorted(unknown_ids)}. "
                        "These IDs are excluded because market membership is unknown. "
                        "Consider updating the static database.",
                        markup=False,
                    )
                nonmarket_count = len(type_ids - market_ids)
                type_ids &= market_ids
                if options.include:
                    type_ids &= selected_ids
                type_ids = type_ids - excluded_ids
                messenger.print(
                    f"{label}: excluded {unpublished_count} unpublished {source} types; "
                    f"excluded {nonmarket_count} nonmarket or unknown types.",
                    markup=False,
                )
            messenger.print(
                f"Region: {label}; selected {len(type_ids)} types; "
                f"workers {options.worker_count}; failure limit {options.failure_limit}.",
                markup=False,
            )
            summary = await _fetch_region_history(
                resources=resources,
                options=options,
                compatibility_date=settings.compatibility_date,
                region_id=region_id,
                region_label=label,
                type_ids=type_ids,
                types=types,
                messenger=messenger,
                errors=errors,
            )
            messenger.print(
                f"Market history for {label}: {_summary_text(summary)}",
                markup=False,
            )
            if summary.aborted:
                errors.print(
                    f"Aborted: {label} reached its regional limit of "
                    f"{options.failure_limit} failed updates. Pending tasks were "
                    "cancelled; committed updates were retained.",
                    markup=False,
                )
            totals.total += summary.total
            totals.updated += summary.updated
            totals.skipped += summary.skipped
            totals.failed += summary.failed
            totals.cancelled += summary.cancelled
    messenger.print(
        f"Market history total: {_summary_text(totals)} "
        f"discovery_failed={discovery_failed}."
    )
    if totals.failed or discovery_failed:
        raise typer.Exit(code=1)


def _summary_text(summary: bulk.MarketHistoryBulkResult) -> str:
    """Format reconciled totals without counting cancellation as completion."""
    return (
        f"updated={summary.updated}, skipped={summary.skipped}, failed={summary.failed}, "
        f"cancelled={summary.cancelled}, not_started={summary.not_started}."
    )


async def _fetch_region_history(
    *,
    resources: EveArgusResources,
    options: HistoryFetchOptions,
    region_id: int,
    region_label: str,
    type_ids: set[int],
    types: Mapping[int, TypesRecord],
    messenger: Console,
    errors: Console,
    compatibility_date: str | None = None,
) -> bulk.MarketHistoryBulkResult:
    """Execute one region with independent limits, counters, and progress cleanup."""
    if not type_ids:
        messenger.print("No market types selected; nothing to update.")
        return bulk.MarketHistoryBulkResult(total=0)
    live = options.progress is ProgressStyle.LIVE or (
        options.progress is ProgressStyle.AUTO and errors.is_terminal
    )
    with Progress(
        SpinnerColumn(),
        TextColumn("{task.description}", markup=False),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        TextColumn(
            "updated={task.fields[updated]} skipped={task.fields[skipped]} "
            "failed={task.fields[failed]}"
        ),
        TextColumn("{task.fields[last_type]}", markup=False),
        console=errors,
        disable=options.quiet or not live,
        transient=True,
    ) as progress:
        task_id = progress.add_task(
            f"Market history: {region_label}",
            total=len(type_ids),
            updated=0,
            skipped=0,
            failed=0,
            last_type="Waiting for updates",
        )
        counts = dict.fromkeys(UpdateStatus, 0)
        completed = 0

        def report(event: MarketHistoryEvent) -> None:
            nonlocal completed
            if not isinstance(event, MarketHistoryPairCompleted):
                return
            region_id, type_id, result = event.region_id, event.type_id, event.update
            completed += 1
            counts[result.status] += 1
            progress.update(
                task_id,
                advance=1,
                updated=counts[UpdateStatus.UPDATED],
                skipped=counts[UpdateStatus.SKIPPED],
                failed=counts[UpdateStatus.FAILED],
                last_type=f"type {type_id}",
            )
            if result.status is UpdateStatus.FAILED:
                report_market_history_failure(
                    messenger=errors,
                    region_label=region_label,
                    type_id=type_id,
                    type_record=types.get(type_id),
                    failure_message=result.failure_message,
                )
            elif options.single_pair:
                report_update_result(
                    result,
                    messenger=messenger,
                    dataset_name=f"market history for region {region_id}, type {type_id}",
                )
            if not live and completed % options.worker_count == 0:
                messenger.print(
                    f"Completed {completed}/{len(type_ids)} pairs for {region_label}.",
                    markup=False,
                )

        result = await fetch_market_history_operation(
            resources,
            region_ids=(region_id,),
            type_ids=type_ids,
            on_event=report,
            worker_count=options.worker_count,
            failure_limit=options.failure_limit,
            stale_after_days=options.stale_after_days,
            compatibility_date=compatibility_date,
        )
        return result.regions[0].summary
