CREATE TABLE history_attempt (
    attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
    region_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    completed_at TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('success', 'failure')),
    http_status INTEGER,
    error_message TEXT,
    received_at TEXT,
    expires_at TEXT,
    record_count INTEGER,
    UNIQUE (attempt_id, region_id, type_id),
    CHECK (
        (outcome = 'success' AND received_at IS NOT NULL
         AND expires_at IS NOT NULL AND record_count IS NOT NULL
         AND record_count >= 0 AND error_message IS NULL)
        OR (outcome = 'failure' AND record_count IS NULL)
    )
);
CREATE TABLE history_check (
    region_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    latest_attempt_id INTEGER NOT NULL,
    last_success_id INTEGER,
    data_revision INTEGER NOT NULL DEFAULT 0 CHECK (data_revision >= 0),
    PRIMARY KEY (region_id, type_id),
    FOREIGN KEY (latest_attempt_id, region_id, type_id)
        REFERENCES history_attempt (attempt_id, region_id, type_id),
    FOREIGN KEY (last_success_id, region_id, type_id)
        REFERENCES history_attempt (attempt_id, region_id, type_id)
);
CREATE TABLE history_day (
    region_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    average REAL NOT NULL,
    highest REAL NOT NULL,
    lowest REAL NOT NULL,
    volume INTEGER NOT NULL,
    order_count INTEGER NOT NULL,
    source_attempt_id INTEGER NOT NULL,
    PRIMARY KEY (region_id, type_id, day),
    FOREIGN KEY (region_id, type_id) REFERENCES history_check (region_id, type_id),
    FOREIGN KEY (source_attempt_id, region_id, type_id)
        REFERENCES history_attempt (attempt_id, region_id, type_id)
);
CREATE TABLE history_summary (
    region_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    source_attempt_id INTEGER NOT NULL,
    data_revision INTEGER NOT NULL CHECK (data_revision >= 0),
    algorithm_version TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    missing INTEGER NOT NULL CHECK (missing BETWEEN 0 AND 10),
    highest TEXT NOT NULL,
    average TEXT NOT NULL,
    lowest TEXT NOT NULL,
    order_count INTEGER NOT NULL,
    volume TEXT NOT NULL,
    PRIMARY KEY (region_id, type_id),
    FOREIGN KEY (region_id, type_id) REFERENCES history_check (region_id, type_id),
    FOREIGN KEY (source_attempt_id, region_id, type_id)
        REFERENCES history_attempt (attempt_id, region_id, type_id)
);
CREATE INDEX history_attempt_pair_time
    ON history_attempt (region_id, type_id, completed_at, attempt_id);
CREATE INDEX history_attempt_completed ON history_attempt (completed_at);
CREATE INDEX history_check_latest ON history_check (latest_attempt_id);
CREATE INDEX history_check_success ON history_check (last_success_id);
CREATE INDEX history_day_attempt ON history_day (source_attempt_id);
CREATE INDEX history_summary_attempt ON history_summary (source_attempt_id);
