"""Held operations (contract v1.5, plan D19): value-vs-value clashes the operator decides.

``list_held`` reads, ``resolve_held`` writes one decision.  Resolution never deletes anything: the
held row stays (status ``resolved``), the chosen value is written through the same value rules as
ingest (new ``value_version``), and an ``edit_log`` row (op ``resolve_held``, author ``operator``)
records old and new value.  The next ``cycle`` publishes it.

``entity_field_values.updated_by`` after a resolution: the **held author** when their value is kept
(``--keep held``: it is their edit, the operator only chose it), ``operator`` when the operator
typed a value (``--value`` / ``--clear``).  ``--keep current`` writes no value.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..errors import PortalSyncError
from ..publishing.files import now_iso
from ..services import record_teams
from .changesets import encode_value

OPERATOR = "operator"
DECISIONS = ("keep_held", "keep_current", "value")


class HeldError(PortalSyncError):
    """A hold cannot be resolved as asked (unknown id, already resolved, invalid value)."""

    code = "HELD"
    exit_code = 3


@dataclass(frozen=True)
class Held:
    id: int
    changeset_id: str
    op_index: int
    author: str
    entity_type: str
    entity_id: str
    field_id: str
    field_key: str | None
    field_label: str | None
    held_value: str | None
    base_value_version: int
    hold_current_value: str | None
    hold_current_version: int
    created_at: str
    status: str
    decision: str | None
    resolved_value: str | None
    decided_by: str | None
    decided_at: str | None
    now_value: str | None  # value in the master right now
    now_version: int


_TEAM = f"h.field_id = '{record_teams.HELD_TEAM_MARKER}'"
_SELECT = (
    f"SELECT h.*, CASE WHEN {_TEAM} THEN 'team' ELSE f.key END AS field_key, "
    f"CASE WHEN {_TEAM} THEN 'Team' ELSE f.label END AS field_label, "
    f"CASE WHEN {_TEAM} THEN rt.team_key ELSE v.value END AS now_value, "
    f"CASE WHEN {_TEAM} THEN COALESCE(rt.version, 0) ELSE COALESCE(v.value_version, 0) END "
    "AS now_version FROM held_operations h "
    "LEFT JOIN field_definitions f ON f.id = h.field_id "
    "LEFT JOIN entity_field_values v ON v.entity_type = h.entity_type "
    "AND v.entity_id = h.entity_id AND v.field_id = h.field_id "
    "LEFT JOIN record_teams rt ON rt.entity_type = h.entity_type "
    "AND rt.entity_id = h.entity_id "
)


def _to_held(row) -> Held:
    return Held(
        id=row["id"], changeset_id=row["changeset_id"], op_index=row["op_index"],
        author=row["author"], entity_type=row["entity_type"], entity_id=row["entity_id"],
        field_id=row["field_id"], field_key=row["field_key"], field_label=row["field_label"],
        held_value=row["held_value"], base_value_version=row["base_value_version"],
        hold_current_value=row["current_value"], hold_current_version=row["current_version"],
        created_at=row["created_at"], status=row["status"], decision=row["decision"],
        resolved_value=row["resolved_value"], decided_by=row["decided_by"],
        decided_at=row["decided_at"], now_value=row["now_value"], now_version=row["now_version"])


def list_held(session: Session, *, include_resolved: bool = False) -> list[Held]:
    where = "" if include_resolved else "WHERE h.status = 'open' "
    rows = session.execute(text(_SELECT + where + "ORDER BY h.id")).mappings().all()
    return [_to_held(r) for r in rows]


def open_count(session: Session) -> int:
    return session.execute(
        text("SELECT COUNT(*) FROM held_operations WHERE status = 'open'")).scalar() or 0


def get_held(session: Session, held_id: int) -> Held | None:
    row = session.execute(text(_SELECT + "WHERE h.id = :i"), {"i": held_id}).mappings().first()
    return _to_held(row) if row else None


def parse_typed(ftype: str, raw: str):
    """Turn the command-line text into the JSON value a ``set_value`` of that type carries."""
    if ftype in ("text", "user", "choice", "date"):
        return raw
    if ftype == "number":
        try:
            dec = Decimal(raw.strip())
        except InvalidOperation as exc:
            raise HeldError(f"'{raw}' is not a number") from exc
        if not dec.is_finite():
            raise HeldError("number must be finite")
        return int(dec) if dec == dec.to_integral_value() and "." not in raw else float(dec)
    if ftype == "bool":
        low = raw.strip().lower()
        if low in ("true", "yes", "1"):
            return True
        if low in ("false", "no", "0"):
            return False
        raise HeldError("bool field needs true or false")
    raise HeldError(f"unknown field type {ftype}")


def resolve_held(
    session: Session, held_id: int, *, keep: str | None = None, value: str | None = None,
    clear: bool = False, by: str = OPERATOR,
) -> str:
    """Resolve one open hold; returns a one-line summary.  The caller commits."""
    chosen = sum(x is not None and x is not False for x in (keep, value, clear or None))
    if chosen != 1:
        raise HeldError("give exactly one of --keep current|held, --value <v>, --clear")
    if keep is not None and keep not in ("current", "held"):
        raise HeldError("--keep takes 'current' or 'held'")
    held = get_held(session, held_id)
    if held is None:
        raise HeldError(f"unknown held operation {held_id}")
    if held.status != "open":
        raise HeldError(
            f"held operation {held_id} is already resolved ({held.decision} by {held.decided_by})")
    if held.field_id == record_teams.HELD_TEAM_MARKER:
        return _resolve_team(session, held, keep=keep, value=value, clear=clear, by=by)
    definition = session.execute(
        text("SELECT * FROM field_definitions WHERE id = :i"), {"i": held.field_id}
    ).mappings().first()
    if definition is None:
        raise HeldError("the field no longer exists")

    at = now_iso()
    decision: str
    new: str | None
    write = True
    writer = by
    if keep == "current":
        decision, new, write = "keep_current", held.now_value, False
    else:
        if definition["archived_at"]:
            raise HeldError(
                f"field '{definition['key']}' is archived: use --keep current (or unarchive it)")
        choices = json.loads(definition["choices_json"]) if definition["choices_json"] else None
        if keep == "held":
            decision, new, writer = "keep_held", held.held_value, held.author
            if new is not None and definition["type"] == "choice" and new not in (choices or []):
                raise HeldError("the held value is no longer one of the field's choices")
        else:
            decision = "value"
            typed = None if clear else parse_typed(definition["type"], value or "")
            try:
                new = encode_value(definition["type"], choices, typed)
            except ValueError as exc:
                raise HeldError(f"invalid value: {exc}") from exc
    old = held.now_value
    if write and (new != old or held.now_version == 0):
        params = {"e": held.entity_type, "i": held.entity_id, "f": held.field_id, "v": new,
                  "by": writer, "at": at}
        if held.now_version == 0:
            session.execute(text(
                "INSERT INTO entity_field_values (entity_type, entity_id, field_id, value, "
                "value_version, updated_by, updated_at) VALUES (:e,:i,:f,:v,1,:by,:at)"), params)
        else:
            session.execute(text(
                "UPDATE entity_field_values SET value=:v, value_version=value_version+1, "
                "updated_by=:by, updated_at=:at WHERE entity_type=:e AND entity_id=:i "
                "AND field_id=:f"), params)
    session.execute(
        text(
            "UPDATE held_operations SET status='resolved', decision=:d, resolved_value=:rv, "
            "decided_by=:by, decided_at=:at WHERE id=:i"),
        {"d": decision, "rv": new if write else old, "by": by, "at": at, "i": held_id})
    session.execute(
        text(
            "INSERT INTO edit_log (changeset_id, op_index, op, author, at, entity_type, "
            "entity_id, field_id, old_value, new_value, detail_json) VALUES "
            "(NULL, 0, 'resolve_held', :a, :at, :et, :ei, :fi, :ov, :nv, :d)"),
        {"a": by, "at": at, "et": held.entity_type, "ei": held.entity_id, "fi": held.field_id,
         "ov": old, "nv": new if write else old,
         "d": json.dumps({"held_id": held_id, "decision": decision, "held_author": held.author,
                          "held_changeset": held.changeset_id, "held_op_index": held.op_index},
                         sort_keys=True)})
    shown = (new if write else old)
    return (f"held #{held_id} resolved ({decision}): "
            f"{definition['key']} = {shown!r} (was {old!r}); publish with `portal-sync cycle`")



def _resolve_team(session: Session, held: Held, *, keep: str | None, value: str | None,
                  clear: bool, by: str) -> str:
    """A held ``assign_team`` (contract v1.8): ``--keep held`` assigns the held team, ``--value
    <team key>`` / ``--clear`` (release) write the operator's choice, ``--keep current`` writes
    nothing.  The operator may always decide (no membership check).  ``record_teams.updated_by`` is
    the held author for ``--keep held`` and ``operator`` otherwise."""
    at = now_iso()
    old = held.now_value
    write, writer = True, by
    if keep == "current":
        decision, new, write = "keep_current", old, False
    elif keep == "held":
        decision, new, writer = "keep_held", held.held_value, held.author
    else:
        decision = "value"
        new = None if clear else (value or "").strip()
        if not clear and not new:
            raise HeldError("give a team key, or --clear to release the record")
    if write and new is not None and not record_teams.team_exists(session, new):
        raise HeldError(f"unknown team '{new}'")
    if write and new != old:
        record_teams.write_team(session, held.entity_type, held.entity_id, new, by=writer, at=at,
                                changeset_id=None)
    session.execute(
        text(
            "UPDATE held_operations SET status='resolved', decision=:d, resolved_value=:rv, "
            "decided_by=:by, decided_at=:at WHERE id=:i"),
        {"d": decision, "rv": new if write else old, "by": by, "at": at, "i": held.id})
    session.execute(
        text(
            "INSERT INTO edit_log (changeset_id, op_index, op, author, at, entity_type, "
            "entity_id, field_id, old_value, new_value, detail_json) VALUES "
            "(NULL, 0, 'resolve_held', :a, :at, :et, :ei, NULL, :ov, :nv, :d)"),
        {"a": by, "at": at, "et": held.entity_type, "ei": held.entity_id, "ov": old,
         "nv": new if write else old,
         "d": json.dumps({"held_id": held.id, "decision": decision, "kind": "assign_team",
                          "held_author": held.author, "held_changeset": held.changeset_id,
                          "held_op_index": held.op_index}, sort_keys=True)})
    shown = new if write else old
    return (f"held #{held.id} resolved ({decision}): team = {shown!r} (was {old!r}); "
            "publish with `portal-sync cycle`")
