"""Generate production estimates from stored industry and market snapshots."""

import logging
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import typer
from jinja2 import TemplateError
from pfmsoft.eve_sd.errors import SdeError
from rich.console import Console

from pfmsoft.eve_argus.application.industry import (
    IndustryEvent,
    IndustryOptions,
    IndustryReading,
    collect_industry_report,
)
from pfmsoft.eve_argus.cli.helpers import (
    LegacyStaticOption,
    get_eve_argus_settings_from_context,
    validate_static_source_options,
)
from pfmsoft.eve_argus.helpers.file_safe_string import file_safe_string
from pfmsoft.eve_argus.reports.industry_render import write_reports

logger = logging.getLogger(__name__)
app = typer.Typer(no_args_is_help=True)


@app.command(name="industry")
def industry(
    ctx: typer.Context,
    to: Annotated[Path, typer.Option("--to", help="Parent directory for the report.")],
    system_id: Annotated[
        int, typer.Option("--system-id", min=1, help="Industry solar system ID.")
    ],
    corporation_id: Annotated[
        int | None,
        typer.Option(
            "--corporation-id", min=1, help="Corporation ID or configured default."
        ),
    ] = None,
    sales_tax: Annotated[
        float, typer.Option("--sales-tax", min=0, max=100, help="Sales tax percent.")
    ] = 3.6,
    broker_fee: Annotated[
        float, typer.Option("--broker-fee", min=0, max=100, help="Broker fee percent.")
    ] = 1.0,
    transportation: Annotated[
        float,
        typer.Option(
            "--transportation",
            min=0,
            help="Value-based transport factor per leg: 0.033 = 3.3%; 0 disables it.",
        ),
    ] = 0.033,
    build_cutoff: Annotated[
        float,
        typer.Option(
            "--build-cutoff",
            min=0,
            max=100,
            help="Minimum percent saving to build an input in the buy/build strategy.",
        ),
    ] = 8.0,
    build_pi: Annotated[
        bool, typer.Option("--build-pi", help="Allow steady-state PI factory supply.")
    ] = False,
    pi_p1_p2_tax: Annotated[
        float,
        typer.Option(
            "--pi-p1-p2-tax",
            min=0,
            max=100,
            help="Effective P1-to-P2 factory customs percent.",
        ),
    ] = 6.0,
    pi_p2_p4_tax: Annotated[
        float,
        typer.Option(
            "--pi-p2-p4-tax",
            min=0,
            max=100,
            help="Effective upper-tier factory customs percent.",
        ),
    ] = 6.0,
    owned: Annotated[
        bool, typer.Option("--owned", help="Select owned BPO products.")
    ] = False,
    not_owned: Annotated[
        bool,
        typer.Option("--not-owned", help="Select hypothetical unowned BPO products."),
    ] = False,
    sample: Annotated[
        bool, typer.Option("--sample", help="Select representative owned products.")
    ] = False,
    type_id: Annotated[
        list[int] | None, typer.Option("--type-id", help="Product type ID; repeat.")
    ] = None,
    me: Annotated[
        int, typer.Option("--me", min=0, max=10, help="Hypothetical BPO ME.")
    ] = 10,
    te: Annotated[
        int, typer.Option("--te", min=0, max=20, help="Hypothetical BPO TE.")
    ] = 20,
    history_stale: Annotated[
        int,
        typer.Option(
            "--history-stale", min=0, help="History receipt age threshold in days."
        ),
    ] = 7,
    markdown: Annotated[
        bool,
        typer.Option(
            "--markdown", help="Also generate Markdown pages (slower); CSV/HTML always."
        ),
    ] = False,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace existing report files.")
    ] = False,
    quiet: Annotated[
        bool, typer.Option("--quiet", help="Suppress progress, not warnings or errors.")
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
    """Estimate BPC-based production and sale outcomes without fetching data."""
    validate_static_source_options(
        argus_static=argus_static, legacy_static=legacy_static
    )
    if sum((owned, not_owned, sample, bool(type_id))) > 1:
        raise typer.BadParameter(
            "Choose only one of --owned, --not-owned, --sample, or --type-id."
        )
    if any(value <= 0 for value in type_id or ()):
        raise typer.BadParameter(
            "Product type IDs must be positive.", param_hint="--type-id"
        )
    rates = (Decimal(str(sales_tax)), Decimal(str(broker_fee)))
    if any(not rate.is_finite() or not 0 <= rate <= 100 for rate in rates):
        raise typer.BadParameter(
            "Sale fee percentages must be finite and between 0 and 100."
        )
    transport_factor = Decimal(str(transportation))
    if not transport_factor.is_finite() or transport_factor < 0:
        raise typer.BadParameter(
            "Transportation factor must be finite and nonnegative.",
            param_hint="--transportation",
        )
    cutoff = Decimal(str(build_cutoff))
    if not cutoff.is_finite() or not 0 <= cutoff <= 100:
        raise typer.BadParameter(
            "Build cutoff must be finite and between 0 and 100 percent.",
            param_hint="--build-cutoff",
        )
    pi_rates = (Decimal(str(pi_p1_p2_tax)), Decimal(str(pi_p2_p4_tax)))
    if any(not rate.is_finite() or not 0 <= rate <= 100 for rate in pi_rates):
        raise typer.BadParameter(
            "PI customs percentages must be finite and between 0 and 100."
        )
    settings = get_eve_argus_settings_from_context(ctx)
    resolved_id = settings.corporation_id if corporation_id is None else corporation_id
    if resolved_id is None or resolved_id <= 0:
        raise typer.BadParameter(
            "Provide --corporation-id or configure default_ids.corporation_id."
        )
    errors = Console(stderr=True)
    messenger = Console(stderr=True, quiet=quiet)
    generated_at = datetime.now(UTC)
    timestamp = file_safe_string(generated_at.isoformat())
    destination = to / f"industry-{resolved_id}-{system_id}-{timestamp}"

    def report_progress(event: IndustryEvent) -> None:
        if isinstance(event, IndustryReading):
            messenger.print(
                "Reading stored industry and market snapshots...", markup=False
            )
        else:
            messenger.print("Calculating production estimates...", markup=False)

    try:
        report = collect_industry_report(
            settings,
            corporation_id=resolved_id,
            system_id=system_id,
            generated_at=generated_at,
            on_event=report_progress,
            argus_static=argus_static,
            options=IndustryOptions(
                product_ids=tuple(type_id or ()),
                selection="owned" if owned else "not-owned" if not_owned else "sample",
                me=me,
                te=te,
                history_stale_days=history_stale,
                sales_tax_rate=rates[0] / 100,
                broker_fee_rate=rates[1] / 100,
                transportation_factor=transport_factor,
                build_cutoff=cutoff / 100,
                build_pi=build_pi,
                pi_p1_p2_tax=pi_rates[0] / 100,
                pi_p2_p4_tax=pi_rates[1] / 100,
            ),
        )
        data = report.data
        for warning in data.warnings:
            errors.print(f"Warning: {warning}", markup=False)
        for source in data.sources:
            if source.freshness(now=generated_at) == "stale":
                errors.print(
                    f"Warning: stale source: {source.label}, {source.received_at}",
                    markup=False,
                )
        for plan in report.plans:
            for warning in plan.warnings:
                errors.print(
                    f"Warning [{data.items[plan.type_id].name} ({plan.type_id})/"
                    f"{plan.strategy}]: {warning}",
                    markup=False,
                )
        messenger.print("Rendering and writing report files...", markup=False)
        paths = write_reports(
            report, destination=destination, overwrite=overwrite, markdown=markdown
        )
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        TemplateError,
        SdeError,
        LookupError,
        RuntimeError,
    ) as error:
        logger.error("Industry report failed: %s", error)
        errors.print(f"Error: {error}", markup=False, soft_wrap=True)
        raise typer.Exit(code=1) from error
    messenger.print(
        f"Wrote {len(paths)} files to {destination.resolve()}", markup=False
    )
