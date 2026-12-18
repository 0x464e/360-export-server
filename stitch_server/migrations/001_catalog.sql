CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE roots (
    id TEXT PRIMARY KEY,
    identity TEXT NOT NULL,
    healthy INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE sources (
    id INTEGER PRIMARY KEY,
    root TEXT NOT NULL REFERENCES roots(id),
    path TEXT NOT NULL,
    kind TEXT NOT NULL,
    identity TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    stable_since REAL NOT NULL,
    availability TEXT NOT NULL DEFAULT 'present',
    classification TEXT NOT NULL,
    reason TEXT NOT NULL,
    companions TEXT NOT NULL DEFAULT '[]',
    disposition TEXT NOT NULL DEFAULT 'pending',
    evidence TEXT,
    UNIQUE (root, path)
);
CREATE TABLE workers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    secret_hash TEXT,
    capabilities TEXT NOT NULL DEFAULT '{}',
    last_seen REAL,
    paused INTEGER NOT NULL DEFAULT 0,
    draining INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY,
    source INTEGER NOT NULL REFERENCES sources(id),
    revision INTEGER NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    plan TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued',
    created REAL NOT NULL,
    next_run REAL NOT NULL,
    message TEXT,
    attempt TEXT,
    batch TEXT NOT NULL
);
CREATE UNIQUE INDEX one_active_job ON jobs(source) WHERE state IN ('queued','running','validating','publishing');
CREATE INDEX pending_jobs ON jobs(state, next_run);
CREATE TABLE attempts (
    id TEXT PRIMARY KEY,
    job INTEGER NOT NULL REFERENCES jobs(id),
    worker TEXT NOT NULL REFERENCES workers(id),
    token TEXT NOT NULL,
    lease REAL NOT NULL,
    started REAL NOT NULL,
    ended REAL,
    progress REAL NOT NULL DEFAULT 0,
    progress_at REAL,
    route TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'running',
    digest TEXT,
    bytes INTEGER,
    message TEXT
);
CREATE TABLE publications (
    id INTEGER PRIMARY KEY,
    source INTEGER NOT NULL REFERENCES sources(id),
    revision INTEGER NOT NULL,
    job INTEGER REFERENCES jobs(id),
    path TEXT NOT NULL,
    path_key TEXT NOT NULL,
    stage TEXT,
    digest TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    state TEXT NOT NULL,
    ownership TEXT NOT NULL,
    identity TEXT,
    created REAL NOT NULL,
    UNIQUE (source, revision),
    UNIQUE (path_key)
);
