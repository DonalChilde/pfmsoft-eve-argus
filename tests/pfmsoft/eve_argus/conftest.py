"""Shared fixtures for application and report tests."""

import subprocess
import sys
from collections.abc import Callable

import pytest


@pytest.fixture
def run_without_legacy_static() -> Callable[..., None]:
    """Run isolated Python code with legacy static imports prohibited."""

    def run(script: str, *args: str) -> None:
        guard = """
import builtins
import sys

original_import = builtins.__import__

def guarded_import(name, *args, **kwargs):
    if name.startswith("pfmsoft.eve_argus.eve_sde_msgspec") or name in (
        "pfmsoft.eve_argus.static.snapshot",
        "pfmsoft.eve_argus.static.derived_market_groups",
        "pfmsoft.eve_argus.static.market_group_cache",
    ):
        raise ImportError(f"Unexpected legacy dependency: {name}")
    return original_import(name, *args, **kwargs)

builtins.__import__ = guarded_import
"""
        result = subprocess.run(
            [sys.executable, "-c", guard + script, *args],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr

    return run
