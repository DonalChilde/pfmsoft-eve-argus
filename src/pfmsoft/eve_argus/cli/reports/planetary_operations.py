"""Generate the standalone planetary operations HTML report."""

import logging
import sqlite3
from pathlib import Path
from typing import Annotated

import typer
from jinja2 import TemplateError
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console

from pfmsoft.eve_argus.application.planetary_operations import (
    collect_planetary_operations,
)
from pfmsoft.eve_argus.cli.helpers import (
    LegacyStaticOption,
    get_eve_argus_settings_from_context,
    validate_static_source_options,
)
from pfmsoft.eve_argus.reports.pi_operations import render_pi_operations

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)


@app.command(name="planetary-operations")
def planetary_operations(
    ctx: typer.Context,
    to: Annotated[
        Path, typer.Option("--to", help="Path for the standalone HTML file.")
    ],
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace the existing file.")
    ] = False,
    quiet: Annotated[
        bool, typer.Option("--quiet", help="Suppress progress, not warnings or errors.")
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
    """Generate an offline PI operations report without refreshing market data."""
    validate_static_source_options(
        argus_static=argus_static, legacy_static=legacy_static
    )
    errors = Console(stderr=True)
    messenger = Console(stderr=True, quiet=quiet)
    try:
        if to.is_symlink() or to.exists() and (not to.is_file() or not overwrite):
            raise ValueError(
                f"Output path exists or is unsafe: {to}. Use --overwrite for regular files."
            )
        if to.suffix.lower() != ".html":
            raise ValueError("The output path must end in .html.")
        for parent in to.parents:
            if parent.exists() and not parent.is_dir():
                raise ValueError(f"Output parent is not a directory: {parent}")
        messenger.print(
            "Reading stored Jita and The Forge market data...", markup=False
        )
        report = collect_planetary_operations(
            get_eve_argus_settings_from_context(ctx), argus_static=argus_static
        )
        if report.jita.is_stale:
            errors.print(
                f"Warning: The Forge order snapshot received {report.jita.received_at} is stale.",
                markup=False,
            )
        history = report.history
        if not any(row.average_price is not None for row in history.records):
            errors.print(
                "Warning: No priced The Forge history is available for PI materials. "
                f"Fetch source history with 'eve-argus fetch market-history --region-id {history.region_id} --market-types'.",
                markup=False,
            )
        if any(row.is_stale for row in history.records):
            errors.print(
                "Warning: Some The Forge market history is stale.", markup=False
            )
        output = render_pi_operations(report)
        to.parent.mkdir(parents=True, exist_ok=True)
        with to.open("w" if overwrite else "x", encoding="utf-8", newline="") as stream:
            stream.write(output)
    except (
        OSError,
        sqlite3.Error,
        SdeError,
        ValueError,
        LookupError,
        RuntimeError,
        TemplateError,
    ) as error:
        logger.error("PI operations generation failed: %s", error)
        errors.print(f"Error: {error}", markup=False, soft_wrap=True)
        raise typer.Exit(code=1) from error
    messenger.print(f"Open {to.resolve()}", markup=False)
