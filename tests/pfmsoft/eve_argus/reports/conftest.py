"""Synthetic SDE fixtures for report integration tests."""

import json
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from pfmsoft.eve_sd import SdeDatabase

from pfmsoft.eve_argus.static.derived_market_groups import rebuild_market_groups
from pfmsoft.eve_argus.static.market_group_cache import open_market_group_cache

RELEASE = "20260101T000000Z"
Dataset = tuple[str, list[dict[str, object]]]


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


@pytest.fixture
def make_report_sde(tmp_path: Path) -> Callable[[Path, dict[str, Dataset]], Path]:
    """Create one synthetic release and its derived cache for report tests."""

    def create(dynamic_path: Path, datasets: dict[str, Dataset]) -> Path:
        source = tmp_path / RELEASE
        (source / "data").mkdir(parents=True)
        (source / "schemas").mkdir()
        tables: dict[str, object] = {}
        for dataset, (key, records) in datasets.items():
            tables[dataset] = {
                "version": RELEASE,
                "jsonl": {
                    "url": f"https://example.invalid/{dataset}.jsonl",
                    "recordSchemaUrl": f"https://example.invalid/{dataset}.schema.json",
                },
            }
            properties = {key: {"type": "integer"}}
            if dataset == "types":
                properties["published"] = {"type": "boolean"}
            (source / "schemas" / f"{dataset}.schema.json").write_text(
                json.dumps({"x-sde-key": key, "properties": properties})
            )
            (source / "data" / f"{dataset}.jsonl").write_text(
                "".join(json.dumps(record) + "\n" for record in records)
            )
        (source / f"{RELEASE}-manifest.json").write_text(
            json.dumps(
                {
                    "release": RELEASE,
                    "buildNumber": 1,
                    "releaseDate": "2026-01-01T00:00:00Z",
                    "tables": tables,
                }
            )
        )
        path = tmp_path / "eve_link" / "eve_sd" / "sde_db.sqlite"
        with (
            SdeDatabase.create(path, tenant="tranquility", source=source) as database,
            closing(sqlite3.connect(dynamic_path)) as connection,
            open_market_group_cache(dynamic_path.parent / "cache") as cache,
        ):
            rebuild_market_groups(database, connection, cache=cache)
        return path

    return create
