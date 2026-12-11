"""``portal-sync fields apply``: predefine user fields from a local TOML file (contract v1.2).

An explicit operator step like ``cycle``: it writes to the master (author ``operator``), through
the same service functions as the changeset ingest (``services/user_fields``), under the cycle
lock and refused on a handed-over master.  It only ever defines fields, appends choices and
updates a label; it never removes, renames or archives anything, and it never touches values.
The whole file is validated first and the database part runs in one transaction: any error
leaves the master unchanged.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import AppConfig, resolve_local_path
from ..errors import ConfigurationError
from ..persistence import database
from ..publishing.files import now_iso
from ..services import user_fields
from .handover import _shared_pair, ensure_not_handed_over, guard_not_stale
from .lock import FileLock
from .schema import ensure_schema_current

OPERATOR = "operator"
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
FIELD_TYPES = ("text", "number", "date", "bool", "choice", "user")
ENTITY_TYPES = ("proposal", "project")
ALLOWED_KEYS = {"key", "label", "type", "entity_types", "choices", "personal_for"}
BAD_NAME_CHARS = set('\\/:*?"<>|')


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    type: str
    entity_types: tuple[str, ...]
    choices: tuple[str, ...] | None = None
    personal_for: str | None = None  # contract v1.4: user name; the field is that user's personal field


def parse_fields(raw: str) -> list[FieldSpec]:
    """Validate the whole file; raises ConfigurationError listing every problem."""
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigurationError(f"fields file is not valid TOML: {exc}") from exc
    errors: list[str] = []
    for extra in sorted(set(data) - {"field"}):
        errors.append(f"unknown top-level entry '{extra}' (only [[field]] tables are allowed)")
    entries = data.get("field")
    if not isinstance(entries, list) or not entries or not all(isinstance(e, dict) for e in entries):
        raise ConfigurationError("fields file needs at least one [[field]] table")
    specs: list[FieldSpec] = []
    seen: set[str] = set()
    for n, entry in enumerate(entries, 1):
        where = f"field #{n}" + (f" ('{entry['key']}')" if isinstance(entry.get("key"), str) else "")
        problems: list[str] = []
        for extra in sorted(set(entry) - ALLOWED_KEYS):
            problems.append(f"unknown key '{extra}'")
        key, label, ftype = entry.get("key"), entry.get("label"), entry.get("type")
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):
            problems.append("key must match ^[a-z][a-z0-9_]{0,63}$")
        elif key in seen:
            problems.append("key appears twice (one definition per key)")
        else:
            seen.add(key)
        label = label.strip() if isinstance(label, str) else None
        if not label or len(label) > 100:
            problems.append("label must have 1-100 characters")
        if ftype not in FIELD_TYPES:
            problems.append(f"type must be one of {', '.join(FIELD_TYPES)}")
        etypes = entry.get("entity_types")
        if (not isinstance(etypes, list) or not etypes
                or any(e not in ENTITY_TYPES for e in etypes) or len(set(etypes)) != len(etypes)):
            problems.append("entity_types must be a non-empty list of proposal/project, no repeats")
            etypes = []
        choices = entry.get("choices")
        if ftype == "choice":
            if not isinstance(choices, list) or not choices or not all(
                    isinstance(c, str) for c in choices):
                problems.append("choices is required for type choice (non-empty list of strings)")
                choices = None
            else:
                choices = [c.strip() for c in choices]
                if any(not (1 <= len(c) <= 100) for c in choices):
                    problems.append("each choice must have 1-100 characters")
                elif len(set(choices)) != len(choices):
                    problems.append("choices must be unique")
        elif "choices" in entry:
            problems.append("choices is only allowed for type choice")
            choices = None
        personal = entry.get("personal_for")
        if "personal_for" in entry:
            if (not isinstance(personal, str) or not personal.strip() or len(personal.strip()) > 40
                    or any(c in BAD_NAME_CHARS or ord(c) < 32 for c in personal)):
                problems.append("personal_for must be a user name (1-40 characters, none of "
                                '\\ / : * ? " < > | or control characters)')
                personal = None
            else:
                personal = personal.strip()
        errors.extend(f"{where}: {p}" for p in problems)
        if not problems:
            specs.append(FieldSpec(key, label, ftype, tuple(etypes),
                                   tuple(choices) if choices is not None else None, personal))
    if errors:
        raise ConfigurationError("fields file invalid: " + "; ".join(errors))
    return specs


def load_fields_file(path: Path) -> list[FieldSpec]:
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigurationError(f"cannot read fields file {path}: {exc}") from exc
    return parse_fields(raw)


def _log(session: Session, op: str, entity_type: str, field_id: str, at: str, detail: dict) -> None:
    session.execute(
        text(
            "INSERT INTO edit_log (changeset_id, op_index, op, author, at, entity_type, "
            "entity_id, field_id, old_value, new_value, detail_json) VALUES "
            "(NULL, NULL, :op, :a, :at, :et, NULL, :fi, NULL, NULL, :d)"
        ),
        {"op": op, "a": OPERATOR, "at": at, "et": entity_type, "fi": field_id,
         "d": json.dumps(detail, sort_keys=True)},
    )


def apply_fields(session: Session, specs: list[FieldSpec], *, at: str | None = None) -> list[str]:
    """Apply ``specs`` in the open transaction (no commit). One result line per field and entity
    type; raises ConfigurationError (caller rolls back) if anything cannot be applied."""
    at = at or now_iso()
    lines: list[str] = []
    errors: list[str] = []
    for spec in specs:
        for etype in spec.entity_types:
            name = f"{etype}/{spec.key}"
            existing = user_fields.field_by_key(session, etype, spec.key)
            if existing is None:
                out = user_fields.define_field(
                    session, field_id=user_fields.deterministic_field_id(etype, spec.key),
                    entity_type=etype, key=spec.key, label=spec.label, type=spec.type,
                    choices=list(spec.choices) if spec.choices is not None else None,
                    created_by=OPERATOR, at=at, personal_for=spec.personal_for)
                if out.status != "applied" or out.alias_of:
                    errors.append(f"{name}: {out.reason or out.status}")
                    continue
                _log(session, "define_field", etype, user_fields.deterministic_field_id(
                    etype, spec.key), at, {"key": spec.key, "type": spec.type,
                                       **({"personal_for": user_fields.sanitize_name(
                                           spec.personal_for)} if spec.personal_for else {})})
                lines.append(f"{name}: defined")
                continue
            if existing["created_by"] == "system":
                lines.append(f"{name}: system field, unchanged")
                continue
            if existing["owner"] != "user":
                errors.append(f"{name}: is a portal field and cannot be changed")
                continue
            if existing["archived_at"]:
                errors.append(f"{name}: field is archived; the operator must decide (nothing "
                              "is un-archived by this command)")
                continue
            owner = existing["owner_user"]
            if not user_fields._same("owner_user", owner, user_fields.sanitize_name(
                    spec.personal_for) if spec.personal_for else None):
                errors.append(
                    f"{name}: exists "
                    + (f"as a personal field of {owner}" if owner else "as a shared/team field")
                    + "; the file says "
                    + (f"personal_for = {spec.personal_for!r}" if spec.personal_for
                       else "no personal_for")
                    + " (personal ownership is never changed by this command)")
                continue
            if existing["type"] != spec.type:
                errors.append(f"{name}: exists with type {existing['type']}, file says {spec.type}")
                continue
            parts: list[str] = []
            if spec.type == "choice":
                out = user_fields.add_choices(session, existing, list(spec.choices or ()))
                if out.status != "applied":
                    errors.append(f"{name}: {out.reason}")
                    continue
                if out.added:
                    _log(session, "add_choices", etype, existing["id"], at,
                         {"added": list(out.added)})
                    parts.append(f"choices +{len(out.added)}")
            if existing["label"] != spec.label:
                user_fields.set_label(session, existing["id"], spec.label)
                _log(session, "set_label", etype, existing["id"], at,
                     {"old": existing["label"], "new": spec.label})
                parts.append(f"label '{existing['label']}' -> '{spec.label}'")
            lines.append(f"{name}: " + (", ".join(parts) if parts else "unchanged"))
    if errors:
        raise ConfigurationError("fields not applied, nothing written: " + "; ".join(errors))
    return lines


def run_on_master(
    cfg: AppConfig, action, *, dry_run: bool, lock_path: Path | None, work_root: Path | None,
    tmp_prefix: str = "fields-", notes: list[str] | None = None,
):
    """Run ``action(session)`` on the master the way the operator commands do: under the cycle
    lock, refused on a handed-over machine (exit 36), refused when the master's schema is behind the
    code (exit 2) or the shared folder is ahead of the master (exit 35; skipped with a note in
    ``notes`` when [shared] or the key is not available or the folder is unreachable), one transaction (rolled back on any error
    and in a dry run, which works on a throw-away copy so the plan is exactly the real run)."""
    master = cfg.database_path()
    if not master.is_file():
        raise ConfigurationError(f"master database not found: {master}")
    with FileLock(lock_path or resolve_local_path("runtime/cycle.lock")):
        ensure_not_handed_over(master)  # exit 36
        ensure_schema_current(master)  # exit 2: `portal-sync db upgrade` first
        layout, pair, why = _shared_pair(cfg)
        if layout is None:
            if notes is not None:
                notes.append(f"note: stale-master check skipped ({why})")
        else:
            guard_not_stale(master, layout, pair)  # exit 35
        workdir = None
        target = master
        if dry_run:
            work_root = work_root or resolve_local_path("runtime/tmp")
            work_root.mkdir(parents=True, exist_ok=True)
            workdir = Path(tempfile.mkdtemp(prefix=tmp_prefix, dir=work_root))
            target = workdir / "master-copy.sqlite3"
            database.backup_database(master, target)
        engine = database.make_engine(target)
        try:
            database.upgrade_db(engine)
            with database.make_session_factory(engine)() as session:
                try:
                    result = action(session)
                except Exception:
                    session.rollback()
                    raise
                if dry_run:
                    session.rollback()
                else:
                    session.commit()
        finally:
            engine.dispose()
            if workdir is not None:
                shutil.rmtree(workdir, ignore_errors=True)
    return result


def run_fields_apply(
    cfg: AppConfig, path: Path, *, dry_run: bool = False, lock_path: Path | None = None,
    work_root: Path | None = None, notes: list[str] | None = None,
) -> list[str]:
    specs = load_fields_file(path)  # an invalid file stops here, before the master is opened
    return run_on_master(cfg, lambda session: apply_fields(session, specs), dry_run=dry_run,
                         lock_path=lock_path, work_root=work_root, notes=notes)
