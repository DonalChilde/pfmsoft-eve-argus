"""Read-only integrity checks for retained Argus static generations."""

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.database import open_database
from pfmsoft.eve_argus.static.derived_market_groups import market_group_id_paths
from pfmsoft.eve_argus.static.models import LANGUAGES
from pfmsoft.eve_argus.static.settings import StaticSettings, validate_tenant

_DATASETS_BY_VERSION = {
    1: ("marketGroups", "types"),
    2: ("groups", "categories", "metaGroups"),
    3: ("mapRegions", "mapSolarSystems"),
    4: ("industryActivities",),
    5: ("typeMaterials",),
    6: ("blueprints",),
}
_TRANSLATIONS = (
    (1, "market_groups", "market_group_translations", "market_group_id", True),
    (1, "types", "type_translations", "type_id", True),
    (2, "groups", "group_translations", "group_id", False),
    (2, "categories", "category_translations", "category_id", False),
    (2, "meta_groups", "meta_group_translations", "meta_group_id", True),
    (3, "regions", "region_translations", "region_id", True),
    (3, "solar_systems", "solar_system_translations", "solar_system_id", False),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerationValidation:
    """Verified generation identity and retained dataset schemas."""

    generation_id: str
    release_id: str
    model_version: int
    derivation_version: int
    datasets: tuple[str, ...]


def _validate_translations(connection: sqlite3.Connection, *, version: int) -> None:
    for minimum, table, translations, key, has_description in _TRANSLATIONS:
        if version < minimum:
            continue
        description_check = (
            " OR SUM(CASE WHEN t.description IS NOT NULL THEN 1 ELSE 0 END)"
            " != CASE WHEN p.description_present=1 THEN ? ELSE 0 END"
            if has_description
            else ""
        )
        parameters = (
            (len(LANGUAGES), len(LANGUAGES)) if has_description else (len(LANGUAGES),)
        )
        invalid = connection.execute(
            f"SELECT p.{key} FROM {table} p LEFT JOIN {translations} t "
            f"ON t.{key}=p.{key} GROUP BY p.{key} "
            f"HAVING COUNT(t.language) != ?{description_check} LIMIT 1",
            parameters,
        ).fetchone()
        if invalid is not None:
            raise ValueError(
                f"Incomplete static translations for {table} ID {invalid[0]}"
            )


def _validate_market_paths(connection: sqlite3.Connection) -> None:
    parents = {
        row["market_group_id"]: row["parent_group_id"]
        for row in connection.execute(
            "SELECT market_group_id, parent_group_id FROM market_groups"
        )
    }
    expected = market_group_id_paths(parents)
    actual: dict[int, list[tuple[int, int]]] = {}
    for row in connection.execute(
        "SELECT market_group_id, position, ancestor_group_id "
        "FROM market_group_paths ORDER BY market_group_id, position"
    ):
        actual.setdefault(row["market_group_id"], []).append(
            (row["position"], row["ancestor_group_id"])
        )
    for group_id, path in expected.items():
        if actual.get(group_id, []) != list(enumerate(path)):
            raise ValueError(f"Invalid derived market-group path for group {group_id}")


def _validate_schemas(
    connection: sqlite3.Connection, *, version: int
) -> tuple[str, ...]:
    required = tuple(
        dataset
        for minimum, datasets in _DATASETS_BY_VERSION.items()
        if minimum <= version
        for dataset in datasets
    )
    stored = {
        row["dataset"]: row
        for row in connection.execute(
            "SELECT dataset, schema_json, schema_hash FROM dataset_schemas"
        )
    }
    if set(stored) != set(required):
        raise ValueError("Static dataset schemas do not match the model version")
    for dataset, row in stored.items():
        try:
            schema = json.loads(row["schema_json"])
        except (TypeError, ValueError) as error:
            raise ValueError(f"Invalid stored schema for {dataset}") from error
        if not isinstance(schema, dict):
            raise ValueError(f"Invalid stored schema for {dataset}")
        encoded = json.dumps(schema, sort_keys=True, allow_nan=False).encode()
        if hashlib.sha256(encoded).hexdigest() != row["schema_hash"]:
            raise ValueError(f"Static schema hash mismatch for {dataset}")
    return required


def validate_generation(
    settings: EveArgusSettings, *, generation_id: str
) -> GenerationValidation:
    """Validate a retained generation without changing files or activation.

    Check catalog identity, SQLite integrity and relationships, stored schemas,
    translations and derived market paths. This does not authenticate source data.
    """
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog) as catalog:
        row = catalog.execute(
            "SELECT * FROM releases WHERE generation_id=?", (generation_id,)
        ).fetchone()
    if row is None:
        raise LookupError(f"Unknown static generation: {generation_id}")
    validate_tenant(settings, tenant=row["tenant"])
    database = paths.releases / row["database_path"]
    with open_database(database) as connection:
        metadata = connection.execute("SELECT * FROM release_metadata").fetchone()
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if (
            metadata is None
            or metadata["release_id"] != row["release_id"]
            or metadata["build_number"] != row["build_number"]
            or metadata["tenant"] != row["tenant"]
            or metadata["source_content_hash"] != row["source_content_hash"]
            or metadata["model_version"] != version
            or metadata["derivation_version"] != 1
        ):
            raise ValueError(f"Static generation metadata mismatch: {database}")
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError(f"Static database integrity check failed: {database}")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError(
                f"Static database has unresolved record relationships: {database}"
            )
        datasets = _validate_schemas(connection, version=version)
        _validate_translations(connection, version=version)
        _validate_market_paths(connection)
        return GenerationValidation(
            generation_id=generation_id,
            release_id=metadata["release_id"],
            model_version=metadata["model_version"],
            derivation_version=metadata["derivation_version"],
            datasets=datasets,
        )
