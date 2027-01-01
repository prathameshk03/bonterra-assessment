"""Request creation, rejection, retrieval, and validation coverage."""

from decimal import Decimal
from pathlib import Path
import sqlite3

import pytest

from bonterra.authorization import ForbiddenError
from bonterra.config import STAFF_ID_ENV
from bonterra.database import connect
from bonterra.identity import resolve_identity
from bonterra.models.schemas import (
    FundingSummary,
    RequestMutationResult,
    RequestStatus,
    StaffIdentity,
)
from bonterra.services.errors import InvalidStateError, NotFoundError, ValidationError
from bonterra.services.funds import get_funding_summary
from bonterra.services.requests import (
    approve_request,
    create_request,
    get_request,
    reject_request,
)


def set_identity(monkeypatch: pytest.MonkeyPatch, staff_id: str) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, staff_id)


def test_create_request_is_pending_and_does_not_reserve_funding(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_identity(monkeypatch, "cb_caseworker_1")
    identity = resolve_identity(seeded_database)

    before = connect(seeded_database)
    try:
        initial = before.execute(
            "SELECT allocation_cents, "
            "COALESCE(SUM(CASE WHEN status = 'Approved' THEN amount_cents ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN status = 'Paid' THEN amount_cents ELSE 0 END), 0) "
            "FROM fund LEFT JOIN request ON request.fund_id = fund.id "
            "WHERE fund.id = ?",
            ("cb_emergency_fund",),
        ).fetchone()
    finally:
        before.close()

    result = create_request(
        identity,
        participant_id="cb_participant_1",
        fund_id="cb_emergency_fund",
        purpose="Rent assistance",
        amount=Decimal("125.50"),
        database_path=seeded_database,
    )
    request = get_request(identity, result.request_id, seeded_database)

    assert result.status is RequestStatus.PENDING
    assert request.status is RequestStatus.PENDING
    assert request.amount_usd == "125.50"
    assert request.created_by == "cb_caseworker_1"
    after = connect(seeded_database)
    try:
        current = after.execute(
            "SELECT allocation_cents, "
            "COALESCE(SUM(CASE WHEN status = 'Approved' THEN amount_cents ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN status = 'Paid' THEN amount_cents ELSE 0 END), 0) "
            "FROM fund LEFT JOIN request ON request.fund_id = fund.id "
            "WHERE fund.id = ?",
            ("cb_emergency_fund",),
        ).fetchone()
    finally:
        after.close()
    assert tuple(current) == tuple(initial)


@pytest.mark.parametrize(
    "amount",
    [Decimal("0"), Decimal("-1"), Decimal("1.001"), "not-money", 12.5, True],
)
def test_create_request_rejects_invalid_money(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
    amount: object,
) -> None:
    set_identity(monkeypatch, "cb_caseworker_1")
    identity = resolve_identity(seeded_database)

    with pytest.raises(ValidationError):
        create_request(
            identity,
            "cb_participant_1",
            "cb_emergency_fund",
            "Rent assistance",
            amount,  # type: ignore[arg-type]
            seeded_database,
        )
    connection = connect(seeded_database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM request").fetchone()[0] == 0
    finally:
        connection.close()


def test_create_request_rejects_cross_nonprofit_references(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_identity(monkeypatch, "cb_caseworker_1")
    identity = resolve_identity(seeded_database)

    with pytest.raises(NotFoundError):
        create_request(
            identity,
            "np2_participant_1",
            "cb_emergency_fund",
            "Rent assistance",
            Decimal("10.00"),
            seeded_database,
        )
    with pytest.raises(NotFoundError):
        create_request(
            identity,
            "cb_participant_1",
            "np2_emergency_fund",
            "Rent assistance",
            Decimal("10.00"),
            seeded_database,
        )


def test_only_case_workers_can_create_requests(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_identity(monkeypatch, "cb_manager_1")
    identity = resolve_identity(seeded_database)

    with pytest.raises(ForbiddenError) as error:
        create_request(
            identity,
            "cb_participant_1",
            "cb_emergency_fund",
            "Rent assistance",
            Decimal("10.00"),
            seeded_database,
        )
    assert error.value.code == "FORBIDDEN"


def test_reject_pending_request_without_funding_effect(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_identity(monkeypatch, "cb_caseworker_1")
    worker = resolve_identity(seeded_database)
    created = create_request(
        worker,
        "cb_participant_1",
        "cb_emergency_fund",
        "Utilities",
        Decimal("99.99"),
        seeded_database,
    )
    request_before = get_request(worker, created.request_id, seeded_database)
    set_identity(monkeypatch, "cb_manager_1")
    manager = resolve_identity(seeded_database)
    before = get_funding_summary(manager, "cb_emergency_fund", seeded_database)

    result = reject_request(manager, created.request_id, seeded_database)

    assert result.status is RequestStatus.REJECTED
    request_after = get_request(manager, created.request_id, seeded_database)
    assert request_after.status is RequestStatus.REJECTED
    assert request_after.rejected_by == "cb_manager_1"
    assert request_after.rejected_at is not None
    assert request_after.approved_by is None
    assert request_after.approved_at is None
    assert request_after.participant_id == request_before.participant_id
    assert request_after.fund_id == request_before.fund_id
    assert request_after.purpose == request_before.purpose
    assert request_after.amount_usd == request_before.amount_usd
    assert request_after.created_by == request_before.created_by
    assert request_after.created_at == request_before.created_at
    assert get_funding_summary(manager, "cb_emergency_fund", seeded_database) == before


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("participant_id", "cb_participant_2"),
        ("fund_id", "cb_transport_fund"),
        ("purpose", "Changed purpose"),
        ("amount_cents", 101),
    ],
)
def test_submitted_request_details_are_immutable(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    replacement: object,
) -> None:
    set_identity(monkeypatch, "cb_caseworker_1")
    worker = resolve_identity(seeded_database)
    created = create_request(
        worker,
        "cb_participant_1",
        "cb_emergency_fund",
        "Rent",
        Decimal("25.00"),
        seeded_database,
    )
    connection = connect(seeded_database)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                f"UPDATE request SET {field} = ? WHERE id = ?",
                (replacement, created.request_id),
            )
        connection.rollback()
    finally:
        connection.close()
    assert get_request(worker, created.request_id, seeded_database).amount_usd == "25.00"


def test_reject_non_pending_request_is_invalid_state(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_identity(monkeypatch, "cb_caseworker_1")
    worker = resolve_identity(seeded_database)
    created = create_request(
        worker,
        "cb_participant_1",
        "cb_emergency_fund",
        "Rent",
        Decimal("1.00"),
        seeded_database,
    )
    connection = connect(seeded_database)
    try:
        connection.execute(
            "UPDATE request SET status = 'Approved' WHERE id = ?",
            (created.request_id,),
        )
        connection.commit()
    finally:
        connection.close()

    set_identity(monkeypatch, "cb_manager_1")
    manager = resolve_identity(seeded_database)
    with pytest.raises(InvalidStateError):
        reject_request(manager, created.request_id, seeded_database)
    assert get_request(manager, created.request_id, seeded_database).status is RequestStatus.APPROVED


def test_inaccessible_request_is_not_found(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_identity(monkeypatch, "cb_caseworker_1")
    community_worker = resolve_identity(seeded_database)
    set_identity(monkeypatch, "np2_caseworker_1")
    other_worker = resolve_identity(seeded_database)
    other_request = create_request(
        other_worker,
        "np2_participant_1",
        "np2_emergency_fund",
        "Utilities",
        Decimal("1.00"),
        seeded_database,
    )

    with pytest.raises(NotFoundError):
        get_request(community_worker, other_request.request_id, seeded_database)


def _create_nonprofit_two_pending_request(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[RequestMutationResult, StaffIdentity, FundingSummary]:
    set_identity(monkeypatch, "np2_caseworker_1")
    other_worker = resolve_identity(seeded_database)
    request = create_request(
        other_worker,
        "np2_participant_1",
        "np2_emergency_fund",
        "Utilities",
        Decimal("125.50"),
        seeded_database,
    )
    set_identity(monkeypatch, "np2_manager_1")
    other_manager = resolve_identity(seeded_database)
    before_summary = get_funding_summary(
        other_manager, "np2_emergency_fund", seeded_database
    )
    return request, other_manager, before_summary


def test_program_manager_cannot_approve_another_nonprofits_pending_request(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request, nonprofit_two_manager, before_summary = (
        _create_nonprofit_two_pending_request(seeded_database, monkeypatch)
    )
    set_identity(monkeypatch, "cb_manager_1")
    nonprofit_one_manager = resolve_identity(seeded_database)

    with pytest.raises(NotFoundError):
        approve_request(nonprofit_one_manager, request.request_id, seeded_database)

    unchanged_request = get_request(
        nonprofit_two_manager, request.request_id, seeded_database
    )
    assert unchanged_request.status is RequestStatus.PENDING
    assert unchanged_request.approved_by is None
    assert unchanged_request.approved_at is None
    assert (
        get_funding_summary(
            nonprofit_two_manager, "np2_emergency_fund", seeded_database
        )
        == before_summary
    )


def test_program_manager_cannot_reject_another_nonprofits_pending_request(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request, nonprofit_two_manager, before_summary = (
        _create_nonprofit_two_pending_request(seeded_database, monkeypatch)
    )
    set_identity(monkeypatch, "cb_manager_1")
    nonprofit_one_manager = resolve_identity(seeded_database)

    with pytest.raises(NotFoundError):
        reject_request(nonprofit_one_manager, request.request_id, seeded_database)

    unchanged_request = get_request(
        nonprofit_two_manager, request.request_id, seeded_database
    )
    assert unchanged_request.status is RequestStatus.PENDING
    assert unchanged_request.rejected_by is None
    assert unchanged_request.rejected_at is None
    assert (
        get_funding_summary(
            nonprofit_two_manager, "np2_emergency_fund", seeded_database
        )
        == before_summary
    )

