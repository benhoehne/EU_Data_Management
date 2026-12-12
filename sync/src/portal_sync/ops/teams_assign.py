"""``portal-sync teams assign``: the operator assigns a proposal or project to a team (contract v1.8).

The operator may always reassign or release (no membership check, no base check); the change is
written the way an applied ``assign_team`` is (``record_teams`` version +1, ``edit_log`` row
``assign_team`` with author ``operator`` and ``changeset_id`` NULL) and published by the next ``cycle``.
Guards: refused on a handed-over machine (36), on a master behind the code (2) and on a master behind
the shared folder (35), under the cycle lock (``fields_apply.run_on_master``)."""
from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import PortalSyncError
from ..publishing.files import now_iso
from ..services import record_teams
from .contract import ENTITY_TABLES

OPERATOR = "operator"


class AssignError(PortalSyncError):
    """The record or team cannot be resolved (unknown, ambiguous, merged away without survivor)."""

    code = "ASSIGN"
    exit_code = 3


def resolve_reference(session: Session, entity: str, reference: str) -> tuple[str, str | None]:
    """The record the operator means: the id, else the portal ``source_number``, else the
    ``source_key``; it must be unique.  A merged record resolves to its survivor (a note says so)."""
    if entity not in ENTITY_TABLES:
        raise AssignError(f"entity must be 'proposal' or 'project', not {entity!r}")
    table = ENTITY_TABLES[entity]
    for column in ("id", "source_number", "source_key"):
        rows = [r[0] for r in session.execute(
            text(f"SELECT id FROM {table} WHERE {column} = :r ORDER BY id"), {"r": reference})]
        if len(rows) > 1:
            raise AssignError(
                f"'{reference}' matches {len(rows)} {entity}s by {column}; use the id")
        if rows:
            current, seen = rows[0], set()
            while True:
                merged = session.execute(
                    text(f"SELECT merged_into FROM {table} WHERE id=:i"), {"i": current}
                ).scalar()
                if merged is None:
                    break
                if current in seen:
                    raise AssignError("merge loop")
                seen.add(current)
                current = merged
            note = f"{rows[0]} is merged into {current}: assigning the surviving record" \
                if current != rows[0] else None
            return current, note
    raise AssignError(f"no {entity} '{reference}' (id, number or source key)")


def assign(session: Session, entity: str, reference: str, team_key: str | None) -> str:
    """Assign (or release with ``None``) one record; returns a one-line summary. The caller commits."""
    target, note = resolve_reference(session, entity, reference)
    if team_key is not None and not record_teams.team_exists(session, team_key):
        raise AssignError(f"unknown team '{team_key}' (see `portal-sync teams apply`)")
    own = record_teams.own_row(session, entity, target)
    prefix = f"{note}; " if note else ""
    if team_key == own.team_key:
        return f"{prefix}{entity} {target}: already {team_key or 'unassigned'} (nothing changed)"
    at = now_iso()
    version = record_teams.write_team(session, entity, target, team_key, by=OPERATOR, at=at,
                                      changeset_id=None)
    session.execute(
        text(
            "INSERT INTO edit_log (changeset_id, op_index, op, author, at, entity_type, "
            "entity_id, field_id, old_value, new_value, detail_json) VALUES "
            "(NULL, 0, 'assign_team', :a, :at, :et, :ei, NULL, :ov, :nv, :d)"),
        {"a": OPERATOR, "at": at, "et": entity, "ei": target, "ov": own.team_key, "nv": team_key,
         "d": json.dumps({"operator": True, "version": version}, sort_keys=True)})
    effective = record_teams.effective_team(session, entity, target)
    tail = ""
    if team_key is None and effective.team_key is not None:
        tail = f" (a project without an own team inherits {effective.team_key})"
    return (f"{prefix}{entity} {target}: {own.team_key or 'unassigned'} -> "
            f"{team_key or 'unassigned'} (version {version}){tail}; publish with `portal-sync cycle`")
