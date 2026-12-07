"""Tests for market-group data derived from generated SDE records."""

from unittest.mock import Mock

import msgspec
import pytest
from pfmsoft.eve_sd import SdeDatabase

from pfmsoft.eve_argus.dynamic.util import load_table_definitions
from pfmsoft.eve_argus.esd.eve_sde_msgspec.models import (
    Localized,
    MarketGroupsRecord,
    TypesRecord,
)
from pfmsoft.eve_argus.static.derived_market_groups import (
    DerivedMarketGroup,
    derive_market_groups,
    load_market_groups,
    rebuild_market_groups,
    resolve_market_path,
    store_market_groups,
)


def _group(
    group_id: int, name: str, *, parent: int | None = None
) -> MarketGroupsRecord:
    return MarketGroupsRecord(
        marketGroupID=group_id,
        name=Localized(en=name),
        hasTypes=True,
        parentGroupID=parent if parent is not None else msgspec.UNSET,
    )


def _type(
    type_id: int, *, group: int | None = None, published: bool = True
) -> TypesRecord:
    return TypesRecord(
        typeID=type_id,
        groupID=1,
        name=Localized(en=f"Type {type_id}"),
        published=published,
        marketGroupID=group if group is not None else msgspec.UNSET,
    )


def test_derive_paths_and_published_membership() -> None:
    """Derive paths and ordered direct memberships independently of input order."""
    result = derive_market_groups(
        groups=[_group(2, "Child", parent=1), _group(1, "Root")],
        types=[
            _type(12, group=2),
            _type(10, group=2),
            _type(11, group=2, published=False),
            _type(99),
        ],
    )

    assert result[1].path_ids == (1,)
    assert result[1].path_names == ("Root",)
    assert result[1].type_ids == ()
    assert result[2].path_ids == (1, 2)
    assert result[2].path_names == ("Root", "Child")
    assert result[2].type_ids == (10, 12)


def test_resolve_type_market_path() -> None:
    """Resolve a generated type against its derived path, or return no path."""
    groups = derive_market_groups(
        groups=[_group(2, "Child", parent=1), _group(1, "Root")], types=[]
    )
    types = {10: _type(10, group=2), 11: _type(11)}
    assert resolve_market_path(type_id=10, types=types, market_groups=groups) == (
        2,
        "Child",
        (1, 2),
        ("Root", "Child"),
    )
    assert resolve_market_path(type_id=11, types=types, market_groups=groups) == (
        None,
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    ("types", "groups", "message"),
    [
        ({}, {}, "type 10"),
        ({10: _type(11)}, {}, "type 10"),
        ({10: _type(10, group=2)}, {}, "market group 2"),
        (
            {10: _type(10, group=2)},
            {2: DerivedMarketGroup(path_ids=(1,), path_names=("Wrong",), type_ids=())},
            "market path",
        ),
    ],
)
def test_resolve_type_market_path_rejects_invalid_inputs(
    types: dict[int, TypesRecord], groups: dict[int, DerivedMarketGroup], message: str
) -> None:
    """Reject missing records and malformed or inconsistent paths."""
    with pytest.raises(ValueError, match=message):
        resolve_market_path(type_id=10, types=types, market_groups=groups)


@pytest.mark.parametrize(
    ("groups", "message"),
    [
        ([_group(1, "Orphan", parent=9)], "parent"),
        ([_group(1, "One", parent=2), _group(2, "Two", parent=1)], "cycle"),
        ([_group(1, "One"), _group(1, "Duplicate")], "duplicate"),
    ],
)
def test_reject_invalid_market_group_hierarchy(
    groups: list[MarketGroupsRecord], message: str
) -> None:
    """Report invalid parent references, cycles, and duplicate identifiers."""
    with pytest.raises(ValueError, match=message):
        derive_market_groups(groups=groups, types=[])


def test_reject_published_type_with_unknown_market_group() -> None:
    """Do not silently discard a published type with a missing market group."""
    with pytest.raises(ValueError, match="type 34.*market group 9"):
        derive_market_groups(groups=[_group(1, "Root")], types=[_type(34, group=9)])


def test_cache_requires_matching_release() -> None:
    """Read only derived market groups built for the requested release."""
    import sqlite3

    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        derived = derive_market_groups(groups=[_group(1, "Root")], types=[])
        store_market_groups(connection, release_id="release-a", groups=derived)

        assert load_market_groups(connection, release_id="release-a") == derived
        with pytest.raises(ValueError, match="release-a.*release-b"):
            load_market_groups(connection, release_id="release-b")


def test_cache_distinguishes_empty_from_missing() -> None:
    """A populated empty cache is distinct from an uninitialized cache."""
    import sqlite3

    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        with pytest.raises(ValueError, match="No derived market groups"):
            load_market_groups(connection, release_id="release-a")
        store_market_groups(connection, release_id="release-a", groups={})
        assert load_market_groups(connection, release_id="release-a") == {}


def test_failed_cache_rebuild_preserves_existing_data() -> None:
    """A failed replacement leaves both cached data and its release unchanged."""
    import sqlite3

    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        old = derive_market_groups(groups=[_group(1, "Root")], types=[])
        store_market_groups(connection, release_id="release-a", groups=old)
        connection.executescript("""
            CREATE TRIGGER reject_group BEFORE INSERT ON sde_market_groups
            WHEN NEW.market_group_id = 2
            BEGIN SELECT RAISE(ABORT, 'rebuild failed'); END;
        """)
        new = derive_market_groups(groups=[_group(2, "New")], types=[])

        with pytest.raises(sqlite3.IntegrityError, match="rebuild failed"):
            store_market_groups(connection, release_id="release-b", groups=new)

        assert load_market_groups(connection, release_id="release-a") == old


def test_cache_does_not_commit_an_existing_transaction() -> None:
    """Keep cache writes inside a transaction owned by another operation."""
    import sqlite3

    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        connection.execute("INSERT INTO response_metadata(received_at) VALUES ('now')")
        store_market_groups(connection, release_id="release-a", groups={})
        assert connection.in_transaction
        connection.rollback()
        assert connection.execute(
            "SELECT COUNT(*) FROM response_metadata"
        ).fetchone() == (0,)
        with pytest.raises(ValueError, match="No derived market groups"):
            load_market_groups(connection, release_id="release-a")


def test_cache_is_atomic_with_autocommit_connections() -> None:
    """Protect cache replacement even when the connection uses autocommit."""
    import sqlite3

    with sqlite3.connect(":memory:", autocommit=True) as connection:
        connection.executescript(load_table_definitions())
        old = derive_market_groups(groups=[_group(1, "Root")], types=[])
        store_market_groups(connection, release_id="release-a", groups=old)
        connection.executescript("""
            CREATE TRIGGER reject_group BEFORE INSERT ON sde_market_groups
            WHEN NEW.market_group_id = 2
            BEGIN SELECT RAISE(ABORT, 'rebuild failed'); END;
        """)
        new = derive_market_groups(groups=[_group(2, "New")], types=[])
        with pytest.raises(sqlite3.IntegrityError, match="rebuild failed"):
            store_market_groups(connection, release_id="release-b", groups=new)
        assert load_market_groups(connection, release_id="release-a") == old


def test_rebuild_uses_one_release_and_skips_unchanged_release() -> None:
    """Rebuild from the current release and reuse the cache when unchanged."""
    import sqlite3

    database = Mock(spec=SdeDatabase)
    database.get_release.return_value.release_id = "release-a"
    database.get_records.side_effect = [
        [(1, _group(1, "Root"))],
        [(34, _type(34, group=1))],
    ]
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        rebuild_market_groups(database, connection)

        assert load_market_groups(connection, release_id="release-a")[1].type_ids == (
            34,
        )
        assert database.get_records.call_count == 2
        assert all(
            call.kwargs["release"] == "release-a"
            for call in database.get_records.call_args_list
        )
        rebuild_market_groups(database, connection)
        assert database.get_records.call_count == 2


def test_rebuild_replaces_cache_for_changed_release() -> None:
    """Replace the old release and its relationships together."""
    import sqlite3

    database = Mock(spec=SdeDatabase)
    database.get_release.return_value.release_id = "release-b"
    database.get_records.side_effect = [
        [(2, _group(2, "New"))],
        [(34, _type(34, group=2))],
    ]
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        connection.execute("INSERT INTO response_metadata(received_at) VALUES ('now')")
        connection.commit()
        old = derive_market_groups(groups=[_group(1, "Old")], types=[])
        store_market_groups(connection, release_id="release-a", groups=old)

        rebuild_market_groups(database, connection)

        assert load_market_groups(connection, release_id="release-b")[2].type_ids == (
            34,
        )
        with pytest.raises(ValueError, match="release-b.*release-a"):
            load_market_groups(connection, release_id="release-a")
        assert connection.execute(
            "SELECT COUNT(*) FROM response_metadata"
        ).fetchone() == (1,)


def test_rebuild_rejects_a_concurrent_release_change() -> None:
    """Do not publish derived data when the static release changes mid-build."""
    import sqlite3

    database = Mock(spec=SdeDatabase)
    database.get_release.side_effect = [
        Mock(release_id="release-b"),
        Mock(release_id="release-c"),
    ]
    database.get_records.side_effect = [
        [(1, _group(1, "Root"))],
        [(34, _type(34, group=1))],
    ]
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        old = derive_market_groups(groups=[_group(1, "Old")], types=[])
        store_market_groups(connection, release_id="release-a", groups=old)

        with pytest.raises(RuntimeError, match="release-b to release-c"):
            rebuild_market_groups(database, connection)
        assert load_market_groups(connection, release_id="release-a") == old


def test_rebuild_reports_dataset_validation_error() -> None:
    """Identify the dataset and release when generated conversion fails."""
    import sqlite3

    database = Mock(spec=SdeDatabase)
    database.get_release.return_value.release_id = "release-b"
    database.get_records.side_effect = msgspec.ValidationError("bad record")
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        old = derive_market_groups(groups=[_group(1, "Old")], types=[])
        store_market_groups(connection, release_id="release-a", groups=old)

        with pytest.raises(ValueError, match="marketGroups.*release-b.*bad record"):
            rebuild_market_groups(database, connection)
        assert load_market_groups(connection, release_id="release-a") == old
