"""Helpers for the CLI."""

import sys
from typing import Annotated, cast

import typer

from pfmsoft.eve_argus.settings import SETTINGS_KEY, EveArgusSettings

LegacyStaticOption = Annotated[
    bool,
    typer.Option(
        "--legacy-static",
        help="Use the legacy database instead of the default Argus database.",
    ),
]


def use_argus_static(*, argus_static: bool, legacy_static: bool) -> bool:
    """Select Argus by default and reject conflicting source choices."""
    if argus_static and legacy_static:
        raise typer.BadParameter(
            "--argus-static cannot be combined with --legacy-static."
        )
    return not legacy_static


def get_stdin() -> str:
    """Read piped or redirected stdin content until EOF.

    Returns:
        Full stdin content as a string.

    Raises:
        ValueError: If stdin is attached to an interactive terminal instead
            of a pipe or redirected input source.
    """
    if sys.stdin.isatty():
        raise ValueError("Error: provide a file path or pipe data via stdin.")
    return sys.stdin.read()


def get_eve_argus_settings_from_context(ctx: typer.Context) -> EveArgusSettings:
    """Retrieve the Eve Argus settings from the Typer context.

    Args:
        ctx: The Typer context object.

    Returns:
        The Eve Argus settings.
    """
    settings = cast(EveArgusSettings, ctx.obj.get(SETTINGS_KEY))
    return settings
