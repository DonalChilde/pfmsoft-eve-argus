"""Tests for the Argus-owned static database foundations."""

import sqlite3
from copy import deepcopy
from pathlib import Path

import pytest

from pfmsoft.eve_argus.settings import get_settings
from pfmsoft.eve_argus.static.database import create_database, open_database
from pfmsoft.eve_argus.static.localization import prepare_translations
from pfmsoft.eve_argus.static.metadata import check_schemas, supported_schemas
from pfmsoft.eve_argus.static.settings import StaticSettings


def test_application_language_and_static_paths(tmp_path: Path) -> None:
    """Resolve the language and static layout without creating directories."""
    config = tmp_path / "config.toml"
    config.write_text('language = "de"\n', encoding="utf-8")
    settings = get_settings(tmp_path)
    static = StaticSettings.from_application(settings)
    assert settings.language == "de"
    assert static.catalog == tmp_path / "static" / "catalog.sqlite"
    assert not static.root.exists()
    config.write_text('language = "unknown"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        get_settings(tmp_path)


def test_localization_preserves_fallback_diagnostics() -> None:
    """Resolve all languages and distinguish English from undefined fallbacks."""
    values, fallbacks = prepare_translations(
        {"en": "Ships", "de": "Schiffe"},
        dataset="marketGroups",
        record_key="10",
        field="name",
    )
    assert values["de"] == "Schiffe"
    assert values["fr"] == "Ships"
    assert len(fallbacks) == 6
    assert all(item.outcome == "english" for item in fallbacks)
    values, fallbacks = prepare_translations(
        {}, dataset="types", record_key="34", field="name"
    )
    assert set(values.values()) == {"Undefined"}
    assert len(fallbacks) == 8
    assert all(item.outcome == "undefined" for item in fallbacks)


def test_schema_comparison_is_structural() -> None:
    """Compare official schemas, ignoring object order but detecting changes."""
    baseline = supported_schemas()
    reversed_schema = dict(reversed(tuple(baseline["types"].items())))
    candidate = {**baseline, "types": reversed_schema}
    assert check_schemas(candidate).compatible
    candidate["types"] = {**reversed_schema, "required": ["typeID"]}
    report = check_schemas(candidate)
    assert report.changed == ("types",)
    assert not report.compatible
    assert check_schemas({"types": baseline["types"]}).missing == (
        "marketGroups",
        "groups",
        "categories",
        "metaGroups",
        "mapRegions",
        "mapSolarSystems",
        "industryActivities",
        "typeMaterials",
        "blueprints",
    )


@pytest.mark.parametrize("nested", [False, True])
def test_schema_comparison_distinguishes_boolean_and_number(nested: bool) -> None:
    """Reject numeric values where the supported schema contains a Boolean."""
    candidate = supported_schemas()
    schema = candidate["types"]
    if nested:
        definitions = schema["$defs"]
        assert isinstance(definitions, dict)
        schema = definitions["Localized"]
        assert isinstance(schema, dict)
    schema["additionalProperties"] = 0
    assert check_schemas(candidate).changed == ("types",)


def test_schema_comparison_checks_values_inside_arrays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Distinguish Booleans from numbers inside nested schema arrays."""
    from pfmsoft.eve_argus.static import metadata

    baseline = supported_schemas()
    baseline["types"]["examples"] = [True, {"example": False}]
    candidate = deepcopy(baseline)
    candidate["types"]["examples"] = [1, {"example": 0}]
    monkeypatch.setattr(metadata, "supported_schemas", lambda: baseline)
    assert check_schemas(candidate).changed == ("types",)


def test_release_database_constraints_and_read_only(tmp_path: Path) -> None:
    """Create typed tables without overwriting and enforce read-only access."""
    path = tmp_path / "release.sqlite"
    create_database(path, kind="release")
    with open_database(path, read_only=False) as connection:
        connection.execute("INSERT INTO market_groups VALUES (10, NULL, 1, NULL, 0)")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO market_groups VALUES (11, 999, 1, NULL, 0)")
            connection.commit()
        connection.rollback()
    with open_database(path) as connection:
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("DELETE FROM market_groups")
    with pytest.raises(FileExistsError):
        create_database(path, kind="release")


def test_missing_database_read_does_not_create_file(tmp_path: Path) -> None:
    """Do not silently initialize a database during a read."""
    path = tmp_path / "missing.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        with open_database(path):
            pass
    assert not path.exists()


def test_release_versions_are_independent_of_catalog_version(tmp_path: Path) -> None:
    """Keep retained release versions readable without accepting newer catalogs."""
    release = tmp_path / "release.sqlite"
    catalog = tmp_path / "catalog.sqlite"
    create_database(release, kind="release")
    create_database(catalog, kind="catalog")
    with sqlite3.connect(release) as connection:
        connection.execute("PRAGMA user_version = 2")
    with open_database(release) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
    with sqlite3.connect(catalog) as connection:
        connection.execute("PRAGMA user_version = 3")
    with pytest.raises(ValueError, match="Unsupported static database schema"):
        with open_database(catalog):
            pass
