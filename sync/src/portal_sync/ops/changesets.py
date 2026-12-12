"""Changeset ingest (cycle phase 1, plan A6): ``inbox/**/*.json`` -> master database.

One transaction per changeset; the changeset id makes it idempotent (a duplicate or an
OneDrive conflict copy ``... -PC-NAME.json`` with the same id is a no-op).  Operations are
applied in order; an operation that conflicts is recorded for the author (``applied_changesets.
results_json``, shown in the app after the next snapshot) and does not block the others.

Disposition of every inbox file is returned, nothing is moved here (phase 8 does that, and
never in a dry run).
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..publishing.files import now_iso
from ..services import record_teams, user_fields
from .contract import CHANGESET_FORMAT_VERSION, ENTITY_TABLES, validator
from .layout import SharedLayout, sha256_bytes
from .matching_hooks import MATCH_OPS, MatchConflict, MatchingHooks

MAX_FILE_BYTES = 10 * 1024 * 1024
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MERGE_CHAIN_LIMIT = 50


@dataclass
class OpResult:
    status: str  # applied | noop | conflict | held (contract v1.5)
    reason: str | None = None


@dataclass
class FileOutcome:
    path: Path
    sha256: str
    changeset_id: str | None
    # archive: recorded in the database, move to local archive; leave: try again next run;
    # reject: unusable, move to inbox-rejected/ (reason attached).
    disposition: str
    # applied | partial | conflict | rejected | duplicate | pending | error
    status: str
    reason: str | None = None


@dataclass
class IngestResult:
    files: list[FileOutcome] = field(default_factory=list)
    applied_ids: list[str] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for f in self.files if f.status == status)

    def summary(self) -> str:
        parts = [
            f"{self.count(s)} {s}"
            for s in ("applied", "partial", "conflict", "rejected", "duplicate", "pending", "error")
            if self.count(s)
        ]
        return f"{len(self.files)} file(s): " + (", ".join(parts) if parts else "nothing to do")


def list_inbox_files(layout: SharedLayout) -> list[Path]:
    found: list[Path] = []
    for folder, _dirs, names in os.walk(layout.inbox):
        for name in names:
            if name.lower().endswith(".json") and not name.startswith("."):
                found.append(Path(folder) / name)
    return sorted(found, key=lambda p: str(p))


# ---------------------------------------------------------------- values -----------------------
def encode_value(ftype: str, choices: list[str] | None, value) -> str | None:
    """Encode a JSON value for ``entity_field_values.value``; raises ValueError if invalid."""
    if value is None:
        return None
    if ftype in ("text", "user"):
        if not isinstance(value, str):
            raise ValueError(f"field type {ftype} needs a string")
        return value
    if ftype == "choice":
        if not isinstance(value, str) or value not in (choices or []):
            raise ValueError("value is not one of the field's choices")
        return value
    if ftype == "date":
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("date must be YYYY-MM-DD")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("not a valid calendar date") from exc
        return value
    if ftype == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("number field needs a JSON number")
        try:
            dec = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError("not a number") from exc
        if not dec.is_finite():
            raise ValueError("number must be finite")
        return format(dec, "f")
    if ftype == "bool":
        if not isinstance(value, bool):
            raise ValueError("bool field needs true/false")
        return "true" if value else "false"
    raise ValueError(f"unknown field type {ftype}")


# ---------------------------------------------------------------- database helpers -------------
def _log(session, cs, idx, op, entity_type=None, entity_id=None, field_id=None,
         old=None, new=None, detail=None):
    session.execute(
        text(
            "INSERT INTO edit_log (changeset_id, op_index, op, author, at, entity_type, "
            "entity_id, field_id, old_value, new_value, detail_json) VALUES "
            "(:cs, :i, :op, :a, :at, :et, :ei, :fi, :ov, :nv, :d)"
        ),
        {"cs": cs["changeset_id"], "i": idx, "op": op, "a": cs["author"], "at": cs["created_at"],
         "et": entity_type, "ei": entity_id, "fi": field_id, "ov": old, "nv": new,
         "d": json.dumps(detail, sort_keys=True) if detail else None},
    )


def _field(session, field_id, aliases):
    field_id = aliases.get(field_id, field_id)
    row = session.execute(
        text("SELECT * FROM field_definitions WHERE id = :i"), {"i": field_id}
    ).mappings().first()
    if row is None:
        # field defined by an earlier changeset whose definition was merged into another one
        alias = session.execute(
            text(
                "SELECT detail_json FROM edit_log WHERE op='define_field' AND field_id=:i "
                "AND detail_json LIKE '%alias_of%' ORDER BY id LIMIT 1"
            ),
            {"i": field_id},
        ).scalar()
        if alias:
            target = json.loads(alias).get("alias_of")
            row = session.execute(
                text("SELECT * FROM field_definitions WHERE id = :i"), {"i": target}
            ).mappings().first()
    return row


def _resolve_entity(session, entity_type: str, entity_id: str):
    """Follow ``merged_into`` to the surviving record. Returns (final_id, redirected, error)."""
    table = ENTITY_TABLES[entity_type]
    current, seen = entity_id, {entity_id}
    for _ in range(MERGE_CHAIN_LIMIT):
        row = session.execute(
            text(f"SELECT id, merged_into FROM {table} WHERE id = :i"), {"i": current}
        ).first()
        if row is None:
            return None, False, f"unknown {entity_type} {current}"
        if not row[1]:
            return current, current != entity_id, None
        if row[1] in seen:
            return None, False, f"merge loop at {current}"
        seen.add(row[1])
        current = row[1]
    return None, False, "merge chain too long"


# ---------------------------------------------------------------- operations -------------------
def _op_set_value(session, cs, idx, op, aliases) -> OpResult:
    definition = _field(session, op["field_id"], aliases)
    if definition is None:
        return OpResult("conflict", "unknown field")
    if definition["owner"] != "user":
        return OpResult("conflict", "field is not editable (portal field)")
    if definition["archived_at"]:
        return OpResult("conflict", "field is archived")
    if definition["entity_type"] != op["entity_type"]:
        return OpResult("conflict", "field belongs to another entity type")
    reason = user_fields.edit_conflict(session, definition, cs["author"])
    if reason:
        return OpResult("conflict", reason)
    target, redirected, error = _resolve_entity(session, op["entity_type"], op["entity_id"])
    if error:
        return OpResult("conflict", error)
    choices = json.loads(definition["choices_json"]) if definition["choices_json"] else None
    try:
        new = encode_value(definition["type"], choices, op["value"])
    except ValueError as exc:
        return OpResult("conflict", f"invalid value: {exc}")
    row = session.execute(
        text(
            "SELECT value, value_version FROM entity_field_values "
            "WHERE entity_type=:e AND entity_id=:i AND field_id=:f"
        ),
        {"e": op["entity_type"], "i": target, "f": definition["id"]},
    ).first()
    current_version = row[1] if row else 0
    if (row is None and new is None) or (row is not None and row[0] == new):
        return OpResult("noop", "value already set")
    if op["base_value_version"] != current_version:
        # contract v1.5: a value-vs-value clash is held for the operator, not the author's problem
        session.execute(
            text(
                "INSERT INTO held_operations (changeset_id, op_index, author, entity_type, "
                "entity_id, field_id, held_value, base_value_version, current_value, "
                "current_version, created_at, status) VALUES "
                "(:cs,:i,:a,:e,:t,:f,:hv,:b,:cv,:v,:at,'open')"
            ),
            {"cs": cs["changeset_id"], "i": idx, "a": cs["author"], "e": op["entity_type"],
             "t": target, "f": definition["id"], "hv": new, "b": op["base_value_version"],
             "cv": row[0] if row else None, "v": current_version, "at": now_iso()},
        )
        return OpResult(
            "held",
            f"held for the operator: base_value_version {op['base_value_version']} != "
            f"current {current_version} and the value differs",
        )
    params = {"e": op["entity_type"], "i": target, "f": definition["id"], "v": new,
              "by": cs["author"], "at": cs["created_at"]}
    if row is None:
        session.execute(
            text(
                "INSERT INTO entity_field_values (entity_type, entity_id, field_id, value, "
                "value_version, updated_by, updated_at) VALUES (:e,:i,:f,:v,1,:by,:at)"
            ),
            params,
        )
    else:
        session.execute(
            text(
                "UPDATE entity_field_values SET value=:v, value_version=value_version+1, "
                "updated_by=:by, updated_at=:at WHERE entity_type=:e AND entity_id=:i "
                "AND field_id=:f"
            ),
            params,
        )
    detail = {"redirected_from": op["entity_id"]} if redirected else None
    _log(session, cs, idx, "set_value", op["entity_type"], target, definition["id"],
         row[0] if row else None, new, detail)
    return OpResult("applied", f"redirected to {target}" if redirected else None)


def _op_define_field(session, cs, idx, op, aliases) -> OpResult:
    etype, key = op["entity_type"], op["key"]
    out = user_fields.define_field(
        session, field_id=op["field_id"], entity_type=etype, key=key, label=op["label"],
        type=op["type"], is_match_key=bool(op.get("is_match_key")), choices=op.get("choices"),
        created_by=cs["author"], at=cs["created_at"], team=op.get("team"), check_member=True,
        # contract v1.4: the owner is the author, never a free-text value
        personal_for=cs["author"] if op.get("personal") else None,
    )
    if out.alias_of:
        aliases[op["field_id"]] = out.alias_of
        _log(session, cs, idx, "define_field", etype, None, op["field_id"], None, None,
             {"key": key, "alias_of": out.alias_of})
    elif out.status == "applied":
        _log(session, cs, idx, "define_field", etype, None, op["field_id"], None, None,
             {"key": key, "type": op["type"],
              **({"team": op["team"]} if op.get("team") else {}),
              **({"personal": True} if op.get("personal") else {})})
    return OpResult(out.status, out.reason)


def _op_add_choices(session, cs, idx, op, aliases) -> OpResult:
    definition = _field(session, op["field_id"], aliases)
    if definition is None:
        return OpResult("conflict", "unknown field")
    reason = user_fields.edit_conflict(session, definition, cs["author"])
    if reason:
        return OpResult("conflict", reason)
    out = user_fields.add_choices(session, definition, op["choices"])
    if out.added:
        _log(session, cs, idx, "add_choices", definition["entity_type"], None, definition["id"],
             None, None, {"added": list(out.added)})
    return OpResult(out.status, out.reason)


def _op_archive_field(session, cs, idx, op, aliases) -> OpResult:
    definition = _field(session, op["field_id"], aliases)
    if definition is None:
        return OpResult("conflict", "unknown field")
    if definition["archived_at"]:
        return OpResult("noop", "already archived")
    reason = user_fields.edit_conflict(session, definition, cs["author"])
    if reason:
        return OpResult("conflict", reason)
    if definition["created_by"] == "system" or (
        definition["is_match_key"] and definition["key"] == "pi"
    ):
        return OpResult("conflict", "predefined match key cannot be archived")
    session.execute(
        text("UPDATE field_definitions SET archived_at=:at WHERE id=:i"),
        {"at": cs["created_at"], "i": definition["id"]},
    )
    _log(session, cs, idx, "archive_field", definition["entity_type"], None, definition["id"])
    return OpResult("applied")


def _op_set_team(session, cs, idx, op) -> OpResult:
    """Contract v1.6: the author joins one team (``team_key``) or leaves every team (null).

    One team at a time: joining removes the author from every other team.  Names are compared as
    the app writes them (``user_key``), so a member the operator typed as ``Person 1`` is the
    author ``Person_1``.  Self-declared names: a guard against mistakes, not security."""
    team_key = op["team_key"]
    author_key = user_fields.user_key(cs["author"])
    if team_key is not None and session.execute(
        text("SELECT 1 FROM teams WHERE key=:k"), {"k": team_key}
    ).first() is None:
        return OpResult("conflict", f"unknown team '{team_key}'")
    rows = [
        (r[0], r[1]) for r in session.execute(
            text('SELECT team_key, "user" FROM team_members ORDER BY team_key, "user"'))
        if user_fields.user_key(r[1]) == author_key
    ]
    before = sorted({k for k, _u in rows})
    if before == ([] if team_key is None else [team_key]):
        return OpResult("noop", "already in that team" if team_key else "not in any team")
    for key, user in rows:
        if key != team_key:
            session.execute(
                text('DELETE FROM team_members WHERE team_key=:k AND "user"=:u'),
                {"k": key, "u": user})
    if team_key is not None and team_key not in before:
        session.execute(text('INSERT INTO team_members (team_key, "user") VALUES (:k,:u)'),
                        {"k": team_key, "u": cs["author"]})
    _log(session, cs, idx, "set_member_team", None, None, None,
         ",".join(before) or None, team_key, {"user": cs["author"], "from": before, "to": team_key})
    return OpResult("applied")


def _op_assign_team(session, cs, idx, op) -> OpResult:
    """Contract v1.8: assign a proposal/project to one team or release it (prediction rule in
    ``contracts/schema.md``; the rules themselves are ``record_teams.decide``)."""
    target, redirected, error = _resolve_entity(session, op["entity_type"], op["entity_id"])
    if error:
        return OpResult("conflict", error)
    team_key, base = op["team_key"], op["base_version"]
    decision = record_teams.decide(session, op["entity_type"], target, team_key, base,
                                   cs["author"])
    if decision.status == "held":
        own = record_teams.own_row(session, op["entity_type"], target)
        session.execute(
            text(
                "INSERT INTO held_operations (changeset_id, op_index, author, entity_type, "
                "entity_id, field_id, held_value, base_value_version, current_value, "
                "current_version, created_at, status) VALUES "
                "(:cs,:i,:a,:e,:t,:f,:hv,:b,:cv,:v,:at,'open')"
            ),
            {"cs": cs["changeset_id"], "i": idx, "a": cs["author"], "e": op["entity_type"],
             "t": target, "f": record_teams.HELD_TEAM_MARKER, "hv": team_key, "b": base,
             "cv": own.team_key, "v": own.version, "at": now_iso()},
        )
    if decision.status != "applied":
        return OpResult(decision.status, decision.reason)
    old = record_teams.own_row(session, op["entity_type"], target).team_key
    record_teams.write_team(session, op["entity_type"], target, team_key, by=cs["author"],
                            at=cs["created_at"], changeset_id=cs["changeset_id"])
    detail = {"redirected_from": op["entity_id"]} if redirected else None
    _log(session, cs, idx, "assign_team", op["entity_type"], target, None, old, team_key, detail)
    return OpResult("applied", f"redirected to {target}" if redirected else None)


def _call_hook(hook, session, cs, **kwargs) -> OpResult:
    try:
        result = hook(session, author=cs["author"], changeset_id=cs["changeset_id"],
                      at=cs["created_at"], **kwargs)
    except MatchConflict as exc:
        return OpResult("conflict", str(exc))
    if isinstance(result, dict):
        return OpResult(result.get("status", "applied"), result.get("reason"))
    return OpResult("applied")


def _op_decide_match(session, cs, idx, op, hooks) -> OpResult:
    if op["base_status"] != "open":
        return OpResult("conflict", f"base_status is '{op['base_status']}', decisions need 'open'")
    row = session.execute(
        text("SELECT status, decided_by FROM match_candidates WHERE id=:i"),
        {"i": op["candidate_id"]},
    ).first()
    if row is None:
        return OpResult("conflict", "unknown candidate")
    if row[0] != "open":
        who = f" by {row[1]}" if row[1] else ""
        return OpResult("conflict", f"candidate already {row[0]}{who}")
    result = _call_hook(hooks.decide_match, session, cs,
                        candidate_id=op["candidate_id"], decision=op["decision"])
    if result.status != "conflict":
        _log(session, cs, idx, "decide_match", detail={
            "candidate_id": op["candidate_id"], "decision": op["decision"]})
    return result


def _op_create_match(session, cs, idx, op, hooks) -> OpResult:
    kind, left, right = op["kind"], op["left_id"], op["right_id"]
    if left == right:
        return OpResult("conflict", "left and right are the same record")
    left_type = "proposal"
    right_type = "project" if kind == "proposal_project" else "proposal"
    for etype, rid in ((left_type, left), (right_type, right)):
        found = session.execute(
            text(f"SELECT 1 FROM {ENTITY_TABLES[etype]} WHERE id=:i"), {"i": rid}
        ).first()
        if found is None:
            return OpResult("conflict", f"unknown {etype} {rid}")
    result = _call_hook(hooks.create_match, session, cs, kind=kind, left_id=left,
                        right_id=right, note=op.get("note"))
    if result.status != "conflict":
        _log(session, cs, idx, "create_match", detail={"kind": kind, "left_id": left,
                                                          "right_id": right})
    return result


def _op_undo_merge(session, cs, idx, op, hooks) -> OpResult:
    row = session.execute(
        text("SELECT undone_at FROM merge_log WHERE id=:i"), {"i": op["merge_id"]}
    ).first()
    if row is None:
        return OpResult("conflict", "unknown merge")
    if row[0]:
        return OpResult("conflict", "merge was already undone")
    result = _call_hook(hooks.undo_merge, session, cs, merge_id=op["merge_id"])
    if result.status != "conflict":
        _log(session, cs, idx, "undo_merge", detail={"merge_id": op["merge_id"]})
    return result


def apply_changeset(session: Session, cs: dict, hooks: MatchingHooks) -> tuple[str, list[dict]]:
    """Apply all operations of a validated changeset; returns (status, per-op results)."""
    aliases: dict[str, str] = {}
    results: list[dict] = []
    for idx, op in enumerate(cs["operations"]):
        name = op["op"]
        if name == "set_value":
            res = _op_set_value(session, cs, idx, op, aliases)
        elif name == "define_field":
            res = _op_define_field(session, cs, idx, op, aliases)
        elif name == "archive_field":
            res = _op_archive_field(session, cs, idx, op, aliases)
        elif name == "add_choices":
            res = _op_add_choices(session, cs, idx, op, aliases)
        elif name == "set_team":
            res = _op_set_team(session, cs, idx, op)
        elif name == "assign_team":
            res = _op_assign_team(session, cs, idx, op)
        elif name == "decide_match":
            res = _op_decide_match(session, cs, idx, op, hooks)
        elif name == "create_match":
            res = _op_create_match(session, cs, idx, op, hooks)
        else:
            res = _op_undo_merge(session, cs, idx, op, hooks)
        entry = {"op_index": idx, "status": res.status}
        if res.reason:
            entry["reason"] = res.reason
        results.append(entry)
    return changeset_status(results), results


def changeset_status(results: list[dict]) -> str:
    """Changeset-level status.  ``applied_changesets.status`` has a CHECK constraint (applied |
    partial | conflict | rejected) that installed readers rely on, so contract v1.5 adds no new
    value: a changeset with a held operation is ``partial`` (``conflict`` only if every operation
    conflicted).  The per-operation ``held`` result in ``results_json`` is what tells them apart."""
    conflicts = sum(1 for r in results if r["status"] == "conflict")
    held = sum(1 for r in results if r["status"] == "held")
    if conflicts == 0 and held == 0:
        return "applied"
    return "conflict" if conflicts == len(results) else "partial"


# ---------------------------------------------------------------- ingest -----------------------
def _record(session, cs_id, status, reason, author, results, app_version=None, base_seq=None):
    session.execute(
        text(
            "INSERT INTO applied_changesets (changeset_id, status, reason, applied_at, author, "
            "results_json, app_version, base_snapshot_seq) VALUES (:i,:s,:r,:t,:a,:j,:v,:b)"
        ),
        {"i": cs_id, "s": status, "r": reason, "t": now_iso(), "a": author,
         "j": json.dumps(results) if results is not None else None, "v": app_version,
         "b": base_seq},
    )


def _known(session, cs_id: str) -> bool:
    return session.execute(
        text("SELECT 1 FROM applied_changesets WHERE changeset_id=:i"), {"i": cs_id}
    ).first() is not None


def _needs_missing_hook(cs: dict, hooks: MatchingHooks) -> str | None:
    for op in cs["operations"]:
        if op["op"] in MATCH_OPS and hooks.for_op(op["op"]) is None:
            return op["op"]
    return None


def ingest_inbox(
    session: Session,
    layout: SharedLayout,
    *,
    quarantine_hours: int,
    hooks: MatchingHooks,
    files: list[Path] | None = None,
) -> IngestResult:
    result = IngestResult()
    schema_validator = validator("changeset.schema.json")
    parsed: list[tuple[dict, Path, str]] = []

    for path in files if files is not None else list_inbox_files(layout):
        try:
            raw = path.read_bytes() if os.path.getsize(path) <= MAX_FILE_BYTES else None
        except OSError as exc:
            result.files.append(FileOutcome(path, "", None, "leave", "pending",
                                            f"cannot read yet ({exc})"))
            continue
        if raw is None:
            result.files.append(FileOutcome(path, "", None, "reject", "rejected",
                                            f"file larger than {MAX_FILE_BYTES} bytes"))
            continue
        digest = sha256_bytes(raw)
        try:
            doc = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            # clamp: on Windows a just-written file's mtime can be slightly ahead of time.time()
            age_h = max(0.0, (time.time() - os.path.getmtime(path)) / 3600)
            if quarantine_hours > 0 and age_h < quarantine_hours:
                result.files.append(FileOutcome(
                    path, digest, None, "leave", "pending",
                    f"not parseable yet (partial or still syncing): {exc}"))
            else:
                result.files.append(FileOutcome(
                    path, digest, None, "reject", "rejected",
                    f"not parseable after {quarantine_hours} h: {exc}"))
            continue
        cs_id = doc.get("changeset_id") if isinstance(doc, dict) else None
        cs_id = cs_id if isinstance(cs_id, str) and UUID_RE.match(cs_id) else None
        if not isinstance(doc, dict):
            result.files.append(FileOutcome(path, digest, None, "reject", "rejected",
                                            "top level is not a JSON object"))
            continue
        if _known(session, cs_id) if cs_id else False:
            result.files.append(FileOutcome(path, digest, cs_id, "archive", "duplicate",
                                            "changeset_id already ingested"))
            continue
        fmt = doc.get("format_version")
        errors: list[str] = []
        if fmt != CHANGESET_FORMAT_VERSION:
            errors = [f"unsupported format_version {fmt!r}: update the app"]
        else:
            errors = sorted(e.message for e in schema_validator.iter_errors(doc))[:5]
        if errors:
            reason = "; ".join(errors)
            if cs_id:
                _record(session, cs_id, "rejected", reason,
                        str(doc.get("author"))[:40] if doc.get("author") else None, None)
                session.commit()
                result.files.append(FileOutcome(path, digest, cs_id, "archive", "rejected", reason))
            else:
                result.files.append(FileOutcome(path, digest, None, "reject", "rejected", reason))
            continue
        parsed.append((doc, path, digest))

    parsed.sort(key=lambda item: (item[0]["created_at"], item[0]["changeset_id"]))
    seen: set[str] = set()
    for cs, path, digest in parsed:
        cs_id = cs["changeset_id"]
        if cs_id in seen or _known(session, cs_id):
            result.files.append(FileOutcome(path, digest, cs_id, "archive", "duplicate",
                                            "changeset_id already ingested"))
            continue
        missing = _needs_missing_hook(cs, hooks)
        if missing:
            result.files.append(FileOutcome(
                path, digest, cs_id, "leave", "pending",
                f"contains {missing}: matching module not available yet"))
            continue
        try:
            status, results = apply_changeset(session, cs, hooks)
            reason = None
            if status != "applied":
                n = sum(1 for r in results if r["status"] == "conflict")
                h = sum(1 for r in results if r["status"] == "held")
                parts = []
                if n:
                    parts.append(f"{n} of {len(results)} operations conflicted")
                if h:
                    parts.append(f"{h} held for the operator")
                reason = "; ".join(parts)
            _record(session, cs_id, status, reason, cs["author"], results,
                    cs["app_version"], cs["base_snapshot_seq"])
            session.commit()
        except Exception as exc:  # noqa: BLE001 - one bad changeset must not stop the run
            session.rollback()
            result.files.append(FileOutcome(path, digest, cs_id, "leave", "error",
                                            f"{type(exc).__name__}: {exc}"))
            continue
        seen.add(cs_id)
        result.applied_ids.append(cs_id)
        result.files.append(FileOutcome(path, digest, cs_id, "archive", status, reason))
    return result
