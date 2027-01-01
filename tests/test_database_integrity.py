"""Focused SQLite schema integrity checks using file-backed databases."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from bonterra.database import connect, initialize_database


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    path = tmp_path / "integrity.sqlite3"
    initialize_database(path)
    connection = connect(path)
    try:
        connection.executemany(
            "INSERT INTO nonprofit (id, name, created_at) VALUES (?, ?, ?)",
            [
                ("cb", "Community Bridge", "2025-01-01T00:00:00Z"),
                ("np2", "Nonprofit Two", "2025-01-01T00:00:00Z"),
            ],
        )
        connection.executemany(
            "INSERT INTO staff (id, nonprofit_id, role, created_at) VALUES (?, ?, ?, ?)",
            [
                ("cb_finance", "cb", "Finance Staff", "2025-01-01T00:00:00Z"),
                ("np2_finance", "np2", "Finance Staff", "2025-01-01T00:00:00Z"),
                ("cb_caseworker", "cb", "Case Worker", "2025-01-01T00:00:00Z"),
            ],
        )
        connection.execute(
            "INSERT INTO participant (id, nonprofit_id, name, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("cb_participant", "cb", "Avery Morgan", "2025-01-01T00:00:00Z"),
        )
        connection.execute(
            "INSERT INTO fund (id, nonprofit_id, name, allocation_cents, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("cb_fund", "cb", "Emergency Fund", 100_000, "2025-01-01T00:00:00Z"),
        )
        connection.execute(
            "INSERT INTO request "
            "(id, nonprofit_id, participant_id, fund_id, purpose, amount_cents, "
            "status, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "cb_request",
                "cb",
                "cb_participant",
                "cb_fund",
                "Rent assistance",
                12_345,
                "Approved",
                "cb_caseworker",
                "2025-01-01T00:00:00Z",
            ),
        )
        connection.commit()
    finally:
        connection.close()
    return path


def insert_payment(
    connection: sqlite3.Connection,
    *,
    payment_id: str = "payment_1",
    request_id: str = "cb_request",
    nonprofit_id: str = "cb",
    amount_cents: object = 12_345,
    recorded_by: str = "cb_finance",
) -> None:
    connection.execute(
        "INSERT INTO payment "
        "(id, request_id, nonprofit_id, amount_cents, recorded_by, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            payment_id,
            request_id,
            nonprofit_id,
            amount_cents,
            recorded_by,
            "2025-01-02T00:00:00Z",
        ),
    )


def test_payment_rejects_recorder_from_another_nonprofit(database_path: Path) -> None:
    connection = connect(database_path)
    try:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError) as error:
            insert_payment(connection, recorded_by="np2_finance")
        assert "FOREIGN KEY constraint failed" in str(error.value)
    finally:
        connection.close()


def test_payment_accepts_request_and_recorder_from_same_nonprofit(
    database_path: Path,
) -> None:
    connection = connect(database_path)
    try:
        insert_payment(connection)
        payment = connection.execute(
            "SELECT request_id, nonprofit_id, amount_cents, recorded_by FROM payment"
        ).fetchone()
        assert tuple(payment) == ("cb_request", "cb", 12_345, "cb_finance")
    finally:
        connection.close()


def test_payment_request_id_remains_unique(database_path: Path) -> None:
    connection = connect(database_path)
    try:
        insert_payment(connection)
        with pytest.raises(sqlite3.IntegrityError) as error:
            insert_payment(connection, payment_id="payment_2")
        assert "UNIQUE constraint failed" in str(error.value)
    finally:
        connection.close()


@pytest.mark.parametrize("amount_cents", [0, -1, 12_345.5])
def test_payment_amount_must_be_positive_integer_cents(
    database_path: Path,
    amount_cents: object,
) -> None:
    connection = connect(database_path)
    try:
        with pytest.raises(sqlite3.IntegrityError) as error:
            insert_payment(connection, amount_cents=amount_cents)
        message = str(error.value)
        assert "CHECK constraint failed" in message
    finally:
        connection.close()
