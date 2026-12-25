"""Generate corporation industry job reports from the latest stored snapshot."""

import asyncio
import logging
import sqlite3
from pathlib import Path
from typing import Annotated

import typer
from jinja2 import TemplateError
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console

from pfmsoft.eve_argus.application.corporation_jobs import (
    collect_prepared_corporation_jobs,
    prepare_corporation_jobs,
)
from pfmsoft.eve_argus.cli.helpers import (
    LegacyStaticOption,
    get_eve_argus_settings_from_context,
    validate_static_source_options,
)
from pfmsoft.eve_argus.dynamic.models import CorporationIndustryJobsResponse
from pfmsoft.eve_argus.eve_argus import EveArgusResources
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.reports.corp_industry_jobs_render import (
    render_corporation_jobs_csv,
    render_corporation_jobs_json,
    render_corporation_jobs_markdown,
)
from pfmsoft.eve_argus.settings import EveArgusSettings

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)


@app.command(name="corporation-jobs")
def corporation_jobs(
    ctx: typer.Context,
    to: Annotated[
        Path,
        typer.Option("--to", help="Directory for the JSON, CSV, and Markdown reports."),
    ],
    corporation_id: Annotated[
        int | None,
        typer.Option(
            "--corporation-id",
            min=1,
            help="Corporation ID, or the configured default when omitted.",
        ),
    ] = None,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace existing report files.")
    ] = False,
    quiet: Annotated[
        bool,
        typer.Option("--quiet", help="Suppress progress, but not errors or warnings."),
    ] = False,
    argus_static: Annotated[
        bool,
        typer.Option(
            "--argus-static",
            help="Read the active Argus generation; never fall back to Eve-SD.",
        ),
    ] = False,
    legacy_static: LegacyStaticOption = False,
) -> None:
    """Report stored corporation jobs without refreshing the source snapshot."""
    validate_static_source_options(
        argus_static=argus_static, legacy_static=legacy_static
    )
    settings = get_eve_argus_settings_from_context(ctx)
    resolved_id = settings.corporation_id if corporation_id is None else corporation_id
    if resolved_id is None or resolved_id <= 0:
        raise typer.BadParameter(
            "Provide --corporation-id or configure default_ids.corporation_id."
        )
    messenger = Console(stderr=True, quiet=quiet)
    warnings = Console(stderr=True)
    try:
        asyncio.run(
            _generate_reports(
                settings=settings,
                corporation_id=resolved_id,
                destination=to,
                overwrite=overwrite,
                messenger=messenger,
                warnings=warnings,
                argus_static=argus_static,
            )
        )
    except (
        OSError,
        sqlite3.Error,
        SdeError,
        ValueError,
        LookupError,
        RuntimeError,
        TemplateError,
    ) as error:
        logger.error("Corporation jobs report failed: %s", error)
        warnings.print(f"Error: {error}", markup=False)
        raise typer.Exit(code=1) from error


async def _generate_reports(
    *,
    settings: EveArgusSettings,
    corporation_id: int,
    destination: Path,
    overwrite: bool,
    messenger: Console,
    warnings: Console,
    argus_static: bool,
) -> None:
    """Load the latest scoped snapshot, collect once, and write all three formats."""
    if destination.exists() and not destination.is_dir():
        raise ValueError(f"Report destination is not a directory: {destination}")
    paths: list[Path] = []

    def preflight(latest: CorporationIndustryJobsResponse) -> None:
        stem = (
            f"corporation-jobs-{corporation_id}-{file_safe_string(latest.received_at)}"
        )
        paths.extend(
            destination / f"{stem}.{extension}" for extension in ("json", "csv", "md")
        )
        for path in paths:
            if path.exists() and (not overwrite or not path.is_file()):
                raise ValueError(
                    f"Report path already exists: {path}. "
                    "Use --overwrite to replace existing files."
                )
        messenger.print(
            f"Reading corporation {corporation_id} snapshot received {latest.received_at}..."
        )

    prepared = prepare_corporation_jobs(
        settings,
        corporation_id=corporation_id,
        on_selected=preflight,
        argus_static=argus_static,
    )
    async with EveArgusResources(settings) as resources:
        report = await collect_prepared_corporation_jobs(
            prepared, esi_link=resources.esi_link
        )
    if report.is_stale:
        warnings.print(
            "Warning: the stored jobs snapshot has expired; it was not refreshed."
        )
    outputs = (
        render_corporation_jobs_json(report),
        render_corporation_jobs_csv(report),
        render_corporation_jobs_markdown(report),
    )
    destination.mkdir(parents=True, exist_ok=True)
    for path, content in zip(paths, outputs, strict=True):
        with path.open(
            "w" if overwrite else "x", encoding="utf-8", newline=""
        ) as stream:
            stream.write(content)
    for path in paths:
        messenger.print(f"Wrote {path}", markup=False)
