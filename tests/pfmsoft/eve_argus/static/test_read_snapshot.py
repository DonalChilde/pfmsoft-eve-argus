"""Read-only query tests independent of the unfinished publication workflow."""

import hashlib
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings
from pfmsoft.eve_argus.static.database import create_database, open_database
from pfmsoft.eve_argus.static.read_snapshot import open_static_snapshot
from pfmsoft.eve_argus.static.settings import StaticSettings


@pytest.fixture
def settings(tmp_path: Path) -> EveArgusSettings:
    """Prepare an isolated retained generation directly at the SQL boundary."""
    application = get_settings(tmp_path)
    paths = StaticSettings.from_application(application)
    create_database(paths.catalog, kind="catalog")
    release = paths.releases / "fixture.sqlite"
    create_database(release, kind="release")
    with open_database(release, read_only=False) as connection:
        connection.execute(
            "INSERT INTO release_metadata VALUES "
            "(1, 'source', 1, 'tranquility', 'hash', 'supported', 1, 6, 1, 'today')"
        )
        connection.execute("INSERT INTO market_groups VALUES (10, NULL, 1, NULL, 0)")
        connection.execute("INSERT INTO categories VALUES (1, NULL, 1)")
        connection.execute("INSERT INTO groups (group_id, category_id) VALUES (1, 1)")
        connection.execute("INSERT INTO group_translations VALUES (1, 'en', 'Group')")
        connection.executemany(
            "INSERT INTO types (type_id, group_id, published, market_group_id, "
            "description_present, volume) VALUES (?, 1, ?, ?, 0, 0.01)",
            [(34, True, 10), (35, False, None), (36, None, None)],
        )
        connection.executemany(
            "INSERT INTO type_translations VALUES (?, ?, ?, NULL)",
            [
                (identifier, language, f"{identifier} {language}")
                for identifier in (34, 35, 36)
                for language in ("en", "de")
            ],
        )
        connection.executemany(
            "INSERT INTO market_group_translations VALUES (10, ?, ?, NULL)",
            [("en", "Root"), ("de", "Wurzel")],
        )
        connection.execute("INSERT INTO market_group_paths VALUES (10, 0, 10)")
    with open_database(paths.catalog, read_only=False) as connection:
        connection.execute(
            "INSERT INTO releases VALUES "
            "('fixture', 'source', 1, 'tranquility', 'fixture.sqlite', 'hash', 'today')"
        )
        connection.execute("INSERT INTO active_release VALUES (1, 'fixture')")
    return application


def test_keyed_records_filters_and_missing_records(settings: EveArgusSettings) -> None:
    """Read complete records and preserve unknown publication flags."""
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.generation_id == "fixture"
        assert snapshot.release_id == "source"
        assert tuple(snapshot.types()) == (34, 35, 36)
        assert tuple(snapshot.types(published=True)) == (34,)
        assert tuple(snapshot.types(published=False)) == (35,)
        assert snapshot.published_type_ids() == (34,)
        assert snapshot.type(34).volume == 0.01
        assert snapshot.type(34).published is True
        assert snapshot.type(35).published is False
        assert snapshot.type(36).published is None
        assert snapshot.type(34).description is None
        assert tuple(snapshot.market_groups()) == (10,)
        assert snapshot.market_group(10).has_types is True
        with pytest.raises(LookupError, match="999"):
            snapshot.type(999)
        with pytest.raises(LookupError, match="999"):
            snapshot.market_group(999)
        with pytest.raises(ValueError, match="published"):
            snapshot.types(published=1)  # ty: ignore[invalid-argument-type]
    with pytest.raises(RuntimeError, match="closed"):
        snapshot.published_type_ids()
    with pytest.raises(RuntimeError, match="closed"):
        snapshot.types()


def test_captured_language_and_precomputed_paths(settings: EveArgusSettings) -> None:
    """Use the captured setting, allow overrides and resolve localized paths."""
    german = replace(settings, language="de")
    with open_static_snapshot(german) as snapshot:
        assert snapshot.type(34).name == "34 de"
        assert snapshot.type(34, language="en").name == "34 en"
        assert snapshot.market_group(10).name == "Wurzel"
        assert snapshot.resolve_type_market_path(34) == ((10,), ("Wurzel",))
        assert snapshot.resolve_type_market_path(35) is None
        with pytest.raises(ValueError, match="language"):
            snapshot.types(language="invalid")  # ty: ignore[invalid-argument-type]


def test_reads_never_initialize_storage(tmp_path: Path) -> None:
    """Missing storage raises explicitly without creating the static directory."""
    application = get_settings(tmp_path)
    with pytest.raises(FileNotFoundError):
        with open_static_snapshot(application):
            pass
    assert not StaticSettings.from_application(application).root.exists()


def test_no_active_release_and_empty_collections(settings: EveArgusSettings) -> None:
    """Distinguish missing activation from a valid empty dataset."""
    paths = StaticSettings.from_application(settings)
    with open_database(paths.catalog, read_only=False) as connection:
        connection.execute("DELETE FROM active_release")
    with pytest.raises(LookupError, match="active"):
        with open_static_snapshot(settings):
            pass
    with open_database(paths.catalog, read_only=False) as connection:
        connection.execute("INSERT INTO active_release VALUES (1, 'fixture')")
    with open_database(
        paths.releases / "fixture.sqlite", read_only=False
    ) as connection:
        connection.execute("DELETE FROM type_translations")
        connection.execute("DELETE FROM types")
        connection.execute("DELETE FROM market_group_paths")
        connection.execute("DELETE FROM market_group_translations")
        connection.execute("DELETE FROM market_groups")
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.types() == {}
        assert snapshot.market_groups() == {}
        assert snapshot.published_type_ids() == ()


def test_missing_derived_path_is_an_error(settings: EveArgusSettings) -> None:
    """Do not report corrupted derivations as an ungrouped type."""
    paths = StaticSettings.from_application(settings)
    with open_database(
        paths.releases / "fixture.sqlite", read_only=False
    ) as connection:
        connection.execute("DELETE FROM market_group_paths")
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="derived market.group path"):
            snapshot.resolve_type_market_path(34)


@pytest.mark.parametrize("operation", ["path", "descendants"])
def test_incomplete_derived_path_is_an_error(
    settings: EveArgusSettings, operation: str
) -> None:
    """Reject partial paths instead of returning incomplete names or membership."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute("INSERT INTO market_groups VALUES (20, 10, 1, NULL, 0)")
        connection.execute(
            "INSERT INTO market_group_translations VALUES (20, 'en', 'Child', NULL)"
        )
        connection.execute("INSERT INTO market_group_paths VALUES (20, 0, 20)")
        connection.execute("UPDATE types SET market_group_id=20 WHERE type_id=34")

    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="derived market.*20"):
            if operation == "path":
                snapshot.resolve_type_market_path(34)
            else:
                snapshot.market_group_type_ids(10, descendants=True)


def test_missing_path_translation_is_an_error(settings: EveArgusSettings) -> None:
    """A missing ancestor translation must not shorten a valid ID path."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute("INSERT INTO market_groups VALUES (20, 10, 1, NULL, 0)")
        connection.execute(
            "INSERT INTO market_group_translations VALUES (20, 'en', 'Child', NULL)"
        )
        connection.executemany(
            "INSERT INTO market_group_paths VALUES (20, ?, ?)", [(0, 10), (1, 20)]
        )
        connection.execute(
            "DELETE FROM market_group_translations WHERE market_group_id=10 AND language='en'"
        )

    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="translation"):
            snapshot.market_group_path(20)


@pytest.mark.parametrize("operation", ["type", "types"])
def test_missing_type_translation_is_not_hidden(
    settings: EveArgusSettings, operation: str
) -> None:
    """Do not treat an untranslated type as unknown or omit it from a collection."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute(
            "DELETE FROM type_translations WHERE type_id=34 AND language='de'"
        )
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="translation"):
            if operation == "type":
                snapshot.type(34, language="de")
            else:
                snapshot.types(language="de")
        assert tuple(snapshot.types(published=False, language="de")) == (35,)


def test_missing_description_translation_is_not_hidden(
    settings: EveArgusSettings,
) -> None:
    """Reject a missing localized description when the source field was present."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute("UPDATE types SET description_present=1 WHERE type_id=34")
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="description translation"):
            snapshot.type(34)


@pytest.mark.parametrize("operation", ["group", "groups", "inventory_groups"])
def test_missing_group_translation_is_not_hidden(
    settings: EveArgusSettings, operation: str
) -> None:
    """Do not omit untranslated market groups or inventory groups."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute("DELETE FROM market_group_translations WHERE language='en'")
        connection.execute("DELETE FROM group_translations WHERE language='en'")
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="translation"):
            if operation == "group":
                snapshot.market_group(10)
            elif operation == "groups":
                snapshot.market_groups()
            else:
                snapshot.groups()


def test_legacy_generation_remains_readable_without_new_tables(
    settings: EveArgusSettings,
) -> None:
    """Keep old releases unchanged while rejecting unavailable dataset queries."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE group_translations; DROP TABLE groups;"
            "DROP TABLE category_translations; DROP TABLE categories;"
            "DROP TABLE meta_group_translations; DROP TABLE meta_groups;"
            "UPDATE release_metadata SET model_version=1; PRAGMA user_version=1;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "34 en"
        for read in (snapshot.groups, snapshot.categories, snapshot.meta_groups):
            with pytest.raises(LookupError, match="unavailable in generation"):
                read()
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_version_two_generation_keeps_type_datasets_without_maps(
    settings: EveArgusSettings,
) -> None:
    """Allow retained format-2 reads without inventing map data."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE solar_system_translations; DROP TABLE solar_systems;"
            "DROP TABLE region_translations; DROP TABLE regions;"
            "UPDATE release_metadata SET model_version=2; PRAGMA user_version=2;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.groups()[1].name == "Group"
        assert snapshot.type(34).name == "34 en"
        for read in (snapshot.regions, snapshot.solar_systems):
            with pytest.raises(LookupError, match="unavailable in generation"):
                read()
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_version_three_generation_keeps_maps_without_industry_activities(
    settings: EveArgusSettings,
) -> None:
    """Keep retained format-3 generations immutable and report missing activity data."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE industry_activities;"
            "UPDATE release_metadata SET model_version=3; PRAGMA user_version=3;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type(34).name == "34 en"
        assert snapshot.regions() == {}
        with pytest.raises(LookupError, match="industryActivities.*unavailable"):
            snapshot.industry_activities()
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_version_four_generation_keeps_activities_without_type_materials(
    settings: EveArgusSettings,
) -> None:
    """Keep retained format-4 generations immutable and report missing materials."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE type_material_fixed; DROP TABLE type_material_randomized;"
            "DROP TABLE type_materials;"
            "UPDATE release_metadata SET model_version=4; PRAGMA user_version=4;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.industry_activities() == {}
        assert snapshot.type(34).name == "34 en"
        with pytest.raises(LookupError, match="typeMaterials.*unavailable"):
            snapshot.type_materials()
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_version_five_generation_keeps_materials_without_blueprints(
    settings: EveArgusSettings,
) -> None:
    """Keep retained format-5 generations immutable and report missing blueprints."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE blueprint_materials; DROP TABLE blueprint_products;"
            "DROP TABLE blueprint_skills; DROP TABLE blueprint_activities;"
            "DROP TABLE blueprints;"
            "UPDATE release_metadata SET model_version=5; PRAGMA user_version=5;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type_materials() == {}
        assert snapshot.type(34).name == "34 en"
        with pytest.raises(LookupError, match="blueprints.*unavailable"):
            snapshot.blueprints()
    assert hashlib.sha256(database.read_bytes()).digest() == before
