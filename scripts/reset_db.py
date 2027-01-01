"""Create or reset the local database to the predictable exercise fixtures."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from bonterra.database import connect, initialize_database


FIXTURE_TIMESTAMP = "2025-01-01T00:00:00Z"

NONPROFITS = (
    ("cb", "Community Bridge", FIXTURE_TIMESTAMP),
    ("np2", "Nonprofit Two", FIXTURE_TIMESTAMP),
)

STAFF = (
    ("cb_caseworker_1", "cb", "Case Worker", FIXTURE_TIMESTAMP),
    ("cb_manager_1", "cb", "Program Manager", FIXTURE_TIMESTAMP),
    ("cb_finance_1", "cb", "Finance Staff", FIXTURE_TIMESTAMP),
    ("np2_caseworker_1", "np2", "Case Worker", FIXTURE_TIMESTAMP),
    ("np2_manager_1", "np2", "Program Manager", FIXTURE_TIMESTAMP),
    ("np2_finance_1", "np2", "Finance Staff", FIXTURE_TIMESTAMP),
)

PARTICIPANTS = (
    ("cb_participant_1", "cb", "Avery Morgan", FIXTURE_TIMESTAMP),
    ("cb_participant_2", "cb", "Jordan Lee", FIXTURE_TIMESTAMP),
    ("cb_participant_3", "cb", "Riley Carter", FIXTURE_TIMESTAMP),
    ("np2_participant_1", "np2", "Sam Taylor", FIXTURE_TIMESTAMP),
    ("np2_participant_2", "np2", "Casey Brooks", FIXTURE_TIMESTAMP),
    ("np2_participant_3", "np2", "Drew Parker", FIXTURE_TIMESTAMP),
)

FUNDS = (
    ("cb_emergency_fund", "cb", "Emergency Assistance Fund", 1_000_000, FIXTURE_TIMESTAMP),
    ("cb_transport_fund", "cb", "Transportation Support Fund", 250_000, FIXTURE_TIMESTAMP),
    ("np2_emergency_fund", "np2", "Emergency Assistance Fund", 750_000, FIXTURE_TIMESTAMP),
    ("np2_utility_fund", "np2", "Utility Support Fund", 300_000, FIXTURE_TIMESTAMP),
)


def reset_database(path: str | Path | None = None) -> Path:
    """Replace business rows with synthetic fixtures while preserving schema."""
    database_path = initialize_database(path)
    connection = connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        for table in ("payment", "request", "participant", "fund", "staff", "nonprofit"):
            connection.execute(f"DELETE FROM {table}")
        connection.executemany(
            "INSERT INTO nonprofit (id, name, created_at) VALUES (?, ?, ?)",
            NONPROFITS,
        )
        connection.executemany(
            "INSERT INTO staff (id, nonprofit_id, role, created_at) VALUES (?, ?, ?, ?)",
            STAFF,
        )
        connection.executemany(
            "INSERT INTO participant (id, nonprofit_id, name, created_at) VALUES (?, ?, ?, ?)",
            PARTICIPANTS,
        )
        connection.executemany(
            "INSERT INTO fund (id, nonprofit_id, name, allocation_cents, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            FUNDS,
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return database_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db-path",
        type=Path,
        help="database file path (defaults to BONTERRA_DB_PATH or data/bonterra.sqlite3)",
    )
    args = parser.parse_args()
    path = reset_database(args.db_path)
    print(f"Reset synthetic database at {path}")


if __name__ == "__main__":
    main()
