"""Generate per-hub scrapmetal reprocessing reports from local read-only databases."""

import logging
import sqlite3
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import typer
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console
from whenever import Instant

from pfmsoft.eve_argus.application.hub_snapshots import HubSnapshot
from pfmsoft.eve_argus.application.scrapmetal import (
    ScrapmetalDealsCollected,
    ScrapmetalEvent,
    ScrapmetalHistoryUnavailable,
    ScrapmetalPrepared,
    ScrapmetalStarted,
    collect_scrapmetal_reports,
)
from pfmsoft.eve_argus.cli.helpers import (
    LegacyStaticOption,
    get_eve_argus_settings_from_context,
    validate_static_source_options,
)
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.reports.scrapmetal import (
    HISTORY_STALE_DAYS,
    ScrapmetalOptions,
)
from pfmsoft.eve_argus.reports.scrapmetal_render import (
    render_scrapmetal_deals_csv,
    render_scrapmetal_deals_json,
    render_scrapmetal_deals_markdown,
    render_scrapmetal_price_points_csv,
    render_scrapmetal_price_points_json,
)
from pfmsoft.eve_argus.settings import EveArgusSettings

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)

HISTORY_FETCH_HINT = (
    "Run 'eve-argus fetch market-history --hubs --scrapmetal' to fetch history."
)


def _percent_option(help_text: str) -> typer.models.OptionInfo:
    return typer.Option(min=0, max=100, help=help_text)


@app.command(name="scrapmetal")
def scrapmetal(
    ctx: typer.Context,
    to: Annotated[
        Path,
        typer.Option("--to", help="Directory for per-hub deals and price points."),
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
    yield_percent: Annotated[
        float, _percent_option("Reprocessing yield percent.")
    ] = 55.0,
    reprocessing_tax: Annotated[
        float, _percent_option("Reprocessing tax percent of gross material value.")
    ] = 0.0,
    sales_tax: Annotated[
        float, _percent_option("Sales tax percent of gross material value.")
    ] = 0.0,
    broker_fee: Annotated[
        float,
        _percent_option("Listing cost percent; applies to the sell-order table only."),
    ] = 0.0,
    min_profit: Annotated[
        float, typer.Option(min=0, help="Minimum total profit (ISK) to rank a deal.")
    ] = 100_000.0,
    min_margin: Annotated[
        float, typer.Option(min=0, help="Minimum margin percent to buy and rank.")
    ] = 5.0,
    max_slippage: Annotated[
        float,
        typer.Option(min=0, help="Maximum immediate output slippage percent."),
    ] = 10.0,
) -> None:
    """Find hub items to buy and reprocess for profit, and sourcing price points.

    Writes per-hub deal reports (Markdown, CSV, JSON) and one price-point list
    (CSV, JSON) from the latest stored orders and history, without fetching data.
    """
    validate_static_source_options(
        argus_static=argus_static, legacy_static=legacy_static
    )
    settings = get_eve_argus_settings_from_context(ctx)
    errors = Console(stderr=True)
    try:
        options = ScrapmetalOptions(
            yield_percent=_decimal(yield_percent),
            reprocessing_tax=_decimal(reprocessing_tax),
            sales_tax=_decimal(sales_tax),
            broker_fee=_decimal(broker_fee),
            min_profit=_decimal(min_profit),
            min_margin=_decimal(min_margin),
            max_slippage=_decimal(max_slippage),
        )
        _generate_reports(
            settings=settings,
            destination=to,
            overwrite=overwrite,
            options=options,
            messenger=Console(stderr=True, quiet=quiet),
            errors=errors,
            argus_static=argus_static,
        )
    except (
        OSError,
        sqlite3.Error,
        SdeError,
        ValueError,
        LookupError,
        RuntimeError,
    ) as error:
        logger.error("Scrapmetal report failed: %s", error)
        errors.print(f"Error: {error}", markup=False, soft_wrap=True)
        raise typer.Exit(code=1) from error


def _decimal(value: float) -> Decimal:
    """Convert a CLI float without binary-float artifacts or a trailing `.0`."""
    return Decimal(int(value)) if value.is_integer() else Decimal(str(value))


def _output_paths(
    *,
    destination: Path,
    snapshots: Sequence[HubSnapshot],
    generated_at: Instant,
    overwrite: bool,
) -> tuple[dict[str, Path], Path]:
    """Name and preflight every output before any data is calculated.

    Returns:
        Per-hub deal file stems keyed by hub name, and the price-point file stem.

    Raises:
        ValueError: If a name is empty, collides, or exists without --overwrite.
    """
    stems: dict[str, Path] = {}
    for snapshot in snapshots:
        name = file_safe_string(snapshot.hub.system_name)
        timestamp = file_safe_string(snapshot.response.received_at)
        if not name or not timestamp:
            raise ValueError(
                f"Empty sanitized filename component for hub {snapshot.hub.system_name}."
            )
        stems[snapshot.hub.system_name] = (
            destination / f"scrapmetal-deals-{name}-{timestamp}"
        )
    price_points = (
        destination
        / f"scrapmetal-price-points-{file_safe_string(generated_at.format_iso())}"
    )
    paths: set[Path] = set()
    output_specs: list[tuple[Path, tuple[str, ...]]] = [
        (stem, (".md", ".csv", ".json")) for stem in stems.values()
    ]
    output_specs.append((price_points, (".csv", ".json")))
    for stem, suffixes in output_specs:
        for suffix in suffixes:
            path = stem.with_name(stem.name + suffix)
            if path in paths:
                raise ValueError(f"Report filename collision: {path}")
            paths.add(path)
            if path.exists() and (not overwrite or not path.is_file()):
                raise ValueError(
                    f"Report path already exists: {path}. "
                    "Use --overwrite to replace existing files."
                )
    return stems, price_points


def _warn_history(
    *,
    system_name: str,
    newest: str | None,
    generated_at: Instant,
    errors: Console,
) -> None:
    """Warn when a hub has no usable or only stale history."""
    if newest is None:
        errors.print(
            f"Warning: No market history for {system_name} scrapmetal items; "
            f"history context is omitted. {HISTORY_FETCH_HINT}",
            markup=False,
            soft_wrap=True,
        )
        return
    age = (
        date.fromisoformat(generated_at.format_iso()[:10]) - date.fromisoformat(newest)
    ).days
    if age > HISTORY_STALE_DAYS:
        errors.print(
            f"Warning: {system_name} market history ends {newest}, "
            f"{age} days ago. {HISTORY_FETCH_HINT}",
            markup=False,
            soft_wrap=True,
        )


def _generate_reports(
    *,
    settings: EveArgusSettings,
    destination: Path,
    overwrite: bool,
    options: ScrapmetalOptions,
    messenger: Console,
    errors: Console,
    argus_static: bool,
) -> None:
    """Preflight every hub, render all outputs, then write without refreshing data."""
    if destination.exists() and not destination.is_dir():
        raise ValueError(f"Report destination is not a directory: {destination}")
    generated_at = Instant.now()
    outputs: dict[Path, str] = {}
    stems: dict[str, Path] = {}
    price_points_stem: Path | None = None

    def report_progress(event: ScrapmetalEvent) -> None:
        nonlocal stems, price_points_stem
        if isinstance(event, ScrapmetalPrepared):
            stems, price_points_stem = _output_paths(
                destination=destination,
                snapshots=event.snapshots,
                generated_at=event.generated_at,
                overwrite=overwrite,
            )
        elif isinstance(event, ScrapmetalHistoryUnavailable):
            errors.print(
                "Warning: market history database not found at "
                f"{event.path}; history context and "
                f"price-point history values are omitted. {HISTORY_FETCH_HINT}",
                markup=False,
                soft_wrap=True,
            )
        elif isinstance(event, ScrapmetalStarted):
            snapshot = event.snapshot
            hub, response = snapshot.hub, snapshot.response
            messenger.print(
                f"Evaluating {hub.system_name} scrapmetal deals from orders received "
                f"{response.received_at}...",
                markup=False,
                soft_wrap=True,
            )
        elif isinstance(event, ScrapmetalDealsCollected):
            report = event.report
            if report.is_stale:
                errors.print(
                    f"Warning: the stored {report.system_name} order snapshot has "
                    "expired; it was not refreshed.",
                    markup=False,
                    soft_wrap=True,
                )
            stem = stems[report.system_name]
            outputs[stem.with_name(stem.name + ".md")] = (
                render_scrapmetal_deals_markdown(report)
            )
            outputs[stem.with_name(stem.name + ".csv")] = render_scrapmetal_deals_csv(
                report
            )
            outputs[stem.with_name(stem.name + ".json")] = render_scrapmetal_deals_json(
                report
            )
        else:
            messenger.print(
                "Calculating scrapmetal price points...", markup=False, soft_wrap=True
            )

    result = collect_scrapmetal_reports(
        settings,
        options=options,
        generated_at=generated_at,
        on_event=report_progress,
        argus_static=argus_static,
    )
    if result.history_available:
        for source in result.price_points.hubs:
            _warn_history(
                system_name=source.system_name,
                newest=source.history_newest_date,
                generated_at=generated_at,
                errors=errors,
            )
    if price_points_stem is None:
        raise RuntimeError("Scrapmetal report preparation did not run.")
    outputs[price_points_stem.with_name(price_points_stem.name + ".csv")] = (
        render_scrapmetal_price_points_csv(result.price_points)
    )
    outputs[price_points_stem.with_name(price_points_stem.name + ".json")] = (
        render_scrapmetal_price_points_json(result.price_points)
    )
    destination.mkdir(parents=True, exist_ok=True)
    for path, content in outputs.items():
        with path.open(
            "w" if overwrite else "x", encoding="utf-8", newline=""
        ) as stream:
            stream.write(content)
        messenger.print(f"Wrote {path}", markup=False, soft_wrap=True)
