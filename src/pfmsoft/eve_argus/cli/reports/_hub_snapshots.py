"""Shared CLI inputs for reports that use every configured market hub's orders."""

from decimal import Decimal

import typer


def percent_option(help_text: str) -> typer.models.OptionInfo:
    """Build a 0-100 percent option."""
    return typer.Option(min=0, max=100, help=help_text)


def option_decimal(value: float) -> Decimal:
    """Convert a CLI float without binary-float artifacts or a trailing `.0`."""
    return Decimal(int(value)) if value.is_integer() else Decimal(str(value))
