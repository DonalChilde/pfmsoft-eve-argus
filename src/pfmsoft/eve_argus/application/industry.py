"""Collect industry production estimates from stored snapshots."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pfmsoft.eve_argus.application._industry_inputs import read_inputs
from pfmsoft.eve_argus.helpers.timing import log_timing_block
from pfmsoft.eve_argus.pi.industry import DEFAULT_FACTORY_TAX
from pfmsoft.eve_argus.reports.industry import (
    DEFAULT_BROKER_FEE_RATE,
    DEFAULT_BUILD_CUTOFF,
    DEFAULT_SALES_TAX_RATE,
    DEFAULT_TRANSPORTATION_FACTOR,
    Report,
    build_report,
)
from pfmsoft.eve_argus.settings import EveArgusSettings

logger = logging.getLogger(__name__)


@dataclass(slots=True, kw_only=True, frozen=True)
class IndustryOptions:
    """Selection and calculation options; rates and cutoff are fractions.

    Explicit product IDs require the default sample selection. Other selection
    modes choose owned or hypothetical unowned blueprint products.
    """

    product_ids: tuple[int, ...] = ()
    selection: Literal["sample", "owned", "not-owned"] = "sample"
    me: int = 10
    te: int = 20
    history_stale_days: int = 7
    sales_tax_rate: Decimal = DEFAULT_SALES_TAX_RATE
    broker_fee_rate: Decimal = DEFAULT_BROKER_FEE_RATE
    transportation_factor: Decimal = DEFAULT_TRANSPORTATION_FACTOR
    build_cutoff: Decimal = DEFAULT_BUILD_CUTOFF
    build_pi: bool = False
    pi_p1_p2_tax: Decimal = DEFAULT_FACTORY_TAX
    pi_p2_p4_tax: Decimal = DEFAULT_FACTORY_TAX


@dataclass(slots=True, kw_only=True, frozen=True)
class IndustryReading:
    """Stored inputs are about to be read."""


@dataclass(slots=True, kw_only=True, frozen=True)
class IndustryCalculating:
    """Production estimates are about to be calculated."""


type IndustryEvent = IndustryReading | IndustryCalculating


def collect_industry_report(
    settings: EveArgusSettings,
    *,
    corporation_id: int,
    system_id: int,
    options: IndustryOptions,
    generated_at: datetime | None = None,
    on_event: Callable[[IndustryEvent], None] | None = None,
    argus_static: bool = False,
) -> Report:
    """Collect a structured report without fetching data or writing files.

    Input collection owns and closes its release-pinned snapshot and database
    connections before estimates are calculated. Events are synchronous;
    callback errors propagate. Returned report data includes warnings and source
    freshness metadata. The Argus path does not use the legacy lifecycle lock
    or fall back to Eve-SD.

    Raises:
        ValueError: If selection, rates, stored inputs, or report data are invalid.
    """
    timestamp = generated_at if generated_at is not None else datetime.now(UTC)
    if on_event is not None:
        on_event(IndustryReading())
    with log_timing_block(
        logger=logger, label="industry.read_inputs", level=logging.INFO
    ):
        data, selected = read_inputs(
            settings,
            corporation_id=corporation_id,
            system_id=system_id,
            generated_at=timestamp,
            product_ids=options.product_ids,
            selection=options.selection,
            me=options.me,
            te=options.te,
            history_stale_days=options.history_stale_days,
            build_pi=options.build_pi,
            argus_static=argus_static,
        )
    if on_event is not None:
        on_event(IndustryCalculating())
    with log_timing_block(
        logger=logger, label="industry.build_report", level=logging.INFO
    ):
        return build_report(
            data,
            product_ids=selected,
            sales_tax_rate=options.sales_tax_rate,
            broker_fee_rate=options.broker_fee_rate,
            transportation_factor=options.transportation_factor,
            build_cutoff=options.build_cutoff,
            build_pi=options.build_pi,
            pi_p1_p2_tax=options.pi_p1_p2_tax,
            pi_p2_p4_tax=options.pi_p2_p4_tax,
            generated_at=timestamp,
        )
