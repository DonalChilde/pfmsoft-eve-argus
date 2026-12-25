"""Derive market-group paths and published type membership from SDE records."""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

import msgspec
from pfmsoft.eve_sd import SdeDatabase

from pfmsoft.eve_argus.eve_sde_msgspec import converters
from pfmsoft.eve_argus.eve_sde_msgspec.models import (
    MarketGroupsRecord,
    TypesRecord,
)
from pfmsoft.eve_argus.static.market_group_cache import MarketGroupCacheSource
from pfmsoft.eve_argus.static.models import TypeRecord

if TYPE_CHECKING:
    from pfmsoft.eve_argus.static.market_group_cache import MarketGroupCache
    from pfmsoft.eve_argus.static.read_snapshot import ArgusSnapshot

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivedMarketGroup:
    """Market-group relationships derived from one SDE release."""

    path_ids: tuple[int, ...]
    path_names: tuple[str, ...]
    type_ids: tuple[int, ...]


def market_group_id_paths(
    parents: Mapping[int, int | None],
) -> dict[int, tuple[int, ...]]:
    """Derive complete root-to-leaf ID paths, rejecting missing parents and cycles."""
    paths: dict[int, tuple[int, ...]] = {}
    for group_id in parents:
        path: list[int] = []
        seen: set[int] = set()
        current: int | None = group_id
        while current is not None:
            if current in seen:
                raise ValueError(f"Market-group cycle at {current}")
            if current not in parents:
                raise ValueError(f"Missing market-group parent {current}")
            seen.add(current)
            path.append(current)
            current = parents[current]
        paths[group_id] = tuple(reversed(path))
    return paths


def validate_market_group_paths(connection: sqlite3.Connection) -> None:
    """Reject missing, stale or unexpected stored market-group paths."""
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
    unexpected = actual.keys() - expected.keys()
    if unexpected:
        raise ValueError(
            f"Invalid derived market-group path for group {min(unexpected)}"
        )


def argus_market_paths(
    snapshot: ArgusSnapshot, *, types: Mapping[int, TypeRecord] | None = None
) -> dict[int, DerivedMarketGroup]:
    """Adapt stored paths for all groups, or only groups referenced by types."""
    group_ids = (
        snapshot.market_groups().keys()
        if types is None
        else {
            record.market_group_id
            for record in types.values()
            if record.market_group_id is not None
        }
    )
    result: dict[int, DerivedMarketGroup] = {}
    for group_id in group_ids:
        path_ids, path_names = snapshot.market_group_path(group_id)
        result[group_id] = DerivedMarketGroup(
            path_ids=path_ids, path_names=path_names, type_ids=()
        )
    return result


def resolve_market_path(
    *,
    type_id: int,
    types: Mapping[int, TypesRecord | TypeRecord],
    market_groups: Mapping[int, DerivedMarketGroup],
) -> tuple[int | None, str | None, tuple[int, ...] | None, tuple[str, ...] | None]:
    """Resolve and validate one type's derived market path."""
    record = types.get(type_id)
    if record is None:
        raise ValueError(f"Missing or inconsistent static type {type_id}.")
    actual_id = record.type_id if isinstance(record, TypeRecord) else record.typeID
    if actual_id != type_id:
        raise ValueError(f"Missing or inconsistent static type {type_id}.")
    group_id = (
        record.market_group_id
        if isinstance(record, TypeRecord)
        else record.marketGroupID
    )
    if not isinstance(group_id, int):
        return None, None, None, None
    group = market_groups.get(group_id)
    if group is None:
        raise ValueError(f"Missing or inconsistent static market group {group_id}.")
    if (
        not group.path_ids
        or len(group.path_ids) != len(group.path_names)
        or group.path_ids[-1] != group_id
    ):
        raise ValueError(f"Invalid static market path for group {group_id}.")
    return group_id, group.path_names[-1], group.path_ids, group.path_names


def derive_market_groups(
    *, groups: Iterable[MarketGroupsRecord], types: Iterable[TypesRecord]
) -> dict[int, DerivedMarketGroup]:
    """Build market-group paths and direct published-type memberships.

    Args:
        groups: Market-group records from one release.
        types: Type records from the same release.

    Returns:
        Derived relationships keyed by market-group ID.

    Raises:
        ValueError: If market-group IDs, parent relationships, or published-type
            references are inconsistent.
    """
    records: dict[int, MarketGroupsRecord] = {}
    for group in groups:
        if group.marketGroupID in records:
            raise ValueError(f"duplicate market group {group.marketGroupID}")
        records[group.marketGroupID] = group

    paths: dict[int, tuple[tuple[int, ...], tuple[str, ...]]] = {}
    visiting: set[int] = set()

    def path_for(group_id: int) -> tuple[tuple[int, ...], tuple[str, ...]]:
        if group_id in paths:
            return paths[group_id]
        if group_id in visiting:
            raise ValueError(f"market group cycle includes {group_id}")
        visiting.add(group_id)
        group = records[group_id]
        parent = group.parentGroupID
        if isinstance(parent, int):
            if parent not in records:
                raise ValueError(f"market group {group_id} has missing parent {parent}")
            parent_ids, parent_names = path_for(parent)
        else:
            parent_ids, parent_names = (), ()
        paths[group_id] = (
            (*parent_ids, group_id),
            (*parent_names, group.name.en),
        )
        visiting.remove(group_id)
        return paths[group_id]

    membership: dict[int, list[int]] = {}
    for record in types:
        group_id = record.marketGroupID
        if record.published is not True or not isinstance(group_id, int):
            continue
        if group_id not in records:
            raise ValueError(
                f"type {record.typeID} has missing market group {group_id}"
            )
        membership.setdefault(group_id, []).append(record.typeID)

    result: dict[int, DerivedMarketGroup] = {}
    for group_id in sorted(records):
        path_ids, path_names = path_for(group_id)
        result[group_id] = DerivedMarketGroup(
            path_ids=path_ids,
            path_names=path_names,
            type_ids=tuple(sorted(membership.get(group_id, ()))),
        )
    return result


def derive_market_group_source(
    *,
    tenant: str,
    release_id: str,
    groups: Mapping[int, DerivedMarketGroup],
) -> MarketGroupCacheSource:
    """Create a stable identity for one complete derived value."""
    if not tenant:
        raise ValueError("tenant must not be empty")
    if not release_id:
        raise ValueError("release_id must not be empty")
    canonical = [
        (group_id, group.path_ids, group.path_names, group.type_ids)
        for group_id, group in sorted(groups.items())
    ]
    return MarketGroupCacheSource(
        tenant=tenant,
        release_id=release_id,
        content_hash=hashlib.sha256(msgspec.msgpack.encode(canonical)).hexdigest(),
    )


def _read_market_group_state(
    connection: sqlite3.Connection,
) -> tuple[str, str, str] | None:
    row = connection.execute(
        """
        SELECT tenant, release_id, content_hash
        FROM sde_market_groups_state
        WHERE singleton = 1
        """
    ).fetchone()
    if row is None:
        return None
    return str(row[0]), str(row[1]), str(row[2])


def _store_market_group_state(
    connection: sqlite3.Connection, *, source: MarketGroupCacheSource
) -> None:
    connection.execute(
        """
        INSERT INTO sde_market_groups_state
            (singleton, tenant, release_id, content_hash)
        VALUES (1, ?, ?, ?)
        ON CONFLICT(singleton) DO UPDATE SET
            tenant = excluded.tenant,
            release_id = excluded.release_id,
            content_hash = excluded.content_hash
        """,
        (source.tenant, source.release_id, source.content_hash),
    )


def store_market_groups(
    connection: sqlite3.Connection,
    *,
    source: MarketGroupCacheSource,
    groups: Mapping[int, DerivedMarketGroup],
    cache: MarketGroupCache,
) -> None:
    """Publish one complete cache value and its authoritative source identity."""
    if source != derive_market_group_source(
        tenant=source.tenant, release_id=source.release_id, groups=groups
    ):
        raise ValueError("Derived market groups do not match their source identity.")
    connection.execute("SAVEPOINT sde_market_groups_publish")
    completed = False
    try:
        if not cache.store(source, groups):
            logger.warning(
                "Derived market-group cache write did not land; reads will "
                "recalculate from the validated source."
            )
        _store_market_group_state(connection, source=source)
        completed = True
    finally:
        if not completed:
            connection.execute("ROLLBACK TO sde_market_groups_publish")
        connection.execute("RELEASE sde_market_groups_publish")


def _derive_for_release(
    database: SdeDatabase, *, release_id: str
) -> dict[int, DerivedMarketGroup]:
    try:
        group_records = database.get_records(
            "marketGroups", release=release_id, converter=converters.marketGroups
        )
    except msgspec.ValidationError as error:
        raise ValueError(
            f"Cannot validate marketGroups for release {release_id}: {error}"
        ) from error
    try:
        type_records = database.get_records(
            "types", release=release_id, converter=converters.types
        )
    except msgspec.ValidationError as error:
        raise ValueError(
            f"Cannot validate types for release {release_id}: {error}"
        ) from error
    return derive_market_groups(
        groups=(record for _, record in group_records),
        types=(record for _, record in type_records),
    )


def load_market_groups(
    database: SdeDatabase,
    connection: sqlite3.Connection,
    *,
    cache: MarketGroupCache,
) -> dict[int, DerivedMarketGroup]:
    """Load the validated map, deriving only after an unavailable cache miss."""
    release_id = database.get_release().release_id
    state = _read_market_group_state(connection)
    if state is None:
        raise ValueError(f"No derived market groups for release {release_id}")
    tenant, cached_release, content_hash = state
    if cached_release != release_id:
        raise ValueError(
            f"Derived market groups are for release {cached_release}, not {release_id}"
        )
    if tenant != database.tenant:
        raise ValueError(
            f"Derived market groups are for tenant {tenant}, not {database.tenant}"
        )
    source = MarketGroupCacheSource(
        tenant=tenant,
        release_id=release_id,
        content_hash=content_hash,
    )
    cached = cache.load(source)
    if cached is not None:
        return cached

    groups = _derive_for_release(database, release_id=release_id)
    current_release = database.get_release().release_id
    if current_release != release_id:
        raise RuntimeError(
            f"Static release changed from {release_id} to {current_release} "
            "while deriving market groups"
        )
    actual = derive_market_group_source(
        tenant=database.tenant, release_id=release_id, groups=groups
    )
    if actual != source:
        raise ValueError(
            f"Staged or current marketGroups data for release {release_id} does not "
            "match the authoritative derived-data identity. "
            "Rebuild with 'eve-argus static sync'."
        )
    if not cache.store(source, groups):
        logger.warning(
            "Derived market-group cache refill did not land; returning the "
            "validated source-derived value."
        )
    return groups


def rebuild_market_groups(
    database: SdeDatabase,
    connection: sqlite3.Connection,
    *,
    cache: MarketGroupCache,
    validate_unchanged: bool = False,
) -> None:
    """Rebuild the cache for the current SDE release if it has changed.

    The caller must serialize release changes and cache rebuilds. The dynamic
    connection must have the dynamic schema. When validating a staged reset,
    compare an unchanged release's derived data without rewriting its cache.
    """
    release_id = database.get_release().release_id
    state = _read_market_group_state(connection)
    unchanged = (
        state is not None and state[0] == database.tenant and state[1] == release_id
    )
    if unchanged and not validate_unchanged:
        return

    groups = _derive_for_release(database, release_id=release_id)
    source = derive_market_group_source(
        tenant=database.tenant, release_id=release_id, groups=groups
    )
    current_release = database.get_release().release_id
    if current_release != release_id:
        raise RuntimeError(
            f"Static release changed from {release_id} to {current_release} "
            "while deriving market groups"
        )
    if unchanged:
        assert state is not None
        if state[2] != source.content_hash:
            raise ValueError(
                f"Staged marketGroups data for release {release_id} does not match "
                "the existing derived cache. Use a complete, consistent release."
            )
    else:
        store_market_groups(connection, source=source, groups=groups, cache=cache)
