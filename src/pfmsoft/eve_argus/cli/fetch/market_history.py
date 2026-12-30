"""Fetch market history with shared selection and regional execution."""

import asyncio
import logging
import sqlite3
from contextlib import ExitStack
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from time import monotonic
from typing import Annotated

import typer
from pfmsoft.eve_link import EveLinkError, create_eve_link
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeElapsedColumn,
)

from pfmsoft.eve_argus.application.market_history import (
    HistoryEvent,
    HistoryPairOutcome,
    HistoryProgress,
    HistoryRegionResult,
    HistoryTotals,
    MarketHistoryDiscoveryFailed,
    MarketHistoryDiscoveryStarted,
    MarketHistoryRegionStarted,
    MarketHistorySelectionResolved,
    fetch_history,
)
from pfmsoft.eve_argus.application.market_history_selection import (
    HistorySelectionError,
    HistorySelectionRequest,
    HistoryTypeSelectionError,
    SelectionMode,
    prepare_history_selection,
)
from pfmsoft.eve_argus.cli.fetch._helpers import (
    report_market_history_failure,
)
from pfmsoft.eve_argus.cli.fetch._selection_file import load_selection_file
from pfmsoft.eve_argus.cli.helpers import (
    get_eve_argus_settings_from_context,
)
from pfmsoft.eve_argus.esi_source.errors import EsiSourceError, ObserverError
from pfmsoft.eve_argus.esi_source.source import EsiSource
from pfmsoft.eve_argus.market_history_new import HistoryService, HistoryStore
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static import open_static_snapshot

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)
_PLAIN_PROGRESS_INTERVAL_SECONDS = 5.0


class ProgressStyle(StrEnum):
    """Available terminal reporting styles."""

    AUTO = "auto"
    LIVE = "live"
    PLAIN = "plain"


@dataclass(slots=True, kw_only=True, frozen=True)
class HistoryFetchOptions:
    """Validated command options shared by each regional run."""

    region_ids: list[int]
    type_ids: set[int]
    selection: SelectionMode
    include: set[int]
    exclude: set[int]
    progress: ProgressStyle
    quiet: bool

    @property
    def single_pair(self) -> bool:
        """Whether explicit selection requests exactly one region/type pair."""
        return (
            self.selection is SelectionMode.EXPLICIT
            and len(self.region_ids) == 1
            and len(self.type_ids) == 1
        )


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
    progress: Annotated[
        ProgressStyle,
        typer.Option(
            "--progress", help="Auto uses live progress on interactive terminals."
        ),
    ] = ProgressStyle.AUTO,
    quiet: Annotated[
        bool,
        typer.Option("--quiet", help="Suppress progress messages, but not errors."),
    ] = False,
    argus_static: Annotated[
        bool,
        typer.Option(
            "--argus-static",
            help="Read the active Argus generation; never fall back to Eve-SD.",
        ),
    ] = False,
) -> None:
    """Fetch history using exactly one type-selection mode, region by region.

    Includes/excludes apply to active, market, industry, and scrapmetal selections,
    not explicit or --from type IDs. Regions are processed as --region-id, then
    --from, then hubs. All supplied IDs are validated against native Argus static
    data. Eve Link manages concurrency, retries, and rate limits. ESI expiry
    determines freshness. Writes use the independent new history database;
    legacy readers are not updated. Failures retain committed writes and exit
    nonzero after later regions finish.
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
            (SelectionMode.VALIDATED, from_file is not None),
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
    if selection in (SelectionMode.EXPLICIT, SelectionMode.VALIDATED) and (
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
        progress=progress,
        quiet=quiet,
    )
    settings = get_eve_argus_settings_from_context(ctx)
    try:
        asyncio.run(_fetch_market_history(settings=settings, options=options))
    except HistoryTypeSelectionError as error:
        raise typer.BadParameter(
            str(error), param_hint="--from" if from_file is not None else "--type-id"
        ) from error
    except HistorySelectionError as error:
        raise typer.BadParameter(str(error)) from error
    except typer.Exit:
        raise
    except (
        OSError,
        sqlite3.Error,
        EsiSourceError,
        EveLinkError,
        ObserverError,
        ValueError,
        LookupError,
        RuntimeError,
        ExceptionGroup,
    ) as error:
        detail = _error_text(error)
        logger.error("Market-history fetch failed: %s", detail)
        Console(stderr=True).print(f"Error: {detail}", markup=False)
        raise typer.Exit(code=1) from error


def _error_text(error: BaseException) -> str:
    """Include secondary observer errors and grouped failures in diagnostics."""
    parts = [str(error) or type(error).__name__, *getattr(error, "__notes__", ())]
    if isinstance(error, BaseExceptionGroup):
        parts.extend(_error_text(item) for item in error.exceptions)
    elif isinstance(error.__cause__, BaseExceptionGroup):
        parts.append(_error_text(error.__cause__))
    return "\n".join(parts)


async def _fetch_market_history(
    *, settings: EveArgusSettings, options: HistoryFetchOptions
) -> None:
    """Validate selection, finish each regional run, then report overall totals."""
    messenger = Console(stderr=True, quiet=options.quiet)
    errors = Console(stderr=True)
    live = options.progress is ProgressStyle.LIVE or (
        options.progress is ProgressStyle.AUTO and errors.is_terminal
    )
    progress: Progress | None = None
    task_id: TaskID | None = None
    counts = HistoryTotals()
    last_plain = monotonic()
    with ExitStack() as resources:
        snapshot = resources.enter_context(open_static_snapshot(settings))
        static = prepare_history_selection(
            settings,
            request=HistorySelectionRequest(
                region_ids=tuple(options.region_ids),
                mode=options.selection,
                type_ids=frozenset(options.type_ids),
                include=frozenset(options.include),
                exclude=frozenset(options.exclude),
            ),
            snapshot=snapshot,
        )
        store = resources.enter_context(
            HistoryStore(database=settings.market_history_new_database)
        )
        progress_stack = resources.enter_context(ExitStack())

        def report(event: HistoryEvent) -> None:
            nonlocal progress, task_id, counts, last_plain
            region = static.regions.get(event.region_id)
            region_name = region.name if region is not None else "Unknown region"
            label = f"{region_name} ({event.region_id})"
            if isinstance(event, MarketHistoryDiscoveryStarted):
                messenger.print(
                    f"Discovering active market types: {label}", markup=False
                )
                progress_stack.close()
                progress = progress_stack.enter_context(
                    Progress(
                        SpinnerColumn(),
                        TextColumn("{task.description}", markup=False),
                        TextColumn("{task.fields[fetch]}", markup=False),
                        console=errors,
                        disable=options.quiet or not live,
                        transient=True,
                    )
                )
                task_id = progress.add_task(
                    f"Discovering active market types: {label}",
                    total=None,
                    fetch="Waiting for requests",
                )
                last_plain = monotonic()
                return
            if isinstance(event, MarketHistoryDiscoveryFailed):
                progress_stack.close()
                progress = None
                task_id = None
                error = event.error
                logger.error(
                    "Active market-type discovery failed for region %s",
                    event.region_id,
                    exc_info=(type(error), error, error.__traceback__),
                )
                errors.print(
                    f"Failed active-type discovery: {label}: "
                    f"{type(error).__name__}: {_error_text(error)}",
                    markup=False,
                )
                return
            if isinstance(event, MarketHistorySelectionResolved):
                selected = event.selection
                type_count = len(selected.type_ids)
                if options.selection in (SelectionMode.ACTIVE, SelectionMode.INDUSTRY):
                    source = (
                        "active"
                        if options.selection is SelectionMode.ACTIVE
                        else "industry"
                    )
                    if selected.unknown_ids:
                        errors.print(
                            f"Warning: {label} has {len(selected.unknown_ids)} {source} type IDs "
                            f"missing from the static types dataset: {sorted(selected.unknown_ids)}. "
                            "These IDs are excluded because market membership is unknown. "
                            "Consider updating the static database.",
                            markup=False,
                        )
                    messenger.print(
                        f"{label}: excluded {selected.unpublished_count} unpublished {source} types; "
                        f"excluded {selected.nonmarket_count} nonmarket or unknown types.",
                        markup=False,
                    )
                messenger.print(
                    f"Region: {label}; selected {type_count} types.",
                    markup=False,
                )
                return
            if isinstance(event, MarketHistoryRegionStarted):
                progress_stack.close()
                progress = None
                task_id = None
                if not event.type_count:
                    messenger.print("No market types selected; nothing to update.")
                    return
                counts = HistoryTotals(selected=event.type_count)
                last_plain = monotonic()
                progress = progress_stack.enter_context(
                    Progress(
                        SpinnerColumn(),
                        TextColumn("{task.description}", markup=False),
                        BarColumn(),
                        MofNCompleteColumn(),
                        TimeElapsedColumn(),
                        TextColumn(
                            "updated={task.fields[updated]} fresh={task.fields[fresh]} "
                            "invalid={task.fields[invalid]} failed={task.fields[failed]}"
                        ),
                        TextColumn("{task.fields[fetch]}", markup=False),
                        console=errors,
                        disable=options.quiet or not live,
                        transient=True,
                    )
                )
                task_id = progress.add_task(
                    f"Market history: {label}",
                    total=event.type_count,
                    updated=0,
                    fresh=0,
                    invalid=0,
                    failed=0,
                    fetch="Waiting for requests",
                )
                return
            if isinstance(event, HistoryProgress):
                fetch = event.snapshot
                text = (
                    f"Fetch {fetch.completed}/{fetch.total if fetch.total is not None else '?'} "
                    f"failed={fetch.failed} cached={fetch.cache_hits} "
                    f"cancelled={fetch.cancelled} elapsed={fetch.elapsed_seconds:.1f}s "
                    f"wait={fetch.cumulative_rate_limit_wait_seconds:.1f}s"
                )
                if fetch.paged_collections:
                    text += f" pages={fetch.pages_completed}/{fetch.pages_total} verifying={fetch.pages_verifying}"
                if progress is not None and task_id is not None:
                    progress.update(task_id, fetch=text)
                if (
                    not live
                    and monotonic() - last_plain >= _PLAIN_PROGRESS_INTERVAL_SECONDS
                ):
                    messenger.print(f"{label}: {event.phase}: {text}", markup=False)
                    last_plain = monotonic()
                return
            if isinstance(event, HistoryPairOutcome):
                result = event.update
                counts.add_result(result)
                if progress is not None and task_id is not None:
                    progress.update(
                        task_id,
                        advance=1,
                        updated=counts.updated,
                        fresh=counts.fresh,
                        invalid=counts.invalid,
                        failed=counts.failed,
                    )
                if result.outcome in ("failed", "invalid"):
                    report_market_history_failure(
                        messenger=errors,
                        region_label=label,
                        type_id=result.key.type_id,
                        type_record=static.types.get(result.key.type_id),
                        failure_message=result.reason,
                    )
                elif options.single_pair:
                    messenger.print(
                        f"{'Fetched and stored' if result.outcome == 'updated' else 'Using cached'} "
                        f"market history for region {event.region_id}, type {result.key.type_id}.",
                        markup=False,
                    )
                    state = store.check(key=result.key)
                    if state is not None and state.last_success is not None:
                        messenger.print(
                            f"Received at: {state.last_success.received_at}; "
                            f"ESI expiry: {state.last_success.expires_at}.",
                            markup=False,
                        )
                return
            if isinstance(event, HistoryRegionResult):
                progress_stack.close()
                progress = None
                task_id = None
                messenger.print(
                    f"Market history for {label}: {_summary_text(event.totals)}",
                    markup=False,
                )
                if event.error is not None:
                    errors.print(
                        f"Regional batch failed: {label}: {_error_text(event.error)}. "
                        f"Unresolved type IDs: {[key.type_id for key in event.error.unresolved]}. "
                        "Committed updates were retained.",
                        markup=False,
                    )

        link = await create_eve_link(settings.eve_link_settings)
        async with link:
            esi = EsiSource(link)
            result = await fetch_history(
                service=HistoryService(store=store, static=snapshot, esi=esi),
                esi=esi,
                selection=static,
                on_event=report,
                observe_progress=not options.quiet,
            )
    messenger.print(
        f"Market history total: {_summary_text(result.totals)} "
        f"discovery_failed={len(result.discovery_failures)}."
    )
    if result.failed:
        raise typer.Exit(code=1)


def _summary_text(summary: HistoryTotals) -> str:
    """Format reconciled totals without counting cancellation as completion."""
    return (
        f"selected={summary.selected}, updated={summary.updated}, fresh={summary.fresh}, "
        f"invalid={summary.invalid}, failed={summary.failed}, unresolved={summary.unresolved}."
    )
