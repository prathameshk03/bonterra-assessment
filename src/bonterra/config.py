"""Application configuration for local database storage."""

from __future__ import annotations

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "bonterra.sqlite3"
DATABASE_PATH_ENV = "BONTERRA_DB_PATH"
STAFF_ID_ENV = "BONTERRA_STAFF_ID"
SQLITE_BUSY_TIMEOUT_MS = 5_000


def get_database_path(path: str | Path | None = None) -> Path:
    """Return the configured database path, resolved to an absolute path."""
    if path is not None:
        return Path(path).expanduser().resolve()

    configured_path = os.environ.get(DATABASE_PATH_ENV)
    if configured_path:
        return Path(configured_path).expanduser().resolve()

    return DEFAULT_DATABASE_PATH
