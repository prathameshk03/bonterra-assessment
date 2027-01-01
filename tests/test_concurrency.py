"""Competing approvals against a shared file-backed SQLite database."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
import sqlite3
from threading import Condition
from time import monotonic

import pytest

from bonterra.config import STAFF_ID_ENV
from bonterra.database import connect
from bonterra.identity import resolve_identity
from bonterra.models.schemas import RequestStatus
from bonterra.services.errors import InsufficientFundsError
from bonterra.services.funds import get_funding_summary
from bonterra.services.requests import approve_request, create_request, get_request


class _ApprovalGate:
    """Coordinate post-totals reads and observe competing write-lock attempts."""

    def __init__(self) -> None:
        self._condition = Condition()
        self._totals_read_count = 0
        self._begin_immediate_count = 0

    def begin_immediate_attempted(self) -> None:
        with self._condition:
            self._begin_immediate_count += 1
            self._condition.notify_all()

    def after_funding_totals(self) -> None:
        with self._condition:
            self._totals_read_count += 1
            self._condition.notify_all()
            deadline = monotonic() + 5
            while (
                self._totals_read_count < 2
                and self._begin_immediate_count < 2
            ):
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError("approval workers did not reach the sync gate")
                self._condition.wait(remaining)


class _ObservedConnection:
    """Forward a SQLite connection while recording approval lock attempts."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        gate: _ApprovalGate,
    ) -> None:
        self.connection = connection
        self.gate = gate

    def execute(self, sql: str, parameters=()):
        if sql.strip().upper() == "BEGIN IMMEDIATE":
            self.gate.begin_immediate_attempted()
        return self.connection.execute(sql, parameters)

    def __getattr__(self, name: str):
        return getattr(self.connection, name)


def test_competing_approvals_cannot_overspend_file_backed_fund(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Serialize approvals after a funding read or expose a missing write lock."""
    monkeypatch.setenv(STAFF_ID_ENV, "cb_caseworker_1")
    case_worker = resolve_identity(seeded_database)
    connection = connect(seeded_database)
    try:
        connection.execute(
            "UPDATE fund SET allocation_cents = 50000 WHERE id = ? AND nonprofit_id = ?",
            ("cb_emergency_fund", "cb"),
        )
        connection.commit()
    finally:
        connection.close()

    requests = [
        create_request(
            case_worker,
            "cb_participant_1",
            "cb_emergency_fund",
            "Concurrent expense",
            Decimal("400.00"),
            seeded_database,
        )
        for _ in range(2)
    ]
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")
    manager = resolve_identity(seeded_database)

    from bonterra.services import requests as request_service

    gate = _ApprovalGate()
    real_connect = request_service.connect
    real_funding_totals = request_service.funding_totals_for_connection
    opened_connections: list[_ObservedConnection] = []

    def observed_connect(path=None) -> _ObservedConnection:
        observed = _ObservedConnection(real_connect(path), gate)
        opened_connections.append(observed)
        return observed

    def synchronized_funding_totals(*args, **kwargs):
        totals = real_funding_totals(*args, **kwargs)
        gate.after_funding_totals()
        return totals

    def attempt_approval(request_id: str) -> str:
        try:
            approve_request(manager, request_id, seeded_database)
        except InsufficientFundsError:
            return "insufficient_funds"
        return "approved"

    with monkeypatch.context() as patcher:
        patcher.setattr(request_service, "connect", observed_connect)
        patcher.setattr(
            request_service,
            "funding_totals_for_connection",
            synchronized_funding_totals,
        )
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(
                executor.map(
                    attempt_approval,
                    [request.request_id for request in requests],
                )
            )

    assert sorted(outcomes) == ["approved", "insufficient_funds"]
    assert len(opened_connections) == 2
    assert opened_connections[0].connection is not opened_connections[1].connection

    statuses = [
        get_request(manager, request.request_id, seeded_database).status
        for request in requests
    ]
    assert statuses.count(RequestStatus.APPROVED) == 1
    assert statuses.count(RequestStatus.PENDING) == 1

    summary = get_funding_summary(manager, "cb_emergency_fund", seeded_database)
    assert summary.allocation_usd == "500.00"
    assert summary.committed_usd == "400.00"
    assert summary.paid_usd == "0.00"
    assert summary.available_usd == "100.00"
