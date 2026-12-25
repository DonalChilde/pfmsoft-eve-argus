"""Generate selected region and system price summaries from stored orders."""

import logging
import sqlite3
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated

import typer
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console

from pfmsoft.eve_argus.application.price_summaries import (
    InvalidPriceRegionError,
    InvalidPriceSystemError,
    PriceSummariesPrepared,
    PriceSummaryEvent,
    PriceSummarySource,
    PriceSummaryStarted,
    collect_regional_price_summaries,
)
from pfmsoft.eve_argus.cli.helpers import (
    LegacyStaticOption,
    get_eve_argus_settings_from_context,
    validate_static_source_options,
)
from pfmsoft.eve_argus.dynamic.order_summary import (
    FILTER_FACTOR_DEFAULT,
    validate_summary_options,
)
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.reports.price_summaries_render import (
    render_price_summaries_csv,
    render_price_summaries_json,
)
from pfmsoft.eve_argus.settings import EveArgusSettings

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)


@app.command(name="price-summaries")
def price_summaries(
    ctx: typer.Context,
    to: Annotated[
        Path,
        typer.Option("--to", help="Directory for per-scope CSV and JSON reports."),
    ],
    region_id: Annotated[
        list[int] | None,
        typer.Option("--region-id", help="Region ID; repeat to select multiple."),
    ] = None,
    system_id: Annotated[
        list[int] | None,
        typer.Option("--system-id", help="System ID; repeat to select multiple."),
    ] = None,
    hubs: Annotated[
        bool,
        typer.Option("--hubs", help="Append configured market-hub system scopes."),
    ] = False,
    filter_factor: Annotated[
        str,
        typer.Option(
            "--filter-factor",
            help="Outlier filter factor; must be finite and greater than 1.",
        ),
    ] = str(FILTER_FACTOR_DEFAULT),
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace existing report files.")
    ] = False,
    quiet: Annotated[
        bool,
        typer.Option(
            "--quiet", help="Suppress progress, not errors or stale-data warnings."
        ),
    ] = False,
    argus_static: Annotated[
        bool,
        typer.Option(
            "--argus-static",
            help="Read the active Argus-owned generation; never fall back to Eve-SD.",
        ),
    ] = False,
    legacy_static: LegacyStaticOption = False,
) -> None:
    """Export region- or system-scoped prices from the latest stored orders."""
    validate_static_source_options(
        argus_static=argus_static, legacy_static=legacy_static
    )
    if not region_id and not system_id and not hubs:
        raise typer.BadParameter(
            "Select at least one --region-id, --system-id, or use --hubs."
        )
    try:
        factor = Decimal(filter_factor)
    except InvalidOperation as error:
        raise typer.BadParameter(
            "Filter factor must be a decimal number.", param_hint="--filter-factor"
        ) from error
    try:
        validate_summary_options(system_id=None, location_id=None, filter_factor=factor)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--filter-factor") from error

    settings = get_eve_argus_settings_from_context(ctx)
    errors = Console(stderr=True)
    try:
        _generate_reports(
            settings=settings,
            destination=to,
            region_ids=region_id or [],
            system_ids=system_id or [],
            hubs=hubs,
            filter_factor=factor,
            overwrite=overwrite,
            messenger=Console(stderr=True, quiet=quiet),
            errors=errors,
            argus_static=argus_static,
        )
    except InvalidPriceRegionError as error:
        raise typer.BadParameter(str(error), param_hint="--region-id") from error
    except InvalidPriceSystemError as error:
        raise typer.BadParameter(str(error), param_hint="--system-id") from error
    except (
        OSError,
        sqlite3.Error,
        SdeError,
        ValueError,
        LookupError,
        RuntimeError,
    ) as error:
        logger.error("Price summaries export failed: %s", error)
        errors.print(f"Error: {error}", markup=False, soft_wrap=True)
        raise typer.Exit(code=1) from error


def _preflight_outputs(
    *,
    destination: Path,
    sources: tuple[PriceSummarySource, ...],
    overwrite: bool,
) -> dict[tuple[int, int | None], Path]:
    """Validate all paths and return sanitized output stems keyed by scope."""
    stems: dict[tuple[int, int | None], Path] = {}
    paths: set[Path] = set()
    for source in sources:
        scope = source.scope
        timestamp = file_safe_string(source.response.received_at)
        name = file_safe_string(scope.name)
        if not name or not timestamp:
            raise ValueError(
                f"Empty sanitized filename component for scope {scope.name}."
            )
        stem = destination / f"price-summary-{name}-{timestamp}"
        stems[(scope.region_id, scope.system_id)] = stem
        for suffix in (".csv", ".json"):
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


def _generate_reports(
    *,
    settings: EveArgusSettings,
    destination: Path,
    region_ids: list[int],
    system_ids: list[int],
    hubs: bool,
    filter_factor: Decimal,
    overwrite: bool,
    messenger: Console,
    errors: Console,
    argus_static: bool = False,
) -> None:
    """Preflight scopes and outputs, render every report, then write the exports."""
    if destination.exists() and not destination.is_dir():
        raise ValueError(f"Report destination is not a directory: {destination}")
    outputs: dict[Path, str] = {}
    stems: dict[tuple[int, int | None], Path] = {}

    def report_progress(event: PriceSummaryEvent) -> None:
        nonlocal stems
        if isinstance(event, PriceSummariesPrepared):
            stems = _preflight_outputs(
                destination=destination,
                sources=event.sources,
                overwrite=overwrite,
            )
            return
        if isinstance(event, PriceSummaryStarted):
            messenger.print(
                f"Calculating {event.source.scope.name} prices from orders received "
                f"{event.source.response.received_at}...",
                markup=False,
            )
            return
        report = event.report
        name = report.region_name if report.system_id is None else report.system_name
        if report.is_stale:
            errors.print(
                f"Warning: the stored {name} order snapshot has "
                "expired; it was not refreshed.",
                markup=False,
            )
        stem = stems[(report.region_id, report.system_id)]
        outputs[stem.with_name(stem.name + ".csv")] = render_price_summaries_csv(report)
        outputs[stem.with_name(stem.name + ".json")] = render_price_summaries_json(
            report
        )

    collect_regional_price_summaries(
        settings,
        region_ids=region_ids,
        system_ids=system_ids,
        hubs=hubs,
        filter_factor=filter_factor,
        on_event=report_progress,
        argus_static=argus_static,
    )

    destination.mkdir(parents=True, exist_ok=True)
    for path, content in outputs.items():
        with path.open(
            "w" if overwrite else "x", encoding="utf-8", newline=""
        ) as stream:
            stream.write(content)
        messenger.print(f"Wrote {path}", markup=False)
