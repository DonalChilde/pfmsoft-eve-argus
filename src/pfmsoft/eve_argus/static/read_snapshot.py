"""Release-pinned, read-only queries over the Argus-owned static database."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from pfmsoft.eve_argus.models.types import Language
from pfmsoft.eve_argus.settings import EveArgusSettings
from pfmsoft.eve_argus.static.database import open_database
from pfmsoft.eve_argus.static.models import (
    LANGUAGES,
    CategoryRecord,
    GroupRecord,
    MarketGroupRecord,
    MetaGroupColor,
    MetaGroupRecord,
    TypeRecord,
)
from pfmsoft.eve_argus.static.settings import StaticSettings, validate_tenant


def _optional_bool(value: int | None) -> bool | None:
    return None if value is None else bool(value)


def _type_record(row: sqlite3.Row) -> TypeRecord:
    return TypeRecord(
        type_id=row["type_id"],
        group_id=row["group_id"],
        name=row["name"],
        description=row["description"],
        base_price=row["base_price"],
        capacity=row["capacity"],
        faction_id=row["faction_id"],
        graphic_id=row["graphic_id"],
        icon_id=row["icon_id"],
        is_dynamic_type=None
        if row["is_dynamic_type"] is None
        else bool(row["is_dynamic_type"]),
        is_repackable=None
        if row["is_repackable"] is None
        else bool(row["is_repackable"]),
        market_group_id=row["market_group_id"],
        mass=row["mass"],
        meta_group_id=row["meta_group_id"],
        meta_level=row["meta_level"],
        packaged_volume=row["packaged_volume"],
        portion_size=row["portion_size"],
        published=None if row["published"] is None else bool(row["published"]),
        race_id=row["race_id"],
        radius=row["radius"],
        ship_tree_group_id=row["ship_tree_group_id"],
        sound_id=row["sound_id"],
        tech_level=row["tech_level"],
        variation_parent_type_id=row["variation_parent_type_id"],
        volume=row["volume"],
    )


def _group_record(row: sqlite3.Row) -> MarketGroupRecord:
    return MarketGroupRecord(
        market_group_id=row["market_group_id"],
        parent_group_id=row["parent_group_id"],
        has_types=bool(row["has_types"]),
        icon_id=row["icon_id"],
        name=row["name"],
        description=row["description"],
    )


@dataclass(slots=True, kw_only=True)
class ArgusSnapshot:
    """One immutable generation and one captured application language.

    Instances are owned by ``open_static_snapshot``. They must not be used
    after its context closes. No dynamic database or source handle is exposed.
    """

    generation_id: str
    release_id: str
    database: Path
    _language: Language
    _connection: sqlite3.Connection
    _closed: bool = False

    def _check(self) -> None:
        if self._closed:
            raise RuntimeError("Static snapshot is closed")

    def _resolve_language(self, language: Language | None) -> Language:
        self._check()
        resolved = self._language if language is None else language
        if resolved not in LANGUAGES:
            raise ValueError(f"Unsupported static language: {resolved}")
        return resolved

    def _require_type_datasets(self, dataset: str) -> None:
        self._check()
        if self._connection.execute("PRAGMA user_version").fetchone()[0] < 2:
            raise LookupError(
                f"Static dataset {dataset} is unavailable in generation "
                f"{self.generation_id}; import a newer generation."
            )

    def categories(
        self, *, language: Language | None = None
    ) -> dict[int, CategoryRecord]:
        """Read localized categories keyed by their source IDs."""
        selected = self._resolve_language(language)
        self._require_type_datasets("categories")
        return {
            row["category_id"]: CategoryRecord(
                category_id=row["category_id"],
                name=row["name"],
                icon_id=row["icon_id"],
                published=bool(row["published"]),
            )
            for row in self._connection.execute(
                "SELECT c.*, l.name FROM categories c "
                "JOIN category_translations l USING (category_id) "
                "WHERE l.language=? ORDER BY c.category_id",
                (selected,),
            )
        }

    def groups(self, *, language: Language | None = None) -> dict[int, GroupRecord]:
        """Read localized inventory groups keyed by their source IDs."""
        selected = self._resolve_language(language)
        self._require_type_datasets("groups")
        return {
            row["group_id"]: GroupRecord(
                group_id=row["group_id"],
                category_id=row["category_id"],
                name=row["name"],
                icon_id=row["icon_id"],
                anchorable=_optional_bool(row["anchorable"]),
                anchored=_optional_bool(row["anchored"]),
                fittable_non_singleton=_optional_bool(row["fittable_non_singleton"]),
                published=_optional_bool(row["published"]),
                use_base_price=_optional_bool(row["use_base_price"]),
            )
            for row in self._connection.execute(
                "SELECT g.*, l.name FROM groups g "
                "JOIN group_translations l USING (group_id) "
                "WHERE l.language=? ORDER BY g.group_id",
                (selected,),
            )
        }

    def meta_groups(
        self, *, language: Language | None = None
    ) -> dict[int, MetaGroupRecord]:
        """Read localized meta groups keyed by their source IDs."""
        selected = self._resolve_language(language)
        self._require_type_datasets("metaGroups")
        return {
            row["meta_group_id"]: MetaGroupRecord(
                meta_group_id=row["meta_group_id"],
                name=row["name"],
                description=row["description"],
                icon_id=row["icon_id"],
                icon_suffix=row["icon_suffix"],
                color=(
                    None
                    if row["color_r"] is None
                    else MetaGroupColor(
                        r=row["color_r"], g=row["color_g"], b=row["color_b"]
                    )
                ),
            )
            for row in self._connection.execute(
                "SELECT g.*, l.name, l.description FROM meta_groups g "
                "JOIN meta_group_translations l USING (meta_group_id) "
                "WHERE l.language=? ORDER BY g.meta_group_id",
                (selected,),
            )
        }

    def type(self, type_id: int, *, language: Language | None = None) -> TypeRecord:
        """Read a complete localized type, or raise LookupError."""
        selected = self._resolve_language(language)
        row = self._connection.execute(
            "SELECT t.*, l.name, l.description FROM types t "
            "JOIN type_translations l USING (type_id) "
            "WHERE t.type_id=? AND l.language=?",
            (type_id, selected),
        ).fetchone()
        if row is None:
            raise LookupError(f"Unknown static type: {type_id}")
        return _type_record(row)

    def types(
        self, *, published: bool | None = None, language: Language | None = None
    ) -> dict[int, TypeRecord]:
        """Read ID-keyed records, filtering publication in SQL when requested."""
        selected = self._resolve_language(language)
        if published is not None and type(published) is not bool:
            raise ValueError("published must be bool or None")
        condition = "" if published is None else "AND t.published=?"
        parameters = (selected,) if published is None else (selected, published)
        return {
            row["type_id"]: _type_record(row)
            for row in self._connection.execute(
                "SELECT t.*, l.name, l.description FROM types t "
                "JOIN type_translations l USING (type_id) "
                f"WHERE l.language=? {condition} ORDER BY t.type_id",
                parameters,
            )
        }

    def market_group(
        self, group_id: int, *, language: Language | None = None
    ) -> MarketGroupRecord:
        """Read one complete localized market group, or raise LookupError."""
        selected = self._resolve_language(language)
        row = self._connection.execute(
            "SELECT g.*, l.name, l.description FROM market_groups g "
            "JOIN market_group_translations l USING (market_group_id) "
            "WHERE g.market_group_id=? AND l.language=?",
            (group_id, selected),
        ).fetchone()
        if row is None:
            raise LookupError(f"Unknown static market group: {group_id}")
        return _group_record(row)

    def market_groups(
        self, *, language: Language | None = None
    ) -> dict[int, MarketGroupRecord]:
        """Read complete market groups keyed by their native IDs."""
        selected = self._resolve_language(language)
        return {
            row["market_group_id"]: _group_record(row)
            for row in self._connection.execute(
                "SELECT g.*, l.name, l.description FROM market_groups g "
                "JOIN market_group_translations l USING (market_group_id) "
                "WHERE l.language=? ORDER BY g.market_group_id",
                (selected,),
            )
        }

    def published_type_ids(self) -> tuple[int, ...]:
        """Read sorted published IDs without constructing type records."""
        self._check()
        return tuple(
            row[0]
            for row in self._connection.execute(
                "SELECT type_id FROM types WHERE published=1 ORDER BY type_id"
            )
        )

    def resolve_type_market_path(
        self, type_id: int, *, language: Language | None = None
    ) -> tuple[tuple[int, ...], tuple[str, ...]] | None:
        """Return root-to-leaf IDs and names, or None for an ungrouped type."""
        selected = self._resolve_language(language)
        group_id = self.type(type_id, language=selected).market_group_id
        if group_id is None:
            return None
        return self.market_group_path(group_id, language=selected)

    def market_group_path(
        self, group_id: int, *, language: Language | None = None
    ) -> tuple[tuple[int, ...], tuple[str, ...]]:
        """Read a group's precomputed root-to-leaf IDs and localized names."""
        selected = self._resolve_language(language)
        self.market_group(group_id, language=selected)
        rows = tuple(
            self._connection.execute(
                "SELECT p.ancestor_group_id, l.name FROM market_group_paths p "
                "JOIN market_group_translations l "
                "ON l.market_group_id=p.ancestor_group_id "
                "WHERE p.market_group_id=? AND l.language=? ORDER BY p.position",
                (group_id, selected),
            )
        )
        if not rows:
            raise ValueError(f"Missing derived market path for group {group_id}")
        return tuple(row[0] for row in rows), tuple(row[1] for row in rows)

    def market_group_type_ids(
        self, group_id: int, *, descendants: bool = False
    ) -> tuple[int, ...]:
        """Read sorted published IDs for a group, optionally including descendants."""
        self._check()
        if type(descendants) is not bool:
            raise ValueError("descendants must be bool")
        self.market_group(group_id)
        if descendants:
            query = (
                "SELECT t.type_id FROM types t JOIN market_group_paths p "
                "ON p.market_group_id=t.market_group_id "
                "WHERE p.ancestor_group_id=? AND t.published=1 ORDER BY t.type_id"
            )
        else:
            query = (
                "SELECT type_id FROM types WHERE market_group_id=? "
                "AND published=1 ORDER BY type_id"
            )
        return tuple(row[0] for row in self._connection.execute(query, (group_id,)))


@contextmanager
def open_static_snapshot(settings: EveArgusSettings) -> Generator[ArgusSnapshot]:
    """Capture the active generation without creating files or taking write locks."""
    paths = StaticSettings.from_application(settings)
    if not paths.catalog.is_file():
        raise FileNotFoundError(f"Static catalog does not exist: {paths.catalog}")
    with open_database(paths.catalog) as catalog:
        release = catalog.execute(
            "SELECT r.* FROM releases r JOIN active_release a USING (generation_id)"
        ).fetchone()
        if release is None:
            raise LookupError("No active Argus static release")
    validate_tenant(settings, tenant=release["tenant"])
    database = paths.releases / release["database_path"]
    with open_database(database) as connection:
        snapshot = ArgusSnapshot(
            generation_id=release["generation_id"],
            release_id=release["release_id"],
            database=database,
            _language=settings.language,
            _connection=connection,
        )
        try:
            yield snapshot
        finally:
            snapshot._closed = True
