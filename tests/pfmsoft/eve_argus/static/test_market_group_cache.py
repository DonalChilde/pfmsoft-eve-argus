"""Tests for the derived market-group cache boundary."""

from pathlib import Path

from diskcache_oxide import Cache

from pfmsoft.eve_argus.static.derived_market_groups import (
    DerivedMarketGroup,
    derive_market_group_source,
)
from pfmsoft.eve_argus.static.market_group_cache import (
    DiskMarketGroupCache,
    MarketGroupCacheSource,
    open_market_group_cache,
)


def _source(groups: dict[int, DerivedMarketGroup]) -> MarketGroupCacheSource:
    return derive_market_group_source(
        tenant="tranquility", release_id="release-a", groups=groups
    )


def test_disk_cache_round_trips_versioned_groups(tmp_path: Path) -> None:
    """Store nested tuples and Decimals through the real cache boundary."""
    groups = {
        1: DerivedMarketGroup(
            path_ids=(1,),
            path_names=("Root",),
            type_ids=(34, 35),
        )
    }
    cache = DiskMarketGroupCache(tmp_path / "market-groups")

    assert cache.store(_source(groups), groups)
    assert cache.load(_source(groups)) == groups

    cache.close()


def test_shared_cache_root_uses_named_subcache(tmp_path: Path) -> None:
    """Keep all future Argus caches below one registered root."""
    root = tmp_path / "cache"

    with open_market_group_cache(root) as cache:
        assert cache.directory == root / "derived-market-groups"

    assert root.is_dir()


def test_disk_cache_treats_malformed_value_as_miss(tmp_path: Path) -> None:
    """Delete a decodable but invalid entry instead of returning bad data."""
    groups = {1: DerivedMarketGroup(path_ids=(1,), path_names=("Root",), type_ids=())}
    source = _source(groups)
    cache = DiskMarketGroupCache(tmp_path / "market-groups")
    assert cache.store(source, groups)
    with Cache(cache.directory) as backend:
        backend.set(source.key, {"format": 999})

    assert cache.load(source) is None
    assert backend.get(source.key) is None

    cache.close()


def test_source_identity_changes_with_derived_content() -> None:
    """Do not reuse a cache entry when same-release derived data changes."""
    first = {1: DerivedMarketGroup(path_ids=(1,), path_names=("Old",), type_ids=())}
    second = {1: DerivedMarketGroup(path_ids=(1,), path_names=("New",), type_ids=())}

    assert _source(first).content_hash != _source(second).content_hash
    assert _source(first).key != _source(second).key
