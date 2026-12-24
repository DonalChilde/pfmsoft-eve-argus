"""Tests for market-group data derived from generated SDE records."""

from unittest.mock import Mock

import msgspec
import pytest
from pfmsoft.eve_sd import SdeDatabase

from pfmsoft.eve_argus.dynamic.util import load_table_definitions
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    Localized,
    MarketGroupsRecord,
    TypesRecord,
)
from pfmsoft.eve_argus.static.derived_market_groups import (
    DerivedMarketGroup,
    derive_market_group_source,
    derive_market_groups,
    load_market_groups,
    rebuild_market_groups,
    resolve_market_path,
    store_market_groups,
)
from pfmsoft.eve_argus.static.market_group_cache import MarketGroupCacheSource


class _MemoryMarketGroupCache:
    def __init__(self) -> None:
        self.values: dict[
            tuple[str, str, str, int, int, int], dict[int, DerivedMarketGroup]
        ] = {}

    @property
    def directory(self) -> None:
        return None

    def load(
        self, source: MarketGroupCacheSource
    ) -> dict[int, DerivedMarketGroup] | None:
        return self.values.get(source.key)

    def store(
        self,
        source: MarketGroupCacheSource,
        groups: dict[int, DerivedMarketGroup],
    ) -> bool:
        self.values[source.key] = groups.copy()
        return True

    def close(self) -> None:
        return


class _UnavailableMarketGroupCache(_MemoryMarketGroupCache):
    def store(
        self,
        source: MarketGroupCacheSource,
        groups: dict[int, DerivedMarketGroup],
    ) -> bool:
        return False


def _source(
    groups: dict[int, DerivedMarketGroup],
    *,
    release_id: str = "release-a",
) -> MarketGroupCacheSource:
    return derive_market_group_source(
        tenant="tranquility", release_id=release_id, groups=groups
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
        cache = _MemoryMarketGroupCache()
        store_market_groups(
            connection, source=_source(derived), groups=derived, cache=cache
        )
        database = Mock(spec=SdeDatabase, tenant="tranquility")
        database.get_release.return_value.release_id = "release-a"

        assert load_market_groups(database, connection, cache=cache) == derived
        database.get_release.return_value.release_id = "release-b"
        with pytest.raises(ValueError, match="release-a.*release-b"):
            load_market_groups(database, connection, cache=cache)


def test_cache_distinguishes_empty_from_missing() -> None:
    """A populated empty cache is distinct from an uninitialized cache."""
    import sqlite3

    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        cache = _MemoryMarketGroupCache()
        database = Mock(spec=SdeDatabase, tenant="tranquility")
        database.get_release.return_value.release_id = "release-a"
        with pytest.raises(ValueError, match="No derived market groups"):
            load_market_groups(database, connection, cache=cache)
        store_market_groups(connection, source=_source({}), groups={}, cache=cache)
        assert load_market_groups(database, connection, cache=cache) == {}


def test_failed_cache_rebuild_preserves_existing_data() -> None:
    """A failed replacement leaves both cached data and its release unchanged."""
    import sqlite3

    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        old = derive_market_groups(groups=[_group(1, "Root")], types=[])
        cache = _MemoryMarketGroupCache()
        store_market_groups(connection, source=_source(old), groups=old, cache=cache)
        connection.executescript("""
            CREATE TRIGGER reject_state BEFORE UPDATE ON sde_market_groups_state
            BEGIN SELECT RAISE(ABORT, 'rebuild failed'); END;
        """)
        new = derive_market_groups(groups=[_group(2, "New")], types=[])

        with pytest.raises(sqlite3.IntegrityError, match="rebuild failed"):
            store_market_groups(
                connection,
                source=_source(new, release_id="release-b"),
                groups=new,
                cache=cache,
            )

        assert connection.execute(
            "SELECT release_id FROM sde_market_groups_state"
        ).fetchone() == ("release-a",)
        assert cache.load(_source(old)) == old


def test_cache_does_not_commit_an_existing_transaction() -> None:
    """Keep cache writes inside a transaction owned by another operation."""
    import sqlite3

    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        connection.execute("INSERT INTO response_metadata(received_at) VALUES ('now')")
        store_market_groups(
            connection,
            source=_source({}),
            groups={},
            cache=_MemoryMarketGroupCache(),
        )
        assert connection.in_transaction
        connection.rollback()
        assert connection.execute(
            "SELECT COUNT(*) FROM response_metadata"
        ).fetchone() == (0,)
        assert (
            connection.execute(
                "SELECT release_id FROM sde_market_groups_state"
            ).fetchone()
            is None
        )


def test_cache_is_atomic_with_autocommit_connections() -> None:
    """Protect cache replacement even when the connection uses autocommit."""
    import sqlite3

    with sqlite3.connect(":memory:", autocommit=True) as connection:
        connection.executescript(load_table_definitions())
        old = derive_market_groups(groups=[_group(1, "Root")], types=[])
        cache = _MemoryMarketGroupCache()
        store_market_groups(connection, source=_source(old), groups=old, cache=cache)
        connection.executescript("""
            CREATE TRIGGER reject_state BEFORE UPDATE ON sde_market_groups_state
            BEGIN SELECT RAISE(ABORT, 'rebuild failed'); END;
        """)
        new = derive_market_groups(groups=[_group(2, "New")], types=[])
        with pytest.raises(sqlite3.IntegrityError, match="rebuild failed"):
            store_market_groups(
                connection,
                source=_source(new, release_id="release-b"),
                groups=new,
                cache=cache,
            )
        assert connection.execute(
            "SELECT release_id FROM sde_market_groups_state"
        ).fetchone() == ("release-a",)


def test_rebuild_uses_one_release_and_skips_unchanged_release() -> None:
    """Rebuild from the current release and reuse the cache when unchanged."""
    import sqlite3

    database = Mock(spec=SdeDatabase, tenant="tranquility")
    database.get_release.return_value.release_id = "release-a"
    database.get_records.side_effect = [
        [(1, _group(1, "Root"))],
        [(34, _type(34, group=1))],
    ]
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        cache = _MemoryMarketGroupCache()
        rebuild_market_groups(database, connection, cache=cache)

        assert load_market_groups(database, connection, cache=cache)[1].type_ids == (
            34,
        )
        assert database.get_records.call_count == 2
        assert all(
            call.kwargs["release"] == "release-a"
            for call in database.get_records.call_args_list
        )
        rebuild_market_groups(database, connection, cache=cache)
        assert database.get_records.call_count == 2


def test_rebuild_replaces_cache_for_changed_release() -> None:
    """Replace the old release and its relationships together."""
    import sqlite3

    database = Mock(spec=SdeDatabase, tenant="tranquility")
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
        cache = _MemoryMarketGroupCache()
        store_market_groups(connection, source=_source(old), groups=old, cache=cache)

        rebuild_market_groups(database, connection, cache=cache)

        assert load_market_groups(database, connection, cache=cache)[2].type_ids == (
            34,
        )
        with pytest.raises(ValueError, match="release-b.*release-a"):
            database.get_release.return_value.release_id = "release-a"
            load_market_groups(database, connection, cache=cache)
        assert connection.execute(
            "SELECT COUNT(*) FROM response_metadata"
        ).fetchone() == (1,)


def test_rebuild_rejects_a_concurrent_release_change() -> None:
    """Do not publish derived data when the static release changes mid-build."""
    import sqlite3

    database = Mock(spec=SdeDatabase, tenant="tranquility")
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
        cache = _MemoryMarketGroupCache()
        store_market_groups(connection, source=_source(old), groups=old, cache=cache)

        with pytest.raises(RuntimeError, match="release-b to release-c"):
            rebuild_market_groups(database, connection, cache=cache)
        assert cache.load(_source(old)) == old


def test_rebuild_reports_dataset_validation_error() -> None:
    """Identify the dataset and release when generated conversion fails."""
    import sqlite3

    database = Mock(spec=SdeDatabase, tenant="tranquility")
    database.get_release.return_value.release_id = "release-b"
    database.get_records.side_effect = msgspec.ValidationError("bad record")
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())
        old = derive_market_groups(groups=[_group(1, "Old")], types=[])
        cache = _MemoryMarketGroupCache()
        store_market_groups(connection, source=_source(old), groups=old, cache=cache)

        with pytest.raises(ValueError, match="marketGroups.*release-b.*bad record"):
            rebuild_market_groups(database, connection, cache=cache)
        assert cache.load(_source(old)) == old


def test_cache_write_failure_preserves_authoritative_state_and_recomputes() -> None:
    """A cache outage remains a miss rather than a lifecycle failure."""
    import sqlite3

    database = Mock(spec=SdeDatabase, tenant="tranquility")
    database.get_release.return_value.release_id = "release-a"
    records = [
        [(1, _group(1, "Root"))],
        [(34, _type(34, group=1))],
    ]
    database.get_records.side_effect = records + records
    cache = _UnavailableMarketGroupCache()
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(load_table_definitions())

        rebuild_market_groups(database, connection, cache=cache)
        assert connection.execute(
            "SELECT release_id FROM sde_market_groups_state"
        ).fetchone() == ("release-a",)

        assert load_market_groups(database, connection, cache=cache)[1].type_ids == (
            34,
        )
