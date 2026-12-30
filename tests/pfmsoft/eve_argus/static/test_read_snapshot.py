"""Read-only query tests independent of the unfinished publication workflow."""

import hashlib
import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from pfmsoft.eve_argus.settings import EveArgusSettings, get_settings
from pfmsoft.eve_argus.static.database import create_database, open_database
from pfmsoft.eve_argus.static.metadata import supported_schemas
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
        for dataset, schema in supported_schemas().items():
            serialized = json.dumps(schema, sort_keys=True, allow_nan=False)
            connection.execute(
                "INSERT INTO dataset_schemas VALUES (?, ?, ?)",
                (dataset, serialized, hashlib.sha256(serialized.encode()).hexdigest()),
            )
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
        assert tuple(snapshot.types()) == (34,)
        assert tuple(snapshot.types(published=None)) == (34, 35, 36)
        assert tuple(snapshot.types(published=False)) == (35,)
        assert snapshot.published_type_ids() == {34}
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


def test_market_type_ids_filters_by_publication(settings: EveArgusSettings) -> None:
    """Select only grouped types and default to the published ones."""
    release = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(release, read_only=False) as connection:
        connection.executemany(
            "INSERT INTO types (type_id, group_id, published, market_group_id, "
            "description_present) VALUES (?, 1, ?, 10, 0)",
            [(38, False), (37, None)],
        )
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.market_type_ids() == {34}
        assert snapshot.market_type_ids(published=False) == {38}
        assert snapshot.market_type_ids(published=None) == {34, 37, 38}
        with pytest.raises(ValueError, match="published"):
            snapshot.market_type_ids(published=1)  # ty: ignore[invalid-argument-type]
    with pytest.raises(RuntimeError, match="closed"):
        snapshot.market_type_ids()


def test_type_names_selects_ids_publication_and_language(
    settings: EveArgusSettings,
) -> None:
    """Return names only for requested types that pass the publication filter."""
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.type_names() == {34: "34 en"}
        assert snapshot.type_names(published=None) == {
            34: "34 en",
            35: "35 en",
            36: "36 en",
        }
        assert snapshot.type_names({35, 999}, published=False, language="de") == {
            35: "35 de"
        }
        assert snapshot.type_names({35, 36}) == {}
        assert snapshot.type_names(set(), published=None) == {}
        with pytest.raises(ValueError, match="published"):
            snapshot.type_names(published=1)  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize("query", ["groups", "categories"])
def test_group_and_category_publication_filters(
    settings: EveArgusSettings, query: str
) -> None:
    """Keep only published records unless another filter is requested."""
    release = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(release, read_only=False) as connection:
        connection.execute("INSERT INTO categories VALUES (2, NULL, 0)")
        connection.executemany(
            "INSERT INTO category_translations VALUES (?, 'en', 'Category')",
            [(1,), (2,)],
        )
        connection.executemany(
            "INSERT INTO groups (group_id, category_id, published) VALUES (?, 1, ?)",
            [(2, True), (3, False)],
        )
        connection.executemany(
            "INSERT INTO group_translations VALUES (?, 'en', 'Group')", [(2,), (3,)]
        )
    every, published, unpublished = {
        "groups": ((1, 2, 3), (2,), (3,)),
        "categories": ((1, 2), (1,), (2,)),
    }[query]
    with open_static_snapshot(settings) as snapshot:
        read = getattr(snapshot, query)
        assert tuple(read()) == published
        assert tuple(read(published=None)) == every
        assert tuple(read(published=False)) == unpublished
        with pytest.raises(ValueError, match="published"):
            read(published=1)


@pytest.mark.parametrize(
    ("attribute", "replacement"),
    [
        ("generation_id", "another-generation"),
        ("release_id", "another-release"),
        ("database", Path("another.sqlite")),
    ],
)
def test_snapshot_identity_cannot_change(
    settings: EveArgusSettings, attribute: str, replacement: str | Path
) -> None:
    """Keep record provenance tied to the opened generation and database."""
    with open_static_snapshot(settings) as snapshot:
        original = (snapshot.generation_id, snapshot.release_id, snapshot.database)
        with pytest.raises(AttributeError):
            setattr(snapshot, attribute, replacement)
        assert (
            snapshot.generation_id,
            snapshot.release_id,
            snapshot.database,
        ) == original
        assert snapshot.type(34).name == "34 en"
        assert snapshot.market_group_paths() == {10: ((10,), ("Root",))}
    with pytest.raises(RuntimeError, match="closed"):
        snapshot.type(34)


def test_batch_direct_market_group_memberships(settings: EveArgusSettings) -> None:
    """Return all groups with sorted, directly assigned published type IDs."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.executemany(
            "INSERT INTO market_groups VALUES (?, 10, 1, NULL, 0)", [(20,), (30,)]
        )
        connection.executemany(
            "INSERT INTO market_group_translations VALUES (?, 'en', ?, NULL)",
            [(20, "Child"), (30, "Empty")],
        )
        connection.execute(
            "UPDATE types SET market_group_id=10, published=1 WHERE type_id=35"
        )
        connection.execute(
            "UPDATE types SET market_group_id=20, published=NULL WHERE type_id=36"
        )
        connection.executemany(
            "INSERT INTO types (type_id, group_id, published, market_group_id, "
            "description_present) VALUES (?, 1, ?, ?, 0)",
            [(38, True, 20), (37, True, 20), (39, False, 20), (40, True, None)],
        )
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.market_group_memberships() == {
            10: {34, 35},
            20: {37, 38},
            30: set(),
        }
        assert snapshot.market_group_type_ids(10, descendants=False) == {34, 35}
    with pytest.raises(RuntimeError, match="closed"):
        snapshot.market_group_memberships()


def test_batch_market_memberships_reject_missing_translation(
    settings: EveArgusSettings,
) -> None:
    """Do not omit a group with an invalid default-language translation."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute("DELETE FROM market_group_translations WHERE language='en'")
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="translation"):
            snapshot.market_group_memberships()


def test_batch_market_memberships_use_language_override(
    settings: EveArgusSettings,
) -> None:
    """Validate the selected language instead of the captured default."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute("DELETE FROM market_group_translations WHERE language='en'")
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.market_group_memberships(language="de") == {10: {34}}
        with pytest.raises(ValueError, match="translation"):
            snapshot.market_group_memberships()
        with pytest.raises(ValueError, match="language"):
            snapshot.market_group_memberships(language="invalid")  # ty: ignore[invalid-argument-type]


def test_batch_market_memberships_reject_missing_group(
    settings: EveArgusSettings,
) -> None:
    """Report a corrupt published type reference rather than dropping it."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE types SET market_group_id=999 WHERE type_id=34")
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="34.*999"):
            snapshot.market_group_memberships()


def test_static_path_reads_do_not_import_legacy_models(
    settings: EveArgusSettings,
) -> None:
    """Import and query the static API without loading the legacy adapter."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute("INSERT INTO market_groups VALUES (20, 10, 0, NULL, 0)")
        connection.execute(
            "INSERT INTO market_group_translations VALUES (20, 'en', 'Child', NULL)"
        )
        connection.executemany(
            "INSERT INTO market_group_paths VALUES (20, ?, ?)", [(0, 10), (1, 20)]
        )
    script = """
import builtins
import sys
from typing import get_type_hints

original_import = builtins.__import__

def guarded_import(name, *args, **kwargs):
    if name.startswith("pfmsoft.eve_argus.eve_sde_msgspec") or (
        name == "pfmsoft.eve_argus.static.derived_market_groups"
    ):
        raise ImportError(f"Unexpected legacy dependency: {name}")
    return original_import(name, *args, **kwargs)

builtins.__import__ = guarded_import
from pathlib import Path
from pfmsoft.eve_argus.settings import get_settings
from pfmsoft.eve_argus.static import open_static_snapshot
from pfmsoft.eve_argus.static.market_paths import resolve_market_path

assert get_type_hints(resolve_market_path)["type_id"] is int
with open_static_snapshot(get_settings(Path(sys.argv[1]))) as snapshot:
    assert snapshot.resolve_type_market_path(34) == ((10,), ("Root",))
    all_groups = snapshot.market_group_paths()
    selected_groups = snapshot.market_group_paths(group_ids={10})
    assert resolve_market_path(type_id=34, types=snapshot.types(), market_groups=all_groups) == (
        10, "Root", (10,), ("Root",)
    )
    assert set(all_groups) == {10, 20}
    assert set(selected_groups) == {10}
    assert all_groups[10] == ((10,), ("Root",))
    assert all_groups[20] == ((10, 20), ("Root", "Child"))
    assert snapshot.market_group_paths(group_ids=set()) == {}
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(settings.application_directory)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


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


def test_batch_market_paths_support_selection_and_language(
    settings: EveArgusSettings,
) -> None:
    """Return all or selected localized paths and reject unknown groups."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute("INSERT INTO market_groups VALUES (20, 10, 0, NULL, 0)")
        connection.executemany(
            "INSERT INTO market_group_translations VALUES (20, ?, ?, NULL)",
            [("en", "Child"), ("de", "Kind")],
        )
        connection.executemany(
            "INSERT INTO market_group_paths VALUES (20, ?, ?)", [(0, 10), (1, 20)]
        )
    with open_static_snapshot(replace(settings, language="de")) as snapshot:
        assert snapshot.market_group_paths() == {
            10: ((10,), ("Wurzel",)),
            20: ((10, 20), ("Wurzel", "Kind")),
        }
        assert snapshot.market_group_paths(group_ids={20}, language="en") == {
            20: ((10, 20), ("Root", "Child"))
        }
        assert snapshot.market_group_paths(group_ids=set()) == {}
        with pytest.raises(LookupError, match="999"):
            snapshot.market_group_paths(group_ids={10, 999})
        with pytest.raises(ValueError, match="language"):
            snapshot.market_group_paths(language="invalid")  # ty: ignore[invalid-argument-type]
    with pytest.raises(RuntimeError, match="closed"):
        snapshot.market_group_paths()


def test_batch_market_paths_skip_unselected_missing_translation(
    settings: EveArgusSettings,
) -> None:
    """Only selected groups and their ancestors need their translations."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute("INSERT INTO market_groups VALUES (20, NULL, 0, NULL, 0)")
        connection.execute("INSERT INTO market_group_paths VALUES (20, 0, 20)")
    with open_static_snapshot(settings) as snapshot:
        assert snapshot.market_group_paths(group_ids={10}) == {10: ((10,), ("Root",))}
        with pytest.raises(ValueError, match="translation"):
            snapshot.market_group_paths()


def test_batch_market_paths_reject_missing_group_description(
    settings: EveArgusSettings,
) -> None:
    """Selected groups keep the same description checks as individual reads."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with open_database(database, read_only=False) as connection:
        connection.execute(
            "UPDATE market_groups SET description_present=1 WHERE market_group_id=10"
        )
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="description translation"):
            snapshot.market_group_paths(group_ids={10})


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
        assert snapshot.market_group_paths() == {}
        assert snapshot.market_group_memberships() == {}
        assert snapshot.published_type_ids() == set()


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


@pytest.mark.parametrize("operation", ["path", "descendants", "paths"])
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
            elif operation == "descendants":
                snapshot.market_group_type_ids(10, descendants=True)
            else:
                snapshot.market_group_paths(group_ids={10})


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
        with pytest.raises(ValueError, match="translation"):
            snapshot.market_group_paths(group_ids={20})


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
                snapshot.groups(published=None)


def test_version_one_requires_import_when_datasets_are_missing(
    settings: EveArgusSettings,
) -> None:
    """Keep the old release unchanged and require a complete supported import."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE group_translations; DROP TABLE groups;"
            "DROP TABLE category_translations; DROP TABLE categories;"
            "DROP TABLE meta_group_translations; DROP TABLE meta_groups;"
            "DELETE FROM dataset_schemas WHERE dataset NOT IN ('marketGroups', 'types');"
            "UPDATE release_metadata SET model_version=1; PRAGMA user_version=1;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="missing=.*import"):
            snapshot.type(34)
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_version_two_requires_import_when_maps_are_missing(
    settings: EveArgusSettings,
) -> None:
    """Require a compatible import even for a query against an older dataset."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE solar_system_translations; DROP TABLE solar_systems;"
            "DROP TABLE region_translations; DROP TABLE regions;"
            "DELETE FROM dataset_schemas WHERE dataset NOT IN "
            "('marketGroups', 'types', 'groups', 'categories', 'metaGroups');"
            "UPDATE release_metadata SET model_version=2; PRAGMA user_version=2;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="missing=.*import"):
            snapshot.groups()
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_version_three_requires_import_when_activities_are_missing(
    settings: EveArgusSettings,
) -> None:
    """Keep the retained generation immutable and require a complete import."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE industry_activities;"
            "DELETE FROM dataset_schemas WHERE dataset IN "
            "('industryActivities', 'typeMaterials', 'blueprints');"
            "UPDATE release_metadata SET model_version=3; PRAGMA user_version=3;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="missing=.*industryActivities.*import"):
            snapshot.industry_activities()
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_version_four_requires_import_when_type_materials_are_missing(
    settings: EveArgusSettings,
) -> None:
    """Keep the retained generation immutable and require a complete import."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE type_material_fixed; DROP TABLE type_material_randomized;"
            "DROP TABLE type_materials;"
            "DELETE FROM dataset_schemas WHERE dataset IN ('typeMaterials', 'blueprints');"
            "UPDATE release_metadata SET model_version=4; PRAGMA user_version=4;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="missing=.*typeMaterials.*import"):
            snapshot.type_materials()
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_version_five_requires_import_when_blueprints_are_missing(
    settings: EveArgusSettings,
) -> None:
    """Keep the retained generation immutable and require a complete import."""
    database = StaticSettings.from_application(settings).releases / "fixture.sqlite"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "DROP TABLE blueprint_materials; DROP TABLE blueprint_products;"
            "DROP TABLE blueprint_skills; DROP TABLE blueprint_activities;"
            "DROP TABLE blueprints;"
            "DELETE FROM dataset_schemas WHERE dataset='blueprints';"
            "UPDATE release_metadata SET model_version=5; PRAGMA user_version=5;"
        )
    before = hashlib.sha256(database.read_bytes()).digest()
    with open_static_snapshot(settings) as snapshot:
        with pytest.raises(ValueError, match="missing=.*blueprints.*import"):
            snapshot.blueprints()
    assert hashlib.sha256(database.read_bytes()).digest() == before
