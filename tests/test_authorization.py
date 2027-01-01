"""Trusted identity resolution, role checks, and nonprofit isolation tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from bonterra.authorization import (
    ForbiddenError,
    InaccessibleRecordError,
    require_nonprofit_ownership,
    require_role,
)
from bonterra.config import STAFF_ID_ENV
from bonterra.identity import IdentityConfigurationError, resolve_identity
from bonterra.models.schemas import StaffRole


def test_resolve_identity_from_trusted_environment(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_manager_1")

    identity = resolve_identity(seeded_database)

    assert identity.staff_id == "cb_manager_1"
    assert identity.nonprofit_id == "cb"
    assert identity.role is StaffRole.PROGRAM_MANAGER


@pytest.mark.parametrize("configured_value", [None, "", "   "])
def test_missing_or_blank_identity_is_rejected(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
    configured_value: str | None,
) -> None:
    if configured_value is None:
        monkeypatch.delenv(STAFF_ID_ENV, raising=False)
    else:
        monkeypatch.setenv(STAFF_ID_ENV, configured_value)

    with pytest.raises(IdentityConfigurationError, match=STAFF_ID_ENV):
        resolve_identity(seeded_database)


def test_unknown_identity_is_rejected(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "unknown_fixture")

    with pytest.raises(IdentityConfigurationError, match="seeded staff record"):
        resolve_identity(seeded_database)


@pytest.mark.parametrize(
    ("staff_id", "required_role", "allowed"),
    [
        ("cb_caseworker_1", StaffRole.CASE_WORKER, True),
        ("cb_caseworker_1", StaffRole.PROGRAM_MANAGER, False),
        ("cb_manager_1", StaffRole.PROGRAM_MANAGER, True),
        ("cb_manager_1", StaffRole.FINANCE_STAFF, False),
        ("cb_finance_1", StaffRole.FINANCE_STAFF, True),
        ("cb_finance_1", StaffRole.CASE_WORKER, False),
    ],
)
def test_role_restrictions(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
    staff_id: str,
    required_role: StaffRole,
    allowed: bool,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, staff_id)
    identity = resolve_identity(seeded_database)

    if allowed:
        require_role(identity, required_role)
    else:
        with pytest.raises(ForbiddenError) as error:
            require_role(identity, required_role)
        assert error.value.code == "FORBIDDEN"


def test_nonprofit_isolation_returns_not_found_for_other_tenant(
    seeded_database: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STAFF_ID_ENV, "cb_caseworker_1")
    identity = resolve_identity(seeded_database)

    require_nonprofit_ownership(identity, "cb")
    with pytest.raises(InaccessibleRecordError) as error:
        require_nonprofit_ownership(identity, "np2")
    assert error.value.code == "NOT_FOUND"
