ALTER TABLE publications ADD COLUMN media_info TEXT;
ALTER TABLE publications ADD COLUMN removed REAL;
CREATE TABLE removal_previews (
    token_hash TEXT PRIMARY KEY,
    outputs TEXT NOT NULL,
    expires REAL NOT NULL
);
CREATE TABLE immich_scans (
    batch TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_run REAL NOT NULL,
    updated REAL NOT NULL
);
