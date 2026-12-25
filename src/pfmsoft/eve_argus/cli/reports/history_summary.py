"""Generate per-region summaries from stored market history."""

import logging
import sqlite3
from datetime import date
from pathlib import Path
from typing import Annotated

import typer
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console
from whenever import Instant

from pfmsoft.eve_argus.application.history_summary import (
    HistorySummaryEvent,
    InvalidHistoryRegionError,
    collect_history_summaries,
)
from pfmsoft.eve_argus.cli.helpers import (
    LegacyStaticOption,
    get_eve_argus_settings_from_context,
    validate_static_source_options,
)
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.models.market_hubs import MARKET_HUBS
from pfmsoft.eve_argus.reports.history_summary import HistorySummaryReport
from pfmsoft.eve_argus.reports.history_summary_render import (
    render_history_summary_csv,
    render_history_summary_json,
)
from pfmsoft.eve_argus.settings import EveArgusSettings

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)


@app.command(name="history-summary")
def history_summary(
    ctx: typer.Context,
    to: Annotated[
        Path,
        typer.Option("--to", help="Directory for per-region CSV and JSON reports."),
    ],
    region_id: Annotated[
        list[int] | None,
        typer.Option("--region-id", help="Region ID; repeat to select multiple."),
    ] = None,
    period: Annotated[
        int,
        typer.Option("--period", min=1, help="Number of calendar days per summary."),
    ] = 10,
    start_date: Annotated[
        str | None,
        typer.Option(
            "--start-date",
            help=(
                "Newest date in each window, inclusive, in YYYY-MM-DD format. "
                "The period counts backward from this date."
            ),
        ),
    ] = None,
    hubs: Annotated[
        bool,
        typer.Option("--hubs", help="Append the configured market-hub regions."),
    ] = False,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace existing report files.")
    ] = False,
    quiet: Annotated[
        bool,
        typer.Option("--quiet", help="Suppress progress, not warnings or errors."),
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
    """Summarize stored regional market history over a date window."""
    validate_static_source_options(
        argus_static=argus_static, legacy_static=legacy_static
    )
    if not region_id and not hubs:
        raise typer.BadParameter("Select at least one --region-id or use --hubs.")
    if start_date is not None:
        try:
            if date.fromisoformat(start_date).isoformat() != start_date:
                raise ValueError("Use YYYY-MM-DD.")
        except ValueError as error:
            raise typer.BadParameter(
                f"Invalid --start-date {start_date!r}; use YYYY-MM-DD.",
                param_hint="--start-date",
            ) from error
        today = Instant.now().format_iso()[:10]
        if start_date > today:
            raise typer.BadParameter(
                "--start-date cannot be in the future.", param_hint="--start-date"
            )

    settings = get_eve_argus_settings_from_context(ctx)
    errors = Console(stderr=True)
    try:
        _generate_reports(
            settings=settings,
            destination=to,
            region_ids=region_id or [],
            period_days=period,
            start_date=start_date,
            hubs=hubs,
            overwrite=overwrite,
            messenger=Console(stderr=True, quiet=quiet),
            errors=errors,
            argus_static=argus_static,
        )
    except InvalidHistoryRegionError as error:
        raise typer.BadParameter(str(error), param_hint="--region-id") from error
    except (
        OSError,
        sqlite3.Error,
        SdeError,
        ValueError,
        LookupError,
        RuntimeError,
    ) as error:
        logger.error("History summary export failed: %s", error)
        errors.print(f"Error: {error}", markup=False, soft_wrap=True)
        raise typer.Exit(code=1) from error


def _output_stems(
    *,
    destination: Path,
    reports: tuple[HistorySummaryReport, ...],
    generated_at: Instant,
    overwrite: bool,
) -> dict[int, Path]:
    """Build and preflight output paths for every selected region."""
    generated_timestamp = file_safe_string(generated_at.format_iso())
    paths: set[Path] = set()
    stems: dict[int, Path] = {}
    for report in reports:
        region_name = file_safe_string(report.region_name)
        start_label = report.start_date or "latest"
        stem = destination / (
            f"history-summary-{region_name}-{report.period_days}d-"
            f"{start_label}-{generated_timestamp}"
        )
        if not region_name or not generated_timestamp:
            raise ValueError(
                f"Empty sanitized filename component for region {report.region_name}."
            )
        stems[report.region_id] = stem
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


def _warn_stale_rows(
    reports: tuple[HistorySummaryReport, ...], errors: Console
) -> None:
    """Keep per-type stale-history warnings visible even when progress is quiet."""
    for report in reports:
        stale_types = [
            f"{row.type_name} ({row.type_id})"
            for row in report.records
            if row.is_stale is True
        ]
        if stale_types:
            errors.print(
                f"Warning: stored market history is expired for {report.region_name}: "
                f"{', '.join(stale_types)}.",
                markup=False,
                soft_wrap=True,
            )


def _generate_reports(
    *,
    settings: EveArgusSettings,
    destination: Path,
    region_ids: list[int],
    period_days: int,
    start_date: str | None,
    hubs: bool,
    overwrite: bool,
    messenger: Console,
    errors: Console,
    argus_static: bool = False,
) -> None:
    """Collect and render every selected region before writing any report files."""
    if destination.exists() and not destination.is_dir():
        raise ValueError(f"Report destination is not a directory: {destination}")
    generated_at = Instant.now()
    outputs: dict[Path, str] = {}
    selected_ids = list(region_ids)
    if hubs:
        selected_ids.extend(hub.region_id for hub in MARKET_HUBS)

    def report_progress(event: HistorySummaryEvent) -> None:
        if event.kind == "starting":
            messenger.print(
                f"Summarizing market history for {event.region_name} ({event.region_id})...",
                markup=False,
            )
        else:
            errors.print(
                f"Warning: no stored market history for {event.region_name} "
                f"({event.region_id}). Fetch source data with "
                f"'eve-argus fetch market-history --region-id {event.region_id} "
                "--market-types'.",
                markup=False,
                soft_wrap=True,
            )

    reports = collect_history_summaries(
        settings,
        region_ids=selected_ids,
        period_days=period_days,
        start_date=start_date,
        generated_at=generated_at,
        on_event=report_progress,
        argus_static=argus_static,
    )
    _warn_stale_rows(reports, errors)
    stems = _output_stems(
        destination=destination,
        reports=reports,
        generated_at=generated_at,
        overwrite=overwrite,
    )
    for report in reports:
        stem = stems[report.region_id]
        outputs[stem.with_name(stem.name + ".csv")] = render_history_summary_csv(report)
        outputs[stem.with_name(stem.name + ".json")] = render_history_summary_json(
            report
        )

    destination.mkdir(parents=True, exist_ok=True)
    for path, content in outputs.items():
        with path.open(
            "w" if overwrite else "x", encoding="utf-8", newline=""
        ) as stream:
            stream.write(content)
        messenger.print(f"Wrote {path}", markup=False)
