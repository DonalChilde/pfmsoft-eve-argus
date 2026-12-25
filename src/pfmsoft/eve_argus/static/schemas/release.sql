PRAGMA foreign_keys = ON;
PRAGMA user_version = 6;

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

CREATE TABLE industry_activities (
    activity_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL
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

CREATE TABLE categories (
    category_id INTEGER PRIMARY KEY,
    icon_id INTEGER,
    published INTEGER NOT NULL CHECK (published IN (0, 1))
) STRICT;

CREATE TABLE category_translations (
    category_id INTEGER NOT NULL REFERENCES categories(category_id),
    language TEXT NOT NULL
        CHECK (language IN ('en', 'de', 'fr', 'ja', 'ru', 'zh', 'es', 'ko')),
    name TEXT NOT NULL,
    PRIMARY KEY (category_id, language)
) STRICT;

CREATE TABLE groups (
    group_id INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(category_id)
        DEFERRABLE INITIALLY DEFERRED,
    anchorable INTEGER CHECK (anchorable IN (0, 1)),
    anchored INTEGER CHECK (anchored IN (0, 1)),
    fittable_non_singleton INTEGER CHECK (fittable_non_singleton IN (0, 1)),
    icon_id INTEGER,
    published INTEGER CHECK (published IN (0, 1)),
    use_base_price INTEGER CHECK (use_base_price IN (0, 1))
) STRICT;

CREATE TABLE group_translations (
    group_id INTEGER NOT NULL REFERENCES groups(group_id),
    language TEXT NOT NULL
        CHECK (language IN ('en', 'de', 'fr', 'ja', 'ru', 'zh', 'es', 'ko')),
    name TEXT NOT NULL,
    PRIMARY KEY (group_id, language)
) STRICT;

CREATE TABLE meta_groups (
    meta_group_id INTEGER PRIMARY KEY,
    color_r REAL,
    color_g REAL,
    color_b REAL,
    icon_id INTEGER,
    icon_suffix TEXT,
    description_present INTEGER NOT NULL CHECK (description_present IN (0, 1)),
    CHECK ((color_r IS NULL AND color_g IS NULL AND color_b IS NULL)
        OR (color_r IS NOT NULL AND color_g IS NOT NULL AND color_b IS NOT NULL))
) STRICT;

CREATE TABLE meta_group_translations (
    meta_group_id INTEGER NOT NULL REFERENCES meta_groups(meta_group_id),
    language TEXT NOT NULL
        CHECK (language IN ('en', 'de', 'fr', 'ja', 'ru', 'zh', 'es', 'ko')),
    name TEXT NOT NULL,
    description TEXT,
    PRIMARY KEY (meta_group_id, language)
) STRICT;

CREATE TABLE regions (
    region_id INTEGER PRIMARY KEY,
    constellation_ids TEXT NOT NULL CHECK (json_valid(constellation_ids) AND json_type(constellation_ids) = 'array'),
    faction_id INTEGER,
    nebula_id INTEGER NOT NULL,
    position_x REAL NOT NULL,
    position_y REAL NOT NULL,
    position_z REAL NOT NULL,
    wormhole_class_id INTEGER,
    description_present INTEGER NOT NULL CHECK (description_present IN (0, 1))
) STRICT;

CREATE TABLE region_translations (
    region_id INTEGER NOT NULL REFERENCES regions(region_id),
    language TEXT NOT NULL
        CHECK (language IN ('en', 'de', 'fr', 'ja', 'ru', 'zh', 'es', 'ko')),
    name TEXT NOT NULL,
    description TEXT,
    PRIMARY KEY (region_id, language)
) STRICT;

CREATE TABLE solar_systems (
    solar_system_id INTEGER PRIMARY KEY,
    constellation_id INTEGER NOT NULL,
    region_id INTEGER NOT NULL REFERENCES regions(region_id) DEFERRABLE INITIALLY DEFERRED,
    border INTEGER CHECK (border IN (0, 1)),
    corridor INTEGER CHECK (corridor IN (0, 1)),
    disallowed_anchor_categories TEXT CHECK (disallowed_anchor_categories IS NULL OR (json_valid(disallowed_anchor_categories) AND json_type(disallowed_anchor_categories) = 'array')),
    disallowed_anchor_groups TEXT CHECK (disallowed_anchor_groups IS NULL OR (json_valid(disallowed_anchor_groups) AND json_type(disallowed_anchor_groups) = 'array')),
    faction_id INTEGER,
    fringe INTEGER CHECK (fringe IN (0, 1)),
    hub INTEGER CHECK (hub IN (0, 1)),
    international INTEGER CHECK (international IN (0, 1)),
    luminosity REAL,
    planet_ids TEXT NOT NULL CHECK (json_valid(planet_ids) AND json_type(planet_ids) = 'array'),
    position_x REAL NOT NULL,
    position_y REAL NOT NULL,
    position_z REAL NOT NULL,
    position_2d_x REAL,
    position_2d_y REAL,
    radius REAL NOT NULL,
    regional INTEGER CHECK (regional IN (0, 1)),
    security_class TEXT,
    security_status REAL NOT NULL,
    star_id INTEGER,
    stargate_ids TEXT NOT NULL CHECK (json_valid(stargate_ids) AND json_type(stargate_ids) = 'array'),
    visual_effect TEXT,
    wormhole_class_id INTEGER,
    CHECK ((position_2d_x IS NULL) = (position_2d_y IS NULL))
) STRICT;

CREATE TABLE solar_system_translations (
    solar_system_id INTEGER NOT NULL REFERENCES solar_systems(solar_system_id),
    language TEXT NOT NULL
        CHECK (language IN ('en', 'de', 'fr', 'ja', 'ru', 'zh', 'es', 'ko')),
    name TEXT NOT NULL,
    PRIMARY KEY (solar_system_id, language)
) STRICT;

CREATE TABLE types (
    type_id INTEGER PRIMARY KEY,
    group_id INTEGER NOT NULL REFERENCES groups(group_id) DEFERRABLE INITIALLY DEFERRED,
    base_price REAL,
    capacity REAL,
    faction_id INTEGER,
    graphic_id INTEGER,
    icon_id INTEGER,
    is_dynamic_type INTEGER CHECK (is_dynamic_type IN (0, 1)),
    is_repackable INTEGER CHECK (is_repackable IN (0, 1)),
    market_group_id INTEGER REFERENCES market_groups(market_group_id),
    mass REAL,
    meta_group_id INTEGER REFERENCES meta_groups(meta_group_id)
        DEFERRABLE INITIALLY DEFERRED,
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

CREATE TABLE type_materials (
    type_id INTEGER PRIMARY KEY REFERENCES types(type_id) DEFERRABLE INITIALLY DEFERRED,
    randomized_present INTEGER NOT NULL CHECK (randomized_present IN (0, 1))
) STRICT;

CREATE TABLE type_material_fixed (
    type_id INTEGER NOT NULL REFERENCES type_materials(type_id),
    position INTEGER NOT NULL CHECK (position >= 0),
    material_type_id INTEGER NOT NULL REFERENCES types(type_id) DEFERRABLE INITIALLY DEFERRED,
    quantity INTEGER NOT NULL,
    PRIMARY KEY (type_id, position)
) STRICT;

CREATE TABLE type_material_randomized (
    type_id INTEGER NOT NULL REFERENCES type_materials(type_id),
    position INTEGER NOT NULL CHECK (position >= 0),
    material_type_id INTEGER NOT NULL REFERENCES types(type_id) DEFERRABLE INITIALLY DEFERRED,
    quantity_min INTEGER NOT NULL,
    quantity_max INTEGER NOT NULL,
    PRIMARY KEY (type_id, position)
) STRICT;

CREATE TABLE blueprints (
    blueprint_type_id INTEGER PRIMARY KEY REFERENCES types(type_id) DEFERRABLE INITIALLY DEFERRED,
    max_production_limit INTEGER NOT NULL
) STRICT;

CREATE TABLE blueprint_activities (
    blueprint_type_id INTEGER NOT NULL REFERENCES blueprints(blueprint_type_id),
    activity TEXT NOT NULL CHECK (activity IN ('copying', 'invention', 'manufacturing', 'reaction', 'research_material', 'research_time')),
    time INTEGER NOT NULL,
    materials_present INTEGER NOT NULL CHECK (materials_present IN (0, 1)),
    products_present INTEGER NOT NULL CHECK (products_present IN (0, 1)),
    skills_present INTEGER NOT NULL CHECK (skills_present IN (0, 1)),
    PRIMARY KEY (blueprint_type_id, activity)
) STRICT;

CREATE TABLE blueprint_materials (
    blueprint_type_id INTEGER NOT NULL,
    activity TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 0),
    type_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL,
    PRIMARY KEY (blueprint_type_id, activity, position),
    FOREIGN KEY (blueprint_type_id, activity) REFERENCES blueprint_activities(blueprint_type_id, activity)
) STRICT;

CREATE TABLE blueprint_products (
    blueprint_type_id INTEGER NOT NULL,
    activity TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 0),
    type_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL,
    probability REAL,
    PRIMARY KEY (blueprint_type_id, activity, position),
    FOREIGN KEY (blueprint_type_id, activity) REFERENCES blueprint_activities(blueprint_type_id, activity)
) STRICT;

CREATE TABLE blueprint_skills (
    blueprint_type_id INTEGER NOT NULL,
    activity TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 0),
    type_id INTEGER NOT NULL,
    level INTEGER NOT NULL,
    PRIMARY KEY (blueprint_type_id, activity, position),
    FOREIGN KEY (blueprint_type_id, activity) REFERENCES blueprint_activities(blueprint_type_id, activity)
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
