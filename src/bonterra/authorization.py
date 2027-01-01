"""Role and nonprofit-boundary checks for service-layer operations."""

from bonterra.models.schemas import StaffIdentity, StaffRole


class ForbiddenError(PermissionError):
    """A trusted staff identity lacks the role required for an operation."""

    code = "FORBIDDEN"


class InaccessibleRecordError(LookupError):
    """A record is outside the caller's nonprofit boundary."""

    code = "NOT_FOUND"


def require_role(identity: StaffIdentity, required_role: StaffRole) -> None:
    """Raise a structured authorization exception when the role does not match."""
    if identity.role != required_role:
        raise ForbiddenError("The configured staff role cannot perform this operation")


def require_nonprofit_ownership(
    identity: StaffIdentity,
    record_nonprofit_id: str,
) -> None:
    """Hide cross-nonprofit records by treating them as inaccessible/not found."""
    if identity.nonprofit_id != record_nonprofit_id:
        raise InaccessibleRecordError("Record not found")
