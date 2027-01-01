"""Resolve the process's trusted fixture identity from server configuration."""

from __future__ import annotations

import os
from pathlib import Path

from bonterra.config import STAFF_ID_ENV
from bonterra.database import connect
from bonterra.models.schemas import StaffIdentity, StaffRole


class IdentityConfigurationError(RuntimeError):
    """Raised when server identity configuration is absent or invalid."""


def resolve_identity(database_path: str | Path | None = None) -> StaffIdentity:
    """Resolve the configured staff identity from the local staff table.

    The selected identity is read only from ``BONTERRA_STAFF_ID``. It is not
    accepted as a function argument, so MCP tool input cannot change it.
    Server startup should call this once and retain the returned identity for
    the lifetime of that process.
    """
    staff_id = os.environ.get(STAFF_ID_ENV, "").strip()
    if not staff_id:
        raise IdentityConfigurationError(
            f"{STAFF_ID_ENV} must be set to a seeded staff fixture identity"
        )

    connection = connect(database_path)
    try:
        row = connection.execute(
            "SELECT id, nonprofit_id, role FROM staff WHERE id = ?",
            (staff_id,),
        ).fetchone()
    finally:
        connection.close()

    if row is None:
        raise IdentityConfigurationError(
            f"{STAFF_ID_ENV} does not identify a seeded staff record"
        )

    try:
        return StaffIdentity(
            staff_id=row["id"],
            nonprofit_id=row["nonprofit_id"],
            role=StaffRole(row["role"]),
        )
    except (TypeError, ValueError) as error:
        raise IdentityConfigurationError(
            "The configured staff record has an unsupported identity or role"
        ) from error
