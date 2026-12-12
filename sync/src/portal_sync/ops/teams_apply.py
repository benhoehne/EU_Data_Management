"""``portal-sync teams apply``: maintain teams, members and field assignments (contract v1.3).

Same style and guards as ``fields apply`` (cycle lock, refused on a handed-over master, whole
file validated first, one transaction, ``--dry-run`` on a throw-away copy, idempotent).

- A team is created or its label updated; members of the file are added.
- Members that the database has but the file lacks are only **reported**; ``--remove-missing``
  removes them (an explicit step).  Contract v1.6: members may join or leave a team themselves
  (changeset operation ``set_team``); the file therefore never moves or removes anyone unless
  ``--remove-missing`` is given (the file then wins: it also adds people who chose their team in
  the app), and names are compared as the app writes them.
- ``fields`` assigns existing user fields (both entity types of a key) to the team by setting
  ``field_definitions.team_key``.  A field of another team is only moved with ``--move-fields``.
  A field that is in the database as a team's but missing from the file is reported, never
  un-assigned.  Nothing here deletes a team, a field or a value.

Membership is a guard against mistakes, not security: the author of a changeset is a
self-declared name.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from ..config import AppConfig
from ..errors import ConfigurationError
from ..publishing.files import now_iso
from ..services.user_fields import user_key
from .fields_apply import KEY_RE, _log, run_on_master

ALLOWED_KEYS = {"key", "label", "members", "fields"}
# same rule as the changeset author (changeset.schema.json): 1-40 characters, no path characters
USER_RE = re.compile(r'^[^\\/:*?"<>|\x00-\x1f]{1,40}$')


@dataclass(frozen=True)
class TeamSpec:
    key: str
    label: str
    members: tuple[str, ...]
    fields: tuple[str, ...]


def parse_teams(raw: str) -> list[TeamSpec]:
    """Validate the whole file; raises ConfigurationError listing every problem."""
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigurationError(f"teams file is not valid TOML: {exc}") from exc
    errors: list[str] = []
    for extra in sorted(set(data) - {"team"}):
        errors.append(f"unknown top-level entry '{extra}' (only [[team]] tables are allowed)")
    entries = data.get("team")
    if not isinstance(entries, list) or not entries or not all(isinstance(e, dict) for e in entries):
        raise ConfigurationError("teams file needs at least one [[team]] table")
    specs: list[TeamSpec] = []
    seen: set[str] = set()
    field_owner: dict[str, str] = {}
    for n, entry in enumerate(entries, 1):
        where = f"team #{n}" + (f" ('{entry['key']}')" if isinstance(entry.get("key"), str) else "")
        problems: list[str] = []
        for extra in sorted(set(entry) - ALLOWED_KEYS):
            problems.append(f"unknown key '{extra}'")
        key, label = entry.get("key"), entry.get("label")
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):
            problems.append("key must match ^[a-z][a-z0-9_]{0,63}$")
        elif key in seen:
            problems.append("key appears twice")
        else:
            seen.add(key)
        label = label.strip() if isinstance(label, str) else None
        if not label or len(label) > 100:
            problems.append("label must have 1-100 characters")
        members = entry.get("members", [])
        if not isinstance(members, list) or not all(isinstance(m, str) for m in members):
            problems.append("members must be a list of names")
            members = []
        else:
            members = [m.strip() for m in members]
            if any(not USER_RE.fullmatch(m) for m in members):
                problems.append("each member needs 1-40 characters without \\ / : * ? \" < > |")
            elif len({user_key(m) for m in members}) != len(members):
                problems.append("members must be unique (names are compared as the app writes "
                                "them: 'Person 1' and 'Person_1' are the same member)")
        fields = entry.get("fields", [])
        if not isinstance(fields, list) or not all(
                isinstance(f, str) and KEY_RE.fullmatch(f) for f in fields):
            problems.append("fields must be a list of field keys (^[a-z][a-z0-9_]{0,63}$)")
            fields = []
        elif len(set(fields)) != len(fields):
            problems.append("fields must be unique")
        else:
            for f in fields:
                if f in field_owner and isinstance(key, str):
                    problems.append(f"field '{f}' is also assigned to team '{field_owner[f]}'")
                elif isinstance(key, str):
                    field_owner[f] = key
        errors.extend(f"{where}: {p}" for p in problems)
        if not problems:
            specs.append(TeamSpec(key, label, tuple(members), tuple(fields)))
    if errors:
        raise ConfigurationError("teams file invalid: " + "; ".join(errors))
    return specs


def load_teams_file(path: Path) -> list[TeamSpec]:
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigurationError(f"cannot read teams file {path}: {exc}") from exc
    return parse_teams(raw)


def apply_teams(
    session: Session, specs: list[TeamSpec], *, remove_missing: bool = False,
    move_fields: bool = False, at: str | None = None,
) -> list[str]:
    """Apply ``specs`` in the open transaction (no commit); raises ConfigurationError (the caller
    rolls back) if anything cannot be applied."""
    at = at or now_iso()
    lines: list[str] = []
    errors: list[str] = []
    labels = {r[0]: r[1] for r in session.execute(text("SELECT key, label FROM teams"))}
    # people who joined, switched or left themselves in the app (contract v1.6): their choice stands
    # unless the file is made to win with --remove-missing
    self_service = {user_key(r[0]) for r in session.execute(
        text("SELECT DISTINCT author FROM edit_log WHERE op='set_member_team'"))}
    for spec in specs:
        tag = f"team {spec.key}"
        if spec.key not in labels:
            session.execute(text("INSERT INTO teams (key, label) VALUES (:k,:l)"),
                            {"k": spec.key, "l": spec.label})
            labels[spec.key] = spec.label
            lines.append(f"{tag}: created ('{spec.label}')")
        elif labels[spec.key] != spec.label:
            session.execute(text("UPDATE teams SET label=:l WHERE key=:k"),
                            {"k": spec.key, "l": spec.label})
            lines.append(f"{tag}: label '{labels[spec.key]}' -> '{spec.label}'")
            labels[spec.key] = spec.label
        current = {r[0] for r in session.execute(
            text('SELECT "user" FROM team_members WHERE team_key=:k'), {"k": spec.key})}
        # names are compared the way the app writes them (user_key): a member who joined
        # themselves as 'Person_1' is the file's 'Person 1', not a second member (contract v1.6)
        listed_keys = {user_key(m) for m in spec.members}
        current_keys = {user_key(m) for m in current}
        for member in spec.members:
            if user_key(member) not in current_keys and (
                    user_key(member) in self_service and not remove_missing):
                lines.append(f"{tag}: member '{member}' not added: they chose their team in the "
                             "app (self-service); --remove-missing lets the file win")
            elif user_key(member) not in current_keys:
                session.execute(
                    text('INSERT INTO team_members (team_key, "user") VALUES (:k,:u)'),
                    {"k": spec.key, "u": member})
                lines.append(f"{tag}: member '{member}' added")
                elsewhere = sorted(
                    r[0] for r in session.execute(
                        text('SELECT team_key, "user" FROM team_members WHERE team_key<>:k'),
                        {"k": spec.key}).all() if user_key(r[1]) == user_key(member))
                if elsewhere:
                    lines.append(f"{tag}: note: '{member}' is also a member of "
                                 f"{', '.join(elsewhere)} (self-service allows one team; "
                                 "the file adds, it does not move)")
        for member in sorted(m for m in current if user_key(m) not in listed_keys):
            if remove_missing:
                session.execute(
                    text('DELETE FROM team_members WHERE team_key=:k AND "user"=:u'),
                    {"k": spec.key, "u": member})
                lines.append(f"{tag}: member '{member}' removed (--remove-missing)")
            else:
                lines.append(f"{tag}: member '{member}' is not in the file "
                             "(kept; --remove-missing removes)")
        rows = session.execute(
            text("SELECT id, entity_type, key, owner, created_by, archived_at, is_match_key, team_key, owner_user "
                 "FROM field_definitions WHERE key IN :keys ORDER BY key, entity_type")
            .bindparams(bindparam("keys", expanding=True)),
            {"keys": list(spec.fields)},
        ).mappings().all() if spec.fields else []
        for fkey in spec.fields:
            found = [r for r in rows if r["key"] == fkey]
            if not found:
                errors.append(f"{tag}: field '{fkey}' does not exist "
                              "(define it with `fields apply` first)")
                continue
            for row in found:
                name = f"{row['entity_type']}/{fkey}"
                if row["owner"] != "user":
                    errors.append(f"{tag}: {name} is a portal field and cannot be assigned")
                elif row["archived_at"]:
                    errors.append(f"{tag}: {name} is archived; the operator must decide")
                elif row["owner_user"]:
                    errors.append(f"{tag}: {name} is a personal field of {row['owner_user']} "
                                  "and cannot be assigned to a team")
                elif row["is_match_key"]:
                    errors.append(f"{tag}: {name} is a match key and stays global")
                elif row["created_by"] == "system":
                    errors.append(f"{tag}: {name} is a system field and cannot be assigned")
                elif row["team_key"] == spec.key:
                    lines.append(f"{tag}: field {name} unchanged")
                elif row["team_key"] is not None and not move_fields:
                    errors.append(
                        f"{tag}: {name} belongs to team '{row['team_key']}'; "
                        "moving it needs --move-fields")
                else:
                    session.execute(text("UPDATE field_definitions SET team_key=:t WHERE id=:i"),
                                    {"t": spec.key, "i": row["id"]})
                    _log(session, "set_team", row["entity_type"], row["id"], at,
                         {"team": spec.key, "old_team": row["team_key"]})
                    moved = f" (moved from '{row['team_key']}')" if row["team_key"] else ""
                    lines.append(f"{tag}: field {name} assigned{moved}")
        listed = set(spec.fields)
        for r in session.execute(
                text("SELECT entity_type, key FROM field_definitions WHERE team_key=:k "
                     "ORDER BY key, entity_type"), {"k": spec.key}).all():
            if r[1] not in listed:
                lines.append(f"{tag}: field {r[0]}/{r[1]} is not in the file (kept in the team)")
    if errors:
        raise ConfigurationError("teams not applied, nothing written: " + "; ".join(errors))
    return lines


def run_teams_apply(
    cfg: AppConfig, path: Path, *, dry_run: bool = False, remove_missing: bool = False,
    move_fields: bool = False, lock_path: Path | None = None, work_root: Path | None = None,
    notes: list[str] | None = None,
) -> list[str]:
    specs = load_teams_file(path)  # an invalid file stops here, before the master is opened
    return run_on_master(
        cfg,
        lambda session: apply_teams(session, specs, remove_missing=remove_missing,
                                    move_fields=move_fields),
        dry_run=dry_run, lock_path=lock_path, work_root=work_root, tmp_prefix="teams-",
        notes=notes)

