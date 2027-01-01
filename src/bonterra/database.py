"""SQLite connection and schema setup."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bonterra.config import SQLITE_BUSY_TIMEOUT_MS, get_database_path


SCHEMA = """
CREATE TABLE IF NOT EXISTS nonprofit (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS staff (
    id TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('Case Worker', 'Program Manager', 'Finance Staff')),
    created_at TEXT NOT NULL,
    UNIQUE (id, nonprofit_id),
    FOREIGN KEY (nonprofit_id) REFERENCES nonprofit (id)
);

CREATE TABLE IF NOT EXISTS participant (
    id TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    created_at TEXT NOT NULL,
    UNIQUE (id, nonprofit_id),
    FOREIGN KEY (nonprofit_id) REFERENCES nonprofit (id)
);

CREATE TABLE IF NOT EXISTS fund (
    id TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    allocation_cents INTEGER NOT NULL
        CHECK (typeof(allocation_cents) = 'integer' AND allocation_cents >= 0),
    created_at TEXT NOT NULL,
    UNIQUE (id, nonprofit_id),
    FOREIGN KEY (nonprofit_id) REFERENCES nonprofit (id)
);

CREATE TABLE IF NOT EXISTS request (
    id TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL,
    participant_id TEXT NOT NULL,
    fund_id TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK (length(trim(purpose)) > 0),
    amount_cents INTEGER NOT NULL
        CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    status TEXT NOT NULL CHECK (status IN ('Pending', 'Approved', 'Rejected', 'Paid')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    approved_by TEXT,
    approved_at TEXT,
    rejected_by TEXT,
    rejected_at TEXT,
    UNIQUE (id, nonprofit_id),
    FOREIGN KEY (participant_id, nonprofit_id)
        REFERENCES participant (id, nonprofit_id),
    FOREIGN KEY (fund_id, nonprofit_id)
        REFERENCES fund (id, nonprofit_id),
    FOREIGN KEY (created_by, nonprofit_id)
        REFERENCES staff (id, nonprofit_id),
    FOREIGN KEY (approved_by, nonprofit_id)
        REFERENCES staff (id, nonprofit_id),
    FOREIGN KEY (rejected_by, nonprofit_id)
        REFERENCES staff (id, nonprofit_id)
);

CREATE TABLE IF NOT EXISTS payment (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    nonprofit_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL
        CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    recorded_by TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    FOREIGN KEY (request_id, nonprofit_id)
        REFERENCES request (id, nonprofit_id),
    FOREIGN KEY (recorded_by, nonprofit_id)
        REFERENCES staff (id, nonprofit_id)
);

-- The service layer must insert only full payments, matching request.amount_cents.
-- SQLite CHECK constraints cannot directly compare a value with its parent row.

CREATE TRIGGER IF NOT EXISTS request_submission_fields_immutable
BEFORE UPDATE OF id, nonprofit_id, participant_id, fund_id, purpose,
                 amount_cents, created_by, created_at
ON request
BEGIN
    SELECT RAISE(ABORT, 'submitted request fields are immutable');
END;

CREATE INDEX IF NOT EXISTS idx_participant_nonprofit_name
    ON participant (nonprofit_id, name, id);
CREATE INDEX IF NOT EXISTS idx_fund_nonprofit_name
    ON fund (nonprofit_id, name, id);
CREATE INDEX IF NOT EXISTS idx_request_fund_status
    ON request (fund_id, status);
"""


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with integrity settings enabled."""
    database_path = get_database_path(path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        database_path,
        timeout=SQLITE_BUSY_TIMEOUT_MS / 1_000,
        isolation_level="DEFERRED",
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
    return connection


def initialize_database(path: str | Path | None = None) -> Path:
    """Create the schema if needed without clearing or seeding existing data."""
    database_path = get_database_path(path)
    connection = connect(database_path)
    try:
        connection.executescript(SCHEMA)
    finally:
        connection.close()
    return database_path
