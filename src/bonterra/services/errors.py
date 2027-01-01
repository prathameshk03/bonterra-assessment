"""Structured service errors shared by business operations."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bonterra.models.schemas import PaymentRecord


class ServiceError(Exception):
    code = "INTERNAL_ERROR"


class ValidationError(ServiceError):
    code = "VALIDATION_ERROR"


class NotFoundError(ServiceError):
    code = "NOT_FOUND"


class InvalidStateError(ServiceError):
    code = "INVALID_STATE"


class InsufficientFundsError(ServiceError):
    code = "INSUFFICIENT_FUNDS"


class DuplicateOperationError(ServiceError):
    code = "DUPLICATE_OPERATION"

    def __init__(
        self,
        message: str,
        *,
        existing_payment: PaymentRecord | None = None,
        existing_status: str | None = None,
    ) -> None:
        super().__init__(message)
        self.existing_payment = existing_payment
        self.existing_status = existing_status


class IntegrityFailureError(ServiceError):
    """Business data is internally inconsistent and cannot be safely acted on."""

    code = "INTERNAL_ERROR"
