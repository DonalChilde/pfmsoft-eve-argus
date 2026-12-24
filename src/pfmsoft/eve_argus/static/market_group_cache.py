"""Disposable cache boundary for complete derived market-group maps."""

from __future__ import annotations

import logging
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from diskcache_oxide import Cache, CacheLike, Caches

if TYPE_CHECKING:
    from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup

logger = logging.getLogger(__name__)

_FORMAT_VERSION = 1
_SERIALIZATION_VERSION = 1
_DERIVATION_VERSION = 1
_MODEL_VERSION = 1
_CACHE_EXPIRATION_SECONDS = 30 * 24 * 60 * 60
_CACHE_SIZE_LIMIT = 256 * 1024 * 1024
_MISSING = object()


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketGroupCacheSource:
    """Immutable identity of one complete derived market-group value."""

    tenant: str
    release_id: str
    content_hash: str

    @property
    def key(self) -> tuple[str, str, str, int, int, int]:
        """Return a primitive cache key with all value-affecting versions."""
        return (
            self.tenant,
            self.release_id,
            self.content_hash,
            _DERIVATION_VERSION,
            _MODEL_VERSION,
            _SERIALIZATION_VERSION,
        )


class MarketGroupCache(Protocol):
    """Small project-internal cache contract for one derived data owner."""

    @property
    def directory(self) -> Path | None:
        """Return the backing directory, if the implementation has one."""

    def load(
        self, source: MarketGroupCacheSource
    ) -> dict[int, DerivedMarketGroup] | None:
        """Return a complete value for the source, or miss."""

    def store(
        self,
        source: MarketGroupCacheSource,
        groups: Mapping[int, DerivedMarketGroup],
    ) -> bool:
        """Store one complete value; return whether the write landed."""

    def close(self) -> None:
        """Close process-owned cache resources."""


class DiskMarketGroupCache:
    """Pickle-free disk cache for derived market groups."""

    def __init__(
        self,
        directory: Path,
        *,
        backend: CacheLike | None = None,
        close_backend: bool = True,
    ) -> None:
        """Open an Argus-owned durable cache in an explicitly owned scope."""
        self._directory = directory
        self._close_backend = close_backend
        self._backend = backend or Cache(
            directory,
            timeout=1.0,
            durable=True,
            size_limit=_CACHE_SIZE_LIMIT,
            eviction_policy="least-recently-stored",
            on_decode_error="miss",
        )

    @property
    def directory(self) -> Path:
        """Return the configured cache directory."""
        return self._directory

    def load(
        self, source: MarketGroupCacheSource
    ) -> dict[int, DerivedMarketGroup] | None:
        """Decode a complete matching value, treating malformed data as a miss."""
        encoded = self._backend.get(source.key, _MISSING)
        if encoded is _MISSING:
            return None
        try:
            return _decode_groups(encoded, source=source)
        except (TypeError, ValueError) as error:
            logger.warning("Invalid derived market-group cache entry: %s", error)
            self._backend.delete(source.key)
            return None

    def store(
        self,
        source: MarketGroupCacheSource,
        groups: Mapping[int, DerivedMarketGroup],
    ) -> bool:
        """Store a complete, versioned value with bounded lifetime."""
        return self._backend.set(
            source.key,
            _encode_groups(source, groups),
            expire=_CACHE_EXPIRATION_SECONDS,
        )

    def close(self) -> None:
        """Close the underlying shared cache handle."""
        if self._close_backend:
            self._backend.close()


@contextmanager
def open_market_group_cache(directory: Path) -> Generator[MarketGroupCache]:
    """Open one named cache from the application's shared cache root."""
    registry = Caches(
        directory,
        timeout=1.0,
        durable=True,
        on_decode_error="miss",
    )
    name = "derived-market-groups"
    registry.register(name, size_limit=_CACHE_SIZE_LIMIT)
    backend = registry[name]
    cache_directory = Path(backend.directory) if backend.directory else directory / name
    cache = DiskMarketGroupCache(cache_directory, backend=backend, close_backend=False)
    try:
        yield cache
    finally:
        registry.close_all()


def _encode_groups(
    source: MarketGroupCacheSource,
    groups: Mapping[int, DerivedMarketGroup],
) -> dict[str, object]:
    rows = [
        {
            "id": group_id,
            "path_ids": group.path_ids,
            "path_names": group.path_names,
            "type_ids": group.type_ids,
        }
        for group_id, group in sorted(groups.items())
    ]
    return {
        "format": _FORMAT_VERSION,
        "serialization": _SERIALIZATION_VERSION,
        "source_hash": source.content_hash,
        "groups": rows,
    }


def _decode_groups(
    value: object, *, source: MarketGroupCacheSource
) -> dict[int, DerivedMarketGroup]:
    if type(value) is not dict:
        raise TypeError("cache value is not a dictionary")
    encoded = cast(dict[object, object], value)
    if (
        encoded.get("format") != _FORMAT_VERSION
        or encoded.get("serialization") != _SERIALIZATION_VERSION
        or encoded.get("source_hash") != source.content_hash
    ):
        raise ValueError("cache value metadata is incompatible")
    rows = encoded.get("groups")
    if type(rows) is not list:
        raise TypeError("cache groups are not a list")

    from pfmsoft.eve_argus.static.derived_market_groups import DerivedMarketGroup

    result: dict[int, DerivedMarketGroup] = {}
    for item in rows:
        if type(item) is not dict:
            raise TypeError("cache group is not a dictionary")
        row = cast(dict[object, object], item)
        group_id = row.get("id")
        path_ids = row.get("path_ids")
        path_names = row.get("path_names")
        type_ids = row.get("type_ids")
        if (
            type(group_id) is not int
            or type(path_ids) is not tuple
            or type(path_names) is not tuple
            or type(type_ids) is not tuple
            or not all(type(item) is int for item in path_ids)
            or not all(type(item) is str for item in path_names)
            or not all(type(item) is int for item in type_ids)
        ):
            raise TypeError("cache group has invalid fields")
        if group_id in result:
            raise ValueError(f"duplicate cached market group {group_id}")
        result[group_id] = DerivedMarketGroup(
            path_ids=cast(tuple[int, ...], path_ids),
            path_names=cast(tuple[str, ...], path_names),
            type_ids=cast(tuple[int, ...], type_ids),
        )
    return result
