PRAGMA foreign_keys = ON;
PRAGMA user_version = 2;

CREATE TABLE releases (
    generation_id TEXT PRIMARY KEY,
    release_id TEXT NOT NULL,
    build_number INTEGER NOT NULL,
    tenant TEXT NOT NULL,
    database_path TEXT NOT NULL UNIQUE,
    source_content_hash TEXT NOT NULL,
    imported_at TEXT NOT NULL
) STRICT;

CREATE TABLE active_release (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    generation_id TEXT NOT NULL REFERENCES releases(generation_id)
) STRICT;

CREATE TABLE import_reports (
    import_id TEXT PRIMARY KEY,
    generation_id TEXT REFERENCES releases(generation_id),
    source_release_id TEXT,
    source_build_number INTEGER,
    tenant TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('in_progress', 'completed', 'failed')),
    error_message TEXT,
    retired_generation_id TEXT
) STRICT;

CREATE TABLE import_dataset_reports (
    import_id TEXT NOT NULL REFERENCES import_reports(import_id),
    dataset TEXT NOT NULL,
    record_count INTEGER NOT NULL CHECK (record_count >= 0),
    english_fallback_count INTEGER NOT NULL CHECK (english_fallback_count >= 0),
    undefined_fallback_count INTEGER NOT NULL CHECK (undefined_fallback_count >= 0),
    PRIMARY KEY (import_id, dataset)
) STRICT;

CREATE TABLE import_fallbacks (
    import_id TEXT NOT NULL REFERENCES import_reports(import_id),
    dataset TEXT NOT NULL,
    record_key TEXT NOT NULL,
    field_path TEXT NOT NULL,
    requested_language TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('english', 'undefined')),
    PRIMARY KEY (import_id, dataset, record_key, field_path, requested_language)
) STRICT;
