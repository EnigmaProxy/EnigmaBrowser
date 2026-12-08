-- EnigmaBrowser local store, schema version 1.
-- Shared by the Python SDK/CLI and the Desktop Manager. Secrets (proxy passwords,
-- provider API keys) are NEVER stored here: they live in the OS credential store.
-- Statements must be idempotent (IF NOT EXISTS); migrations append new files.

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proxies (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    scheme      TEXT NOT NULL CHECK (scheme IN ('http', 'https', 'socks5')),
    host        TEXT NOT NULL,
    port        INTEGER NOT NULL CHECK (port BETWEEN 1 AND 65535),
    username    TEXT,
    has_password INTEGER NOT NULL DEFAULT 0,
    provider    TEXT,
    provider_meta TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL UNIQUE,
    folder           TEXT NOT NULL DEFAULT '',
    tags             TEXT NOT NULL DEFAULT '[]',
    notes            TEXT NOT NULL DEFAULT '',
    proxy_id         TEXT REFERENCES proxies(id) ON DELETE SET NULL,
    settings         TEXT NOT NULL DEFAULT '{}',
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    last_launched_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_profiles_folder ON profiles(folder);

CREATE TABLE IF NOT EXISTS activity_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    level      TEXT NOT NULL CHECK (level IN ('debug', 'info', 'warning', 'error')),
    category   TEXT NOT NULL,
    message    TEXT NOT NULL,
    profile_id TEXT,
    source     TEXT NOT NULL DEFAULT 'sdk'
);

CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity_log(ts);
