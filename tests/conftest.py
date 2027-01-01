"""Shared test configuration for the src-layout package."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest


SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from scripts.reset_db import reset_database


@pytest.fixture
def seeded_database(tmp_path: Path) -> Path:
    """Return a temporary file-backed database with predictable exercise fixtures."""
    return reset_database(tmp_path / "bonterra-test.sqlite3")
