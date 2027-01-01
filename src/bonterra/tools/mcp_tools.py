"""MCP tool registration for the funding services."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import TypeVar

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from bonterra.authorization import ForbiddenError, InaccessibleRecordError
from bonterra.models.schemas import (
    FundingSummary,
    FundRecord,
    ParticipantRecord,
    RequestMutationResult,
    RequestRecord,
    StaffIdentity,
)
from bonterra.services import funds, participants, requests
from bonterra.services.errors import (
    DuplicateOperationError,
    ServiceError,
)

logger = logging.getLogger(__name__)
T = TypeVar("T")


def _error_payload(error: Exception) -> dict[str, object]:
    """Build a safe, machine-readable business error response."""
    code = getattr(error, "code", "INTERNAL_ERROR")
    message = (
        str(error)
        if isinstance(error, (ServiceError, ForbiddenError, InaccessibleRecordError))
        else "The operation could not be completed"
    )
    payload: dict[str, object] = {"code": code, "message": message}
    if isinstance(error, DuplicateOperationError):
        if error.existing_status is not None:
            payload["status"] = error.existing_status
        if error.existing_payment is not None:
            payload["payment"] = error.existing_payment.model_dump(mode="json")
    return payload


def _invoke(operation: Callable[[], T]) -> T:
    try:
        return operation()
    except (ServiceError, ForbiddenError, InaccessibleRecordError) as error:
        raise ToolError(json.dumps(_error_payload(error), separators=(",", ":"))) from None
    except Exception:
        logger.exception("Unexpected error while handling an MCP tool")
        raise ToolError(
            json.dumps(
                {
                    "code": "INTERNAL_ERROR",
                    "message": "The operation could not be completed",
                },
                separators=(",", ":"),
            )
        ) from None


def register_tools(
    server: FastMCP,
    identity: StaffIdentity,
    database_path: str | Path,
) -> None:
    """Register tools bound to one process identity and database path."""

    @server.tool(
        description="List participants in the configured staff member's nonprofit, optionally filtered by name."
    )
    def list_participants(search: str | None = None) -> list[ParticipantRecord]:
        return _invoke(
            lambda: participants.list_participants(identity, search, database_path)
        )

    @server.tool(
        description="List funds in the configured staff member's nonprofit, optionally filtered by name."
    )
    def list_funds(search: str | None = None) -> list[FundRecord]:
        return _invoke(lambda: funds.list_funds(identity, search, database_path))

    @server.tool(
        description=(
            "Create a Pending assistance request. Amount is a positive USD decimal "
            "with at most two fractional digits."
        )
    )
    def create_request(
        participant_id: str,
        fund_id: str,
        purpose: str,
        amount: Decimal,
    ) -> RequestMutationResult:
        return _invoke(
            lambda: requests.create_request(
                identity, participant_id, fund_id, purpose, amount, database_path
            )
        )

    @server.tool(description="Approve a Pending request and reserve funding atomically.")
    def approve_request(request_id: str) -> RequestMutationResult:
        return _invoke(
            lambda: requests.approve_request(identity, request_id, database_path)
        )

    @server.tool(
        description="Reject a Pending request without changing funding balances."
    )
    def reject_request(request_id: str) -> RequestMutationResult:
        return _invoke(
            lambda: requests.reject_request(identity, request_id, database_path)
        )

    @server.tool(
        description="Record the full approved request amount as a simulated payment."
    )
    def record_payment(request_id: str) -> RequestMutationResult:
        return _invoke(
            lambda: requests.record_payment(identity, request_id, database_path)
        )

    @server.tool(
        description="Retrieve a request in the configured staff member's nonprofit."
    )
    def get_request(request_id: str) -> RequestRecord:
        return _invoke(lambda: requests.get_request(identity, request_id, database_path))

    @server.tool(
        description="Retrieve request-derived funding balances for a fund in the configured nonprofit."
    )
    def get_funding_summary(fund_id: str) -> FundingSummary:
        return _invoke(lambda: funds.get_funding_summary(identity, fund_id, database_path))

