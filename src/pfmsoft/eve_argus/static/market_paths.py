"""Derive and validate market-group paths in static releases."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pfmsoft.eve_argus.static.models import TypeRecord
    from pfmsoft.eve_argus.static.read_snapshot import ArgusSnapshot


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivedMarketGroup:
    """Market-group relationships derived from one SDE release."""

    path_ids: tuple[int, ...]
    path_names: tuple[str, ...]
    type_ids: tuple[int, ...]


def argus_market_paths(
    snapshot: ArgusSnapshot, *, types: Mapping[int, TypeRecord] | None = None
) -> dict[int, DerivedMarketGroup]:
    """Adapt stored paths for all groups, or only groups referenced by types."""
    group_ids = (
        None
        if types is None
        else {
            record.market_group_id
            for record in types.values()
            if record.market_group_id is not None
        }
    )
    if group_ids is not None and not group_ids:
        return {}
    return {
        group_id: DerivedMarketGroup(
            path_ids=path_ids, path_names=path_names, type_ids=()
        )
        for group_id, (path_ids, path_names) in snapshot.market_group_paths(
            group_ids=group_ids
        ).items()
    }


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
