"""Funding lookup and request-derived balance summaries."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from bonterra.database import connect
from bonterra.models.schemas import FundingSummary, FundRecord, StaffIdentity
from bonterra.services.errors import NotFoundError, ValidationError
from bonterra.services.money import cents_to_usd


@dataclass(frozen=True)
class FundingTotals:
    fund_id: str
    fund_name: str
    allocation_cents: int
    committed_cents: int
    paid_cents: int

    @property
    def available_cents(self) -> int:
        return self.allocation_cents - self.committed_cents - self.paid_cents


def list_funds(
    identity: StaffIdentity,
    search: str | None = None,
    database_path: str | Path | None = None,
) -> list[FundRecord]:
    """List this nonprofit's funds in name then ID order."""
    if search is not None and not isinstance(search, str):
        raise ValidationError("Search must be a string")
    search = search.strip() if search else None

    connection = connect(database_path)
    try:
        rows = connection.execute(
            "SELECT id, name, allocation_cents FROM fund "
            "WHERE nonprofit_id = ? "
            "AND (? IS NULL OR instr(lower(name), lower(?)) > 0) "
            "ORDER BY name COLLATE NOCASE, id",
            (identity.nonprofit_id, search, search),
        ).fetchall()
    finally:
        connection.close()
    return [
        FundRecord(
            fund_id=row["id"],
            name=row["name"],
            allocation_usd=cents_to_usd(row["allocation_cents"]),
        )
        for row in rows
    ]


def get_funding_summary(
    identity: StaffIdentity,
    fund_id: str,
    database_path: str | Path | None = None,
) -> FundingSummary:
    """Calculate current balances from request status and amount records."""
    if not isinstance(fund_id, str) or not fund_id.strip():
        raise ValidationError("Fund ID is required")

    connection = connect(database_path)
    try:
        return funding_summary_for_connection(
            connection,
            fund_id=fund_id,
            nonprofit_id=identity.nonprofit_id,
        )
    finally:
        connection.close()


def funding_summary_for_connection(
    connection: sqlite3.Connection,
    *,
    fund_id: str,
    nonprofit_id: str,
) -> FundingSummary:
    """Calculate scoped balances using the caller's current connection/transaction."""
    totals = funding_totals_for_connection(
        connection,
        fund_id=fund_id,
        nonprofit_id=nonprofit_id,
    )
    if totals.available_cents < 0:
        raise RuntimeError("Funding data violates the nonnegative availability invariant")

    return FundingSummary(
        fund_id=totals.fund_id,
        fund_name=totals.fund_name,
        allocation_usd=cents_to_usd(totals.allocation_cents),
        committed_usd=cents_to_usd(totals.committed_cents),
        paid_usd=cents_to_usd(totals.paid_cents),
        available_usd=cents_to_usd(totals.available_cents),
    )


def funding_totals_for_connection(
    connection: sqlite3.Connection,
    *,
    fund_id: str,
    nonprofit_id: str,
) -> FundingTotals:
    """Return exact integer-cent balances using an existing connection."""
    row = connection.execute(
        "SELECT f.id, f.name, f.allocation_cents, "
        "COALESCE(SUM(CASE WHEN r.status = 'Approved' "
        "THEN r.amount_cents ELSE 0 END), 0) AS committed_cents, "
        "COALESCE(SUM(CASE WHEN r.status = 'Paid' "
        "THEN r.amount_cents ELSE 0 END), 0) AS paid_cents "
        "FROM fund AS f "
        "LEFT JOIN request AS r "
        "ON r.fund_id = f.id AND r.nonprofit_id = f.nonprofit_id "
        "WHERE f.id = ? AND f.nonprofit_id = ? "
        "GROUP BY f.id, f.name, f.allocation_cents",
        (fund_id, nonprofit_id),
    ).fetchone()
    if row is None:
        raise NotFoundError("Fund not found")
    return FundingTotals(
        fund_id=row["id"],
        fund_name=row["name"],
        allocation_cents=row["allocation_cents"],
        committed_cents=row["committed_cents"],
        paid_cents=row["paid_cents"],
    )
