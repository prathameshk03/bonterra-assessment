"""Shared validated domain types."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class StaffRole(StrEnum):
    CASE_WORKER = "Case Worker"
    PROGRAM_MANAGER = "Program Manager"
    FINANCE_STAFF = "Finance Staff"


class RequestStatus(StrEnum):
    PENDING = "Pending"
    APPROVED = "Approved"
    REJECTED = "Rejected"
    PAID = "Paid"


class StaffIdentity(BaseModel):
    """Trusted staff identity resolved by the server from its configuration."""

    model_config = ConfigDict(frozen=True)

    staff_id: str
    nonprofit_id: str
    role: StaffRole


class ParticipantRecord(BaseModel):
    participant_id: str
    name: str


class FundRecord(BaseModel):
    fund_id: str
    name: str
    allocation_usd: str


class FundingSummary(BaseModel):
    fund_id: str
    fund_name: str
    allocation_usd: str
    committed_usd: str
    paid_usd: str
    available_usd: str


class RequestRecord(BaseModel):
    request_id: str
    participant_id: str
    fund_id: str
    purpose: str
    amount_usd: str
    status: RequestStatus
    created_by: str
    created_at: str
    approved_by: str | None = None
    approved_at: str | None = None
    rejected_by: str | None = None
    rejected_at: str | None = None


class PaymentRecord(BaseModel):
    payment_id: str
    request_id: str
    amount_usd: str
    recorded_by: str
    recorded_at: str


class RequestMutationResult(BaseModel):
    request_id: str
    status: RequestStatus
    funding_summary: FundingSummary | None = None
    payment: PaymentRecord | None = None
