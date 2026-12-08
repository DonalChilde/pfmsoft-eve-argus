"""Derive market-group paths and published type membership from SDE records."""

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import msgspec
from pfmsoft.eve_sd import SdeDatabase

from pfmsoft.eve_argus.esd.eve_sde_msgspec import converters
from pfmsoft.eve_argus.esd.eve_sde_msgspec.models import (
    MarketGroupsRecord,
    TypesRecord,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivedMarketGroup:
    """Market-group relationships derived from one SDE release."""

    path_ids: tuple[int, ...]
    path_names: tuple[str, ...]
    type_ids: tuple[int, ...]


def resolve_market_path(
    *,
    type_id: int,
    types: Mapping[int, TypesRecord],
    market_groups: Mapping[int, DerivedMarketGroup],
) -> tuple[int | None, str | None, tuple[int, ...] | None, tuple[str, ...] | None]:
    """Resolve and validate one generated type's derived market path."""
    record = types.get(type_id)
    if record is None or record.typeID != type_id:
        raise ValueError(f"Missing or inconsistent static type {type_id}.")
    group_id = record.marketGroupID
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


def store_market_groups(
    connection: sqlite3.Connection,
    *,
    release_id: str,
    groups: Mapping[int, DerivedMarketGroup],
) -> None:
    """Atomically replace cached market-group data and its source release.

    The connection must have the dynamic schema. An existing transaction is
    left under the caller's control.
    """
    if not release_id:
        raise ValueError("release_id must not be empty")
    connection.execute("SAVEPOINT sde_market_groups_rebuild")
    completed = False
    try:
        connection.execute("DELETE FROM sde_market_groups")
        connection.executemany(
            """
            INSERT INTO sde_market_groups
                (market_group_id, path_ids, path_names, type_ids)
            VALUES (?, ?, ?, ?)
            """,
            (
                (
                    group_id,
                    json.dumps(group.path_ids),
                    json.dumps(group.path_names),
                    json.dumps(group.type_ids),
                )
                for group_id, group in groups.items()
            ),
        )
        connection.execute(
            """
            INSERT INTO sde_market_groups_state (singleton, release_id)
            VALUES (1, ?)
            ON CONFLICT(singleton) DO UPDATE SET release_id = excluded.release_id
            """,
            (release_id,),
        )
        completed = True
    finally:
        if not completed:
            connection.execute("ROLLBACK TO sde_market_groups_rebuild")
        connection.execute("RELEASE sde_market_groups_rebuild")


def load_market_groups(
    connection: sqlite3.Connection, *, release_id: str
) -> dict[int, DerivedMarketGroup]:
    """Load cached market-group data only when its release matches.

    Raises:
        ValueError: If the cache is absent or belongs to a different release.
    """
    rows = connection.execute(
        """
        SELECT state.release_id, groups.market_group_id, groups.path_ids,
               groups.path_names, groups.type_ids
        FROM sde_market_groups_state AS state
        LEFT JOIN sde_market_groups AS groups ON 1
        WHERE state.singleton = 1
        ORDER BY groups.market_group_id
        """
    ).fetchall()
    if not rows:
        raise ValueError(f"No derived market groups for release {release_id}")
    cached_release = rows[0][0]
    if cached_release != release_id:
        raise ValueError(
            f"Derived market groups are for release {cached_release}, not {release_id}"
        )
    return {
        group_id: DerivedMarketGroup(
            path_ids=tuple(json.loads(path_ids)),
            path_names=tuple(json.loads(path_names)),
            type_ids=tuple(json.loads(type_ids)),
        )
        for _, group_id, path_ids, path_names, type_ids in rows
        if group_id is not None
    }


def rebuild_market_groups(
    database: SdeDatabase,
    connection: sqlite3.Connection,
    *,
    validate_unchanged: bool = False,
) -> None:
    """Rebuild the cache for the current SDE release if it has changed.

    The caller must serialize release changes and cache rebuilds. The dynamic
    connection must have the dynamic schema. When validating a staged reset,
    compare an unchanged release's derived data without rewriting its cache.
    """
    release_id = database.get_release().release_id
    state = connection.execute(
        "SELECT release_id FROM sde_market_groups_state WHERE singleton = 1"
    ).fetchone()
    unchanged = state is not None and state[0] == release_id
    if unchanged and not validate_unchanged:
        return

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
    groups = derive_market_groups(
        groups=(record for _, record in group_records),
        types=(record for _, record in type_records),
    )
    current_release = database.get_release().release_id
    if current_release != release_id:
        raise RuntimeError(
            f"Static release changed from {release_id} to {current_release} "
            "while deriving market groups"
        )
    if unchanged:
        if load_market_groups(connection, release_id=release_id) != groups:
            raise ValueError(
                f"Staged marketGroups data for release {release_id} does not match "
                "the existing derived cache. Use a complete, consistent release."
            )
    else:
        store_market_groups(connection, release_id=release_id, groups=groups)
