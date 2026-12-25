PRAGMA foreign_keys = ON;
PRAGMA user_version = 1;

CREATE TABLE release_metadata (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    release_id TEXT NOT NULL,
    build_number INTEGER NOT NULL CHECK (build_number >= 0),
    tenant TEXT NOT NULL,
    source_content_hash TEXT NOT NULL,
    supported_release_id TEXT NOT NULL,
    supported_build_number INTEGER NOT NULL,
    model_version INTEGER NOT NULL,
    derivation_version INTEGER NOT NULL,
    imported_at TEXT NOT NULL
) STRICT;

CREATE TABLE dataset_schemas (
    dataset TEXT PRIMARY KEY,
    schema_json TEXT NOT NULL CHECK (json_valid(schema_json)),
    schema_hash TEXT NOT NULL
) STRICT;

CREATE TABLE market_groups (
    market_group_id INTEGER PRIMARY KEY,
    parent_group_id INTEGER REFERENCES market_groups(market_group_id)
        DEFERRABLE INITIALLY DEFERRED,
    has_types INTEGER NOT NULL CHECK (has_types IN (0, 1)),
    icon_id INTEGER,
    description_present INTEGER NOT NULL CHECK (description_present IN (0, 1))
) STRICT;

CREATE TABLE market_group_translations (
    market_group_id INTEGER NOT NULL REFERENCES market_groups(market_group_id),
    language TEXT NOT NULL
        CHECK (language IN ('en', 'de', 'fr', 'ja', 'ru', 'zh', 'es', 'ko')),
    name TEXT NOT NULL,
    description TEXT,
    PRIMARY KEY (market_group_id, language)
) STRICT;

CREATE TABLE market_group_paths (
    market_group_id INTEGER NOT NULL REFERENCES market_groups(market_group_id),
    position INTEGER NOT NULL CHECK (position >= 0),
    ancestor_group_id INTEGER NOT NULL REFERENCES market_groups(market_group_id),
    PRIMARY KEY (market_group_id, position),
    UNIQUE (market_group_id, ancestor_group_id)
) STRICT;

CREATE TABLE types (
    type_id INTEGER PRIMARY KEY,
    group_id INTEGER NOT NULL,
    base_price REAL,
    capacity REAL,
    faction_id INTEGER,
    graphic_id INTEGER,
    icon_id INTEGER,
    is_dynamic_type INTEGER CHECK (is_dynamic_type IN (0, 1)),
    is_repackable INTEGER CHECK (is_repackable IN (0, 1)),
    market_group_id INTEGER REFERENCES market_groups(market_group_id),
    mass REAL,
    meta_group_id INTEGER,
    meta_level INTEGER,
    packaged_volume REAL,
    portion_size INTEGER,
    published INTEGER CHECK (published IN (0, 1)),
    race_id INTEGER,
    radius REAL,
    ship_tree_group_id INTEGER,
    sound_id INTEGER,
    tech_level INTEGER,
    variation_parent_type_id INTEGER,
    volume REAL,
    description_present INTEGER NOT NULL CHECK (description_present IN (0, 1))
) STRICT;

CREATE TABLE type_translations (
    type_id INTEGER NOT NULL REFERENCES types(type_id),
    language TEXT NOT NULL
        CHECK (language IN ('en', 'de', 'fr', 'ja', 'ru', 'zh', 'es', 'ko')),
    name TEXT NOT NULL,
    description TEXT,
    PRIMARY KEY (type_id, language)
) STRICT;

CREATE INDEX types_published_type ON types(published, type_id);
CREATE INDEX types_market_group_published
    ON types(market_group_id, published, type_id);
CREATE INDEX market_group_paths_ancestor
    ON market_group_paths(ancestor_group_id, market_group_id);
