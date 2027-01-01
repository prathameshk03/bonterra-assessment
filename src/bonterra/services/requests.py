"""Request creation, rejection, retrieval, and their validation rules."""

from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import sqlite3
from typing import Iterator
from uuid import uuid4

from bonterra.authorization import require_role
from bonterra.database import connect
from bonterra.models.schemas import (
    PaymentRecord,
    RequestMutationResult,
    RequestRecord,
    RequestStatus,
    StaffIdentity,
    StaffRole,
)
from bonterra.services.errors import (
    DuplicateOperationError,
    IntegrityFailureError,
    InsufficientFundsError,
    InvalidStateError,
    NotFoundError,
    ValidationError,
)
from bonterra.services.funds import (
    funding_summary_for_connection,
    funding_totals_for_connection,
)
from bonterra.services.money import amount_to_cents, cents_to_usd


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace(
        "+00:00", "Z"
    )


def _request_record(row: sqlite3.Row) -> RequestRecord:
    return RequestRecord(
        request_id=row["id"],
        participant_id=row["participant_id"],
        fund_id=row["fund_id"],
        purpose=row["purpose"],
        amount_usd=cents_to_usd(row["amount_cents"]),
        status=RequestStatus(row["status"]),
        created_by=row["created_by"],
        created_at=row["created_at"],
        approved_by=row["approved_by"],
        approved_at=row["approved_at"],
        rejected_by=row["rejected_by"],
        rejected_at=row["rejected_at"],
    )


def _payment_record(row: sqlite3.Row) -> PaymentRecord:
    return PaymentRecord(
        payment_id=row["id"],
        request_id=row["request_id"],
        amount_usd=cents_to_usd(row["amount_cents"]),
        recorded_by=row["recorded_by"],
        recorded_at=row["recorded_at"],
    )


def _required_id(label: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{label} is required")
    return value


@contextmanager
def _write_transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """Serialize writers and roll back the whole operation on every exception."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def create_request(
    identity: StaffIdentity,
    participant_id: str,
    fund_id: str,
    purpose: str,
    amount: Decimal | str | int,
    database_path: str | Path | None = None,
) -> RequestMutationResult:
    """Create an immutable Pending request without reserving funding."""
    require_role(identity, StaffRole.CASE_WORKER)
    participant_id = _required_id("Participant ID", participant_id)
    fund_id = _required_id("Fund ID", fund_id)
    if not isinstance(purpose, str) or not purpose.strip():
        raise ValidationError("Purpose is required")
    amount_cents = amount_to_cents(amount)

    connection = connect(database_path)
    request_id = str(uuid4())
    try:
        participant = connection.execute(
            "SELECT 1 FROM participant WHERE id = ? AND nonprofit_id = ?",
            (participant_id, identity.nonprofit_id),
        ).fetchone()
        if participant is None:
            raise NotFoundError("Participant not found")
        fund = connection.execute(
            "SELECT 1 FROM fund WHERE id = ? AND nonprofit_id = ?",
            (fund_id, identity.nonprofit_id),
        ).fetchone()
        if fund is None:
            raise NotFoundError("Fund not found")

        connection.execute(
            "INSERT INTO request "
            "(id, nonprofit_id, participant_id, fund_id, purpose, amount_cents, "
            "status, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?, ?)",
            (
                request_id,
                identity.nonprofit_id,
                participant_id,
                fund_id,
                purpose,
                amount_cents,
                identity.staff_id,
                _timestamp(),
            ),
        )
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()

    return RequestMutationResult(request_id=request_id, status=RequestStatus.PENDING)


def reject_request(
    identity: StaffIdentity,
    request_id: str,
    database_path: str | Path | None = None,
) -> RequestMutationResult:
    """Reject one Pending request without changing any funding aggregate."""
    require_role(identity, StaffRole.PROGRAM_MANAGER)
    request_id = _required_id("Request ID", request_id)

    connection = connect(database_path)
    try:
        with _write_transaction(connection):
            row = connection.execute(
                "SELECT status FROM request WHERE id = ? AND nonprofit_id = ?",
                (request_id, identity.nonprofit_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Request not found")
            if row["status"] != RequestStatus.PENDING.value:
                raise InvalidStateError("Only Pending requests can be rejected")

            cursor = connection.execute(
                "UPDATE request SET status = 'Rejected', rejected_by = ?, rejected_at = ? "
                "WHERE id = ? AND nonprofit_id = ? AND status = 'Pending'",
                (identity.staff_id, _timestamp(), request_id, identity.nonprofit_id),
            )
            if cursor.rowcount != 1:
                raise InvalidStateError("Only Pending requests can be rejected")
    finally:
        connection.close()

    return RequestMutationResult(request_id=request_id, status=RequestStatus.REJECTED)


def approve_request(
    identity: StaffIdentity,
    request_id: str,
    database_path: str | Path | None = None,
) -> RequestMutationResult:
    """Approve a Pending request atomically after checking current fund availability."""
    require_role(identity, StaffRole.PROGRAM_MANAGER)
    request_id = _required_id("Request ID", request_id)

    connection = connect(database_path)
    try:
        with _write_transaction(connection):
            row = connection.execute(
                "SELECT fund_id, amount_cents, status FROM request "
                "WHERE id = ? AND nonprofit_id = ?",
                (request_id, identity.nonprofit_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Request not found")
            if row["status"] == RequestStatus.APPROVED.value:
                raise DuplicateOperationError(
                    "Request has already been approved",
                    existing_status=RequestStatus.APPROVED.value,
                )
            if row["status"] != RequestStatus.PENDING.value:
                raise InvalidStateError("Only Pending requests can be approved")

            totals = funding_totals_for_connection(
                connection,
                fund_id=row["fund_id"],
                nonprofit_id=identity.nonprofit_id,
            )
            if row["amount_cents"] > totals.available_cents:
                raise InsufficientFundsError("Fund has insufficient available funding")

            cursor = connection.execute(
                "UPDATE request SET status = 'Approved', approved_by = ?, approved_at = ? "
                "WHERE id = ? AND nonprofit_id = ? AND status = 'Pending'",
                (identity.staff_id, _timestamp(), request_id, identity.nonprofit_id),
            )
            if cursor.rowcount != 1:
                raise InvalidStateError("Only Pending requests can be approved")

            funding_summary = funding_summary_for_connection(
                connection,
                fund_id=row["fund_id"],
                nonprofit_id=identity.nonprofit_id,
            )
    finally:
        connection.close()

    return RequestMutationResult(
        request_id=request_id,
        status=RequestStatus.APPROVED,
        funding_summary=funding_summary,
    )


def record_payment(
    identity: StaffIdentity,
    request_id: str,
    database_path: str | Path | None = None,
) -> RequestMutationResult:
    """Record the full request amount and transition it to Paid atomically."""
    require_role(identity, StaffRole.FINANCE_STAFF)
    request_id = _required_id("Request ID", request_id)

    connection = connect(database_path)
    try:
        with _write_transaction(connection):
            row = connection.execute(
                "SELECT fund_id, amount_cents, status FROM request "
                "WHERE id = ? AND nonprofit_id = ?",
                (request_id, identity.nonprofit_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Request not found")

            payment_row = connection.execute(
                "SELECT id, request_id, amount_cents, recorded_by, recorded_at "
                "FROM payment WHERE request_id = ? AND nonprofit_id = ?",
                (request_id, identity.nonprofit_id),
            ).fetchone()
            if row["status"] == RequestStatus.PAID.value:
                if payment_row is None:
                    raise IntegrityFailureError(
                        "Paid request is missing its payment record"
                    )
                raise DuplicateOperationError(
                    "Request has already been paid",
                    existing_payment=_payment_record(payment_row),
                    existing_status=RequestStatus.PAID.value,
                )
            if payment_row is not None:
                raise IntegrityFailureError(
                    "Request has a payment record but is not marked Paid"
                )
            if row["status"] != RequestStatus.APPROVED.value:
                raise InvalidStateError("Only Approved requests can be paid")

            payment_id = str(uuid4())
            recorded_at = _timestamp()
            connection.execute(
                "INSERT INTO payment "
                "(id, request_id, nonprofit_id, amount_cents, recorded_by, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    payment_id,
                    request_id,
                    identity.nonprofit_id,
                    row["amount_cents"],
                    identity.staff_id,
                    recorded_at,
                ),
            )

            cursor = connection.execute(
                "UPDATE request SET status = 'Paid' "
                "WHERE id = ? AND nonprofit_id = ? AND status = 'Approved'",
                (request_id, identity.nonprofit_id),
            )
            if cursor.rowcount != 1:
                raise InvalidStateError("Only Approved requests can be paid")

            funding_summary = funding_summary_for_connection(
                connection,
                fund_id=row["fund_id"],
                nonprofit_id=identity.nonprofit_id,
            )
            payment = PaymentRecord(
                payment_id=payment_id,
                request_id=request_id,
                amount_usd=cents_to_usd(row["amount_cents"]),
                recorded_by=identity.staff_id,
                recorded_at=recorded_at,
            )
    finally:
        connection.close()

    return RequestMutationResult(
        request_id=request_id,
        status=RequestStatus.PAID,
        funding_summary=funding_summary,
        payment=payment,
    )


def get_request(
    identity: StaffIdentity,
    request_id: str,
    database_path: str | Path | None = None,
) -> RequestRecord:
    """Retrieve request details only when the request belongs to the caller."""
    request_id = _required_id("Request ID", request_id)
    connection = connect(database_path)
    try:
        row = connection.execute(
            "SELECT id, participant_id, fund_id, purpose, amount_cents, status, "
            "created_by, created_at, approved_by, approved_at, rejected_by, rejected_at "
            "FROM request WHERE id = ? AND nonprofit_id = ?",
            (request_id, identity.nonprofit_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NotFoundError("Request not found")
    return _request_record(row)
