"""Derive and validate market-group paths in static releases."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from pfmsoft.eve_argus.static.models import MarketGroupPath, TypeRecord


class _LegacyMarketType(Protocol):
    @property
    def typeID(self) -> int: ...

    @property
    def marketGroupID(self) -> object: ...


class LegacyLocalizedName(Protocol):
    """English name provided by legacy localized records."""

    @property
    def en(self) -> str:
        """English name."""
        ...


class LegacyNamedMarketType(_LegacyMarketType, Protocol):
    """Fields used by reports that still accept legacy static type records."""

    @property
    def name(self) -> LegacyLocalizedName:
        """Localized legacy name."""
        ...


class LegacyPublishedMarketType(LegacyNamedMarketType, Protocol):
    """Legacy market type with an optional publication flag."""

    @property
    def published(self) -> object:
        """Publication flag, or an unset value."""
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivedMarketGroup:
    """Market-group relationships derived from one SDE release."""

    path_ids: tuple[int, ...]
    path_names: tuple[str, ...]
    type_ids: tuple[int, ...]


def resolve_market_path(
    *,
    type_id: int,
    types: Mapping[int, _LegacyMarketType | TypeRecord],
    market_groups: Mapping[int, DerivedMarketGroup | MarketGroupPath],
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
    path_ids, path_names = (
        (group.path_ids, group.path_names)
        if isinstance(group, DerivedMarketGroup)
        else group
    )
    if not path_ids or len(path_ids) != len(path_names) or path_ids[-1] != group_id:
        raise ValueError(f"Invalid static market path for group {group_id}.")
    return group_id, path_names[-1], path_ids, path_names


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
