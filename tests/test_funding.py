"""Funding, approval, and payment behavior tests."""

import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from bonterra.config import STAFF_ID_ENV
from bonterra.authorization import ForbiddenError
from bonterra.database import connect
from bonterra.identity import resolve_identity
from bonterra.services.errors import (
    DuplicateOperationError,
    IntegrityFailureError,
    InsufficientFundsError,
    InvalidStateError,
    NotFoundError,
)
from bonterra.services.funds import get_funding_summary, list_funds
from bonterra.services.participants import list_participants
from bonterra.services.requests import (
    approve_request,
    create_request,
    get_request,
    record_payment,
)
from bonterra.models.schemas import RequestStatus


def test_lists_are_scoped_ordered_and_searchable(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_caseworker_1")
    identity = resolve_identity(seeded_database)

    participants = list_participants(identity, database_path=seeded_database)
    funds = list_funds(identity, database_path=seeded_database)
    searched = list_participants(identity, " lee ", seeded_database)

    assert [row.participant_id for row in participants] == [
        "cb_participant_1",
        "cb_participant_2",
        "cb_participant_3",
    ]
    assert [row.fund_id for row in funds] == [
        "cb_emergency_fund",
        "cb_transport_fund",
    ]
    assert [row.participant_id for row in searched] == ["cb_participant_2"]
    assert all("np2" not in row.participant_id for row in participants)


def test_funding_summary_is_derived_from_request_status(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    identity = resolve_identity(seeded_database)
    connection = connect(seeded_database)
    try:
        connection.executemany(
            "INSERT INTO request "
            "(id, nonprofit_id, participant_id, fund_id, purpose, amount_cents, "
            "status, created_by, created_at) "
            "VALUES (?, 'cb', 'cb_participant_1', 'cb_emergency_fund', ?, ?, ?, "
            "'cb_caseworker_1', '2025-01-01T00:00:00Z')",
            [
                ("approved_request", "Rent", 30_025, "Approved"),
                ("paid_request", "Utilities", 12_345, "Paid"),
                ("pending_request", "Transport", 50_000, "Pending"),
                ("rejected_request", "Food", 20_000, "Rejected"),
            ],
        )
        connection.execute(
            "INSERT INTO payment "
            "(id, request_id, nonprofit_id, amount_cents, recorded_by, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                "paid_payment",
                "paid_request",
                "cb",
                12_345,
                "cb_finance_1",
                "2025-01-02T00:00:00Z",
            ),
        )
        connection.commit()
    finally:
        connection.close()

    summary = get_funding_summary(identity, "cb_emergency_fund", seeded_database)

    assert summary.allocation_usd == "10000.00"
    assert summary.committed_usd == "300.25"
    assert summary.paid_usd == "123.45"
    assert summary.available_usd == "9576.30"


def test_fund_lookup_hides_other_nonprofit(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    identity = resolve_identity(seeded_database)

    with pytest.raises(NotFoundError):
        get_funding_summary(identity, "np2_emergency_fund", seeded_database)


def test_approval_commits_request_and_returns_same_transaction_summary(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_caseworker_1")
    worker = resolve_identity(seeded_database)
    request = create_request(
        worker,
        "cb_participant_1",
        "cb_emergency_fund",
        "Rent",
        Decimal("300.00"),
        seeded_database,
    )
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")
    manager = resolve_identity(seeded_database)

    from bonterra.services import requests as request_service

    connection_states: list[tuple[int, bool]] = []
    original_totals = request_service.funding_totals_for_connection
    original_summary = request_service.funding_summary_for_connection

    def checked_totals(connection, **kwargs):
        connection_states.append((id(connection), connection.in_transaction))
        return original_totals(connection, **kwargs)

    def checked_summary(connection, **kwargs):
        connection_states.append((id(connection), connection.in_transaction))
        return original_summary(connection, **kwargs)

    monkeypatch.setattr(request_service, "funding_totals_for_connection", checked_totals)
    monkeypatch.setattr(request_service, "funding_summary_for_connection", checked_summary)

    result = approve_request(manager, request.request_id, seeded_database)

    assert result.status is RequestStatus.APPROVED
    assert result.funding_summary is not None
    assert result.funding_summary.committed_usd == "300.00"
    assert result.funding_summary.available_usd == "9700.00"
    assert get_request(manager, request.request_id, seeded_database).approved_by == "cb_manager_1"
    assert len(connection_states) == 2
    assert connection_states[0][0] == connection_states[1][0]
    assert all(in_transaction for _, in_transaction in connection_states)


def test_insufficient_approval_rolls_back_and_leaves_pending_request(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_caseworker_1")
    worker = resolve_identity(seeded_database)
    request = create_request(
        worker,
        "cb_participant_1",
        "cb_emergency_fund",
        "Large expense",
        Decimal("10000.01"),
        seeded_database,
    )
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")
    manager = resolve_identity(seeded_database)
    before = get_funding_summary(manager, "cb_emergency_fund", seeded_database)

    with pytest.raises(InsufficientFundsError) as error:
        approve_request(manager, request.request_id, seeded_database)

    assert error.value.code == "INSUFFICIENT_FUNDS"
    assert get_request(manager, request.request_id, seeded_database).status is RequestStatus.PENDING
    assert get_funding_summary(manager, "cb_emergency_fund", seeded_database) == before


def test_repeated_approval_returns_duplicate_operation_without_new_effect(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_caseworker_1")
    worker = resolve_identity(seeded_database)
    request = create_request(
        worker,
        "cb_participant_1",
        "cb_emergency_fund",
        "Rent",
        Decimal("25.00"),
        seeded_database,
    )
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")
    manager = resolve_identity(seeded_database)
    approve_request(manager, request.request_id, seeded_database)
    before = get_funding_summary(manager, "cb_emergency_fund", seeded_database)

    with pytest.raises(DuplicateOperationError) as error:
        approve_request(manager, request.request_id, seeded_database)

    assert error.value.code == "DUPLICATE_OPERATION"
    assert get_funding_summary(manager, "cb_emergency_fund", seeded_database) == before


def create_approved_request(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
    amount: Decimal = Decimal("300.00"),
) -> str:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_caseworker_1")
    worker = resolve_identity(seeded_database)
    request = create_request(
        worker,
        "cb_participant_1",
        "cb_emergency_fund",
        "Rent",
        amount,
        seeded_database,
    )
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")
    manager = resolve_identity(seeded_database)
    approve_request(manager, request.request_id, seeded_database)
    return request.request_id


def test_payment_records_full_amount_and_returns_same_transaction_summary(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_id = create_approved_request(seeded_database, monkeypatch)
    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    finance = resolve_identity(seeded_database)

    from bonterra.services import requests as request_service

    transaction_states: list[bool] = []
    original_summary = request_service.funding_summary_for_connection

    def checked_summary(connection, **kwargs):
        transaction_states.append(connection.in_transaction)
        return original_summary(connection, **kwargs)

    monkeypatch.setattr(request_service, "funding_summary_for_connection", checked_summary)

    result = record_payment(finance, request_id, seeded_database)

    assert result.status is RequestStatus.PAID
    assert result.payment is not None
    assert result.payment.request_id == request_id
    assert result.payment.amount_usd == "300.00"
    assert result.payment.recorded_by == "cb_finance_1"
    assert result.funding_summary is not None
    assert result.funding_summary.committed_usd == "0.00"
    assert result.funding_summary.paid_usd == "300.00"
    assert result.funding_summary.available_usd == "9700.00"
    assert get_request(finance, request_id, seeded_database).status is RequestStatus.PAID
    assert transaction_states == [True]


def test_payment_retry_returns_duplicate_with_existing_payment(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_id = create_approved_request(seeded_database, monkeypatch, Decimal("47.25"))
    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    finance = resolve_identity(seeded_database)
    first_result = record_payment(finance, request_id, seeded_database)
    before = get_funding_summary(finance, "cb_emergency_fund", seeded_database)

    with pytest.raises(DuplicateOperationError) as error:
        record_payment(finance, request_id, seeded_database)

    assert error.value.code == "DUPLICATE_OPERATION"
    assert error.value.existing_payment == first_result.payment
    assert error.value.existing_status == RequestStatus.PAID.value
    assert get_funding_summary(finance, "cb_emergency_fund", seeded_database) == before


def test_paid_request_without_payment_is_integrity_failure(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_id = create_approved_request(seeded_database, monkeypatch)
    connection = connect(seeded_database)
    try:
        connection.execute(
            "UPDATE request SET status = 'Paid' WHERE id = ?",
            (request_id,),
        )
        connection.commit()
    finally:
        connection.close()
    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    finance = resolve_identity(seeded_database)

    with pytest.raises(IntegrityFailureError) as error:
        record_payment(finance, request_id, seeded_database)

    assert error.value.code == "INTERNAL_ERROR"


def test_payment_insert_failure_rolls_back_without_state_change(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_id = create_approved_request(seeded_database, monkeypatch)
    connection = connect(seeded_database)
    try:
        connection.executescript(
            "CREATE TRIGGER reject_payment_insert BEFORE INSERT ON payment "
            "BEGIN SELECT RAISE(ABORT, 'forced payment insert failure'); END;"
        )
    finally:
        connection.close()
    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    finance = resolve_identity(seeded_database)

    with pytest.raises(sqlite3.IntegrityError, match="forced payment insert failure"):
        record_payment(finance, request_id, seeded_database)

    assert get_request(finance, request_id, seeded_database).status is RequestStatus.APPROVED
    assert get_funding_summary(finance, "cb_emergency_fund", seeded_database).committed_usd == "300.00"
    check = connect(seeded_database)
    try:
        assert check.execute("SELECT COUNT(*) FROM payment").fetchone()[0] == 0
    finally:
        check.close()


def test_paid_status_update_failure_rolls_back_prior_payment_insert(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_id = create_approved_request(seeded_database, monkeypatch)
    connection = connect(seeded_database)
    try:
        connection.executescript(
            "CREATE TRIGGER reject_paid_status BEFORE UPDATE OF status ON request "
            "WHEN NEW.status = 'Paid' "
            "BEGIN SELECT RAISE(ABORT, 'forced Paid status failure'); END;"
        )
    finally:
        connection.close()
    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    finance = resolve_identity(seeded_database)

    with pytest.raises(sqlite3.IntegrityError, match="forced Paid status failure"):
        record_payment(finance, request_id, seeded_database)

    assert get_request(finance, request_id, seeded_database).status is RequestStatus.APPROVED
    assert get_funding_summary(finance, "cb_emergency_fund", seeded_database).committed_usd == "300.00"
    check = connect(seeded_database)
    try:
        assert check.execute("SELECT COUNT(*) FROM payment").fetchone()[0] == 0
    finally:
        check.close()


def test_pending_request_cannot_be_paid(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_caseworker_1")
    worker = resolve_identity(seeded_database)
    request = create_request(
        worker,
        "cb_participant_1",
        "cb_emergency_fund",
        "Rent",
        Decimal("10.00"),
        seeded_database,
    )
    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    finance = resolve_identity(seeded_database)

    with pytest.raises(InvalidStateError):
        record_payment(finance, request.request_id, seeded_database)


def test_only_finance_staff_can_record_payment(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_id = create_approved_request(seeded_database, monkeypatch)
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")
    manager = resolve_identity(seeded_database)

    with pytest.raises(ForbiddenError) as error:
        record_payment(manager, request_id, seeded_database)

    assert error.value.code == "FORBIDDEN"


def test_finance_staff_cannot_record_payment_for_another_nonprofit_request(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "np2_caseworker_1")
    nonprofit_b_worker = resolve_identity(seeded_database)
    created = create_request(
        nonprofit_b_worker,
        "np2_participant_1",
        "np2_emergency_fund",
        "Rent assistance",
        Decimal("400.00"),
        seeded_database,
    )
    monkeypatch.setenv(STAFF_ID_ENV, "np2_manager_1")
    nonprofit_b_manager = resolve_identity(seeded_database)
    approve_request(nonprofit_b_manager, created.request_id, seeded_database)
    before_summary = get_funding_summary(
        nonprofit_b_manager, "np2_emergency_fund", seeded_database
    )

    monkeypatch.setenv(STAFF_ID_ENV, "cb_finance_1")
    nonprofit_a_finance = resolve_identity(seeded_database)

    with pytest.raises(NotFoundError) as error:
        record_payment(nonprofit_a_finance, created.request_id, seeded_database)

    assert error.value.code == "NOT_FOUND"
    assert get_request(
        nonprofit_b_manager, created.request_id, seeded_database
    ).status == RequestStatus.APPROVED
    after_summary = get_funding_summary(
        nonprofit_b_manager, "np2_emergency_fund", seeded_database
    )
    assert after_summary == before_summary

    with connect(seeded_database) as connection:
        payment_count = connection.execute(
            "SELECT COUNT(*) FROM payment WHERE request_id = ?",
            (created.request_id,),
        ).fetchone()[0]
    assert payment_count == 0
