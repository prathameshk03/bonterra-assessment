"""Participant lookup scoped to the trusted caller's nonprofit."""

from pathlib import Path

from bonterra.database import connect
from bonterra.models.schemas import ParticipantRecord, StaffIdentity
from bonterra.services.errors import ValidationError


def list_participants(
    identity: StaffIdentity,
    search: str | None = None,
    database_path: str | Path | None = None,
) -> list[ParticipantRecord]:
    """List this nonprofit's participants in name then ID order."""
    if search is not None and not isinstance(search, str):
        raise ValidationError("Search must be a string")
    search = search.strip() if search else None

    connection = connect(database_path)
    try:
        rows = connection.execute(
            "SELECT id, name FROM participant "
            "WHERE nonprofit_id = ? "
            "AND (? IS NULL OR instr(lower(name), lower(?)) > 0) "
            "ORDER BY name COLLATE NOCASE, id",
            (identity.nonprofit_id, search, search),
        ).fetchall()
    finally:
        connection.close()
    return [ParticipantRecord(participant_id=row["id"], name=row["name"]) for row in rows]
