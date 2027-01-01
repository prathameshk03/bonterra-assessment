"""Request approval state and exact-balance boundary tests."""

from decimal import Decimal
from pathlib import Path

import pytest

from bonterra.config import STAFF_ID_ENV
from bonterra.database import connect
from bonterra.identity import resolve_identity
from bonterra.models.schemas import RequestMutationResult, RequestStatus
from bonterra.services.errors import InvalidStateError
from bonterra.services.funds import get_funding_summary
from bonterra.services.requests import (
    approve_request,
    create_request,
    get_request,
    record_payment,
    reject_request,
)


def _create_pending_request(
    database: Path,
    monkeypatch: pytest.MonkeyPatch,
    amount: str = "125.50",
) -> RequestMutationResult:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_caseworker_1")
    case_worker = resolve_identity(database)
    return create_request(
        case_worker,
        "cb_participant_1",
        "cb_emergency_fund",
        "State transition test",
        Decimal(amount),
        database,
    )


def test_rejected_request_cannot_subsequently_be_approved(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _create_pending_request(seeded_database, monkeypatch)
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")
    manager = resolve_identity(seeded_database)
    reject_request(manager, request.request_id, seeded_database)
    before = get_funding_summary(manager, "cb_emergency_fund", seeded_database)

    with pytest.raises(InvalidStateError):
        approve_request(manager, request.request_id, seeded_database)

    assert get_request(manager, request.request_id, seeded_database).status is (
        RequestStatus.REJECTED
    )
    assert get_funding_summary(manager, "cb_emergency_fund", seeded_database) == before


def test_paid_request_cannot_subsequently_be_approved(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _create_pending_request(seeded_database, monkeypatch)
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")
    manager = resolve_identity(seeded_database)
    approve_request(manager, request.request_id, seeded_database)
    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    finance = resolve_identity(seeded_database)
    record_payment(finance, request.request_id, seeded_database)
    before = get_funding_summary(manager, "cb_emergency_fund", seeded_database)

    with pytest.raises(InvalidStateError):
        approve_request(manager, request.request_id, seeded_database)

    assert get_request(manager, request.request_id, seeded_database).status is (
        RequestStatus.PAID
    )
    assert get_funding_summary(manager, "cb_emergency_fund", seeded_database) == before


def test_request_equal_to_exact_remaining_fund_balance_is_approvable(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = connect(seeded_database)
    try:
        connection.execute(
            "UPDATE fund SET allocation_cents = 50000 "
            "WHERE id = ? AND nonprofit_id = ?",
            ("cb_emergency_fund", "cb"),
        )
        connection.commit()
    finally:
        connection.close()

    request = _create_pending_request(seeded_database, monkeypatch, "500.00")
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")
    manager = resolve_identity(seeded_database)

    result = approve_request(manager, request.request_id, seeded_database)

    assert result.status is RequestStatus.APPROVED
    summary = get_funding_summary(manager, "cb_emergency_fund", seeded_database)
    assert summary.allocation_usd == "500.00"
    assert summary.committed_usd == "500.00"
    assert summary.paid_usd == "0.00"
    assert summary.available_usd == "0.00"
