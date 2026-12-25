"""Generate per-station trading reports from local read-only databases."""

import logging
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console
from whenever import Instant

from pfmsoft.eve_argus.application.hub_snapshots import HubSnapshot
from pfmsoft.eve_argus.application.station_trades import (
    InvalidStationTradeMarketGroupError,
    StationTradesEvent,
    StationTradesHistoryUnavailable,
    StationTradesPrepared,
    StationTradesStarted,
    collect_station_trade_reports,
)
from pfmsoft.eve_argus.cli.helpers import (
    LegacyStaticOption,
    get_eve_argus_settings_from_context,
    validate_static_source_options,
)
from pfmsoft.eve_argus.cli.reports._hub_snapshots import (
    option_decimal,
    percent_option,
)
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.reports.station_trades import (
    StationTradesOptions,
    StationTradesReport,
)
from pfmsoft.eve_argus.reports.station_trades_render import (
    render_station_trades_csv,
    render_station_trades_json,
    render_station_trades_markdown,
)
from pfmsoft.eve_argus.settings import EveArgusSettings

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)

HISTORY_FETCH_HINT = (
    "Run 'eve-argus fetch market-history --hubs --market-types' to fetch history."
)


@app.command(name="station-trades")
def station_trades(
    ctx: typer.Context,
    to: Annotated[
        Path,
        typer.Option("--to", help="Directory for per-station reports."),
    ],
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace existing report files.")
    ] = False,
    quiet: Annotated[
        bool,
        typer.Option("--quiet", help="Suppress progress, not errors or data warnings."),
    ] = False,
    argus_static: Annotated[
        bool,
        typer.Option(
            "--argus-static",
            help="Read the active Argus generation; never fall back to Eve-SD.",
        ),
    ] = False,
    legacy_static: LegacyStaticOption = False,
    buy_broker_fee: Annotated[
        float, percent_option("Broker fee percent on the proposed buy order.")
    ] = 0.0,
    sell_broker_fee: Annotated[
        float, percent_option("Broker fee percent on the proposed sell order.")
    ] = 0.0,
    sales_tax: Annotated[
        float, percent_option("Sales tax percent of the gross sale value.")
    ] = 0.0,
    participation_percent: Annotated[
        float,
        percent_option(
            "Assumed percent of regional daily volume completed (greater than 0)."
        ),
    ] = 1.0,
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
) -> None:
    """Find items to buy and relist at each hub's primary station.

    Writes per-station Markdown, CSV, and JSON reports from the latest stored
    regional orders and history, without fetching data. Rows are ranked by an
    estimated daily net profit from a share of regional traded volume.
    """
    validate_static_source_options(
        argus_static=argus_static, legacy_static=legacy_static
    )
    try:
        options = StationTradesOptions(
            participation_percent=option_decimal(participation_percent),
            acquisition_broker_fee_percent=option_decimal(buy_broker_fee),
            sale_broker_fee_percent=option_decimal(sell_broker_fee),
            sales_tax_percent=option_decimal(sales_tax),
            include_market_group_ids=tuple(sorted(set(include or ()))),
            exclude_market_group_ids=tuple(sorted(set(exclude or ()))),
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    settings = get_eve_argus_settings_from_context(ctx)
    errors = Console(stderr=True)
    try:
        _generate_reports(
            settings=settings,
            destination=to,
            overwrite=overwrite,
            options=options,
            messenger=Console(stderr=True, quiet=quiet),
            errors=errors,
            argus_static=argus_static,
        )
    except InvalidStationTradeMarketGroupError as error:
        raise typer.BadParameter(str(error)) from error
    except (
        OSError,
        sqlite3.Error,
        SdeError,
        ValueError,
        LookupError,
        RuntimeError,
    ) as error:
        logger.error("Station trades report failed: %s", error)
        errors.print(f"Error: {error}", markup=False, soft_wrap=True)
        raise typer.Exit(code=1) from error


def _output_stems(
    *, destination: Path, snapshots: Sequence[HubSnapshot], overwrite: bool
) -> dict[int, Path]:
    """Name and preflight every output before any data is calculated.

    Returns:
        File stems keyed by station ID.

    Raises:
        ValueError: If a name is empty, collides, or exists without --overwrite.
    """
    stems: dict[int, Path] = {}
    paths: set[Path] = set()
    for snapshot in snapshots:
        hub = snapshot.hub
        name = file_safe_string(hub.system_name)
        timestamp = file_safe_string(snapshot.response.received_at)
        if not name or not timestamp:
            raise ValueError(
                f"Empty sanitized filename component for hub {hub.system_name}."
            )
        stem = destination / f"station-trades-{name}-{hub.station_id}-{timestamp}"
        stems[hub.station_id] = stem
        for suffix in (".md", ".csv", ".json"):
            path = stem.with_name(stem.name + suffix)
            if path in paths:
                raise ValueError(f"Report filename collision: {path}")
            paths.add(path)
            if path.exists() and (not overwrite or not path.is_file()):
                raise ValueError(
                    f"Report path already exists: {path}. "
                    "Use --overwrite to replace existing files."
                )
    return stems


def _warn(reports: Sequence[StationTradesReport], errors: Console) -> None:
    """Print each distinct data warning once, naming the affected hubs.

    Data warnings remain visible with --quiet.
    """
    hubs_by_warning: dict[str, list[str]] = {}
    for report in reports:
        for warning in report.warnings:
            hubs_by_warning.setdefault(warning, []).append(report.hub.system_name)
    for warning, hubs in hubs_by_warning.items():
        errors.print(
            f"Warning [{', '.join(hubs)}]: {warning}", markup=False, soft_wrap=True
        )


def _generate_reports(
    *,
    settings: EveArgusSettings,
    destination: Path,
    overwrite: bool,
    options: StationTradesOptions,
    messenger: Console,
    errors: Console,
    argus_static: bool,
) -> None:
    """Preflight every hub, render all outputs, then write without refreshing data."""
    if destination.exists() and not destination.is_dir():
        raise ValueError(f"Report destination is not a directory: {destination}")
    generated_at = Instant.now()
    outputs: dict[Path, str] = {}
    stems: dict[int, Path] = {}

    def report_progress(event: StationTradesEvent) -> None:
        nonlocal stems
        if isinstance(event, StationTradesPrepared):
            stems = _output_stems(
                destination=destination, snapshots=event.snapshots, overwrite=overwrite
            )
        elif isinstance(event, StationTradesHistoryUnavailable):
            errors.print(
                "Warning: market history database not found at "
                f"{event.path}; daily estimates are unknown "
                f"and no rows are ranked. {HISTORY_FETCH_HINT}",
                markup=False,
                soft_wrap=True,
            )
        elif isinstance(event, StationTradesStarted):
            snapshot = event.snapshot
            hub, response = snapshot.hub, snapshot.response
            messenger.print(
                f"Evaluating {hub.station_name} station trades from orders received "
                f"{response.received_at}...",
                markup=False,
                soft_wrap=True,
            )
        else:
            report = event.report
            stem = stems[report.hub.station_id]
            outputs[stem.with_name(stem.name + ".md")] = render_station_trades_markdown(
                report
            )
            outputs[stem.with_name(stem.name + ".csv")] = render_station_trades_csv(
                report
            )
            outputs[stem.with_name(stem.name + ".json")] = render_station_trades_json(
                report
            )

    result = collect_station_trade_reports(
        settings,
        options=options,
        generated_at=generated_at,
        on_event=report_progress,
        argus_static=argus_static,
    )
    _warn(result.reports, errors)
    destination.mkdir(parents=True, exist_ok=True)
    for path, content in outputs.items():
        with path.open(
            "w" if overwrite else "x", encoding="utf-8", newline=""
        ) as stream:
            stream.write(content)
        messenger.print(f"Wrote {path}", markup=False, soft_wrap=True)
