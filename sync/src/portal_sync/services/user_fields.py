"""User-field definitions: the rules shared by changeset ingest and ``portal-sync fields apply``.

Both callers go through these functions so the rules cannot diverge (contract v1.2): ingest
applies ``define_field`` / ``add_choices`` operations, the operator command applies a local
definitions file.  The functions write to the session but never commit and never log; the caller
owns the transaction and the ``edit_log`` row.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

# Same namespace as the seeded ``pi`` fields of migration 0005: ids are UUIDv5 of
# "<entity_type>:<key>", so the operator's predefined fields get the same id on every machine.
FIELD_NS = uuid.UUID("6f1c1a52-3d0e-4c53-9d9b-0e5a1f2b7c10")
ENTITY_TABLES = {"proposal": "proposals", "project": "projects"}


def deterministic_field_id(entity_type: str, key: str) -> str:
    return str(uuid.uuid5(FIELD_NS, f"{entity_type}:{key}"))


@dataclass
class DefineOutcome:
    status: str  # applied | noop | conflict
    reason: str | None = None
    alias_of: str | None = None  # applied as an alias of an existing identical definition


@dataclass
class ChoicesOutcome:
    status: str  # applied | conflict
    reason: str | None = None
    added: tuple[str, ...] = ()


def portal_columns(session: Session, entity_type: str) -> set[str]:
    table = ENTITY_TABLES[entity_type]
    return {r[1] for r in session.execute(text(f"PRAGMA table_info({table})"))}


def field_by_key(session: Session, entity_type: str, key: str):
    return session.execute(
        text("SELECT * FROM field_definitions WHERE entity_type=:e AND key=:k"),
        {"e": entity_type, "k": key},
    ).mappings().first()


def team_label(session: Session, team_key: str) -> str | None:
    return session.execute(
        text("SELECT label FROM teams WHERE key=:k"), {"k": team_key}
    ).scalar()


def sanitize_name(name: str) -> str:
    """The author-name reduction of the app (see ``user_key``), keeping the case."""
    cleaned = "".join(
        c if ("a" <= c <= "z" or "A" <= c <= "Z" or "0" <= c <= "9" or c in "-_") else "_"
        for c in name
    )[:40].strip("_")
    return cleaned or "user"


def user_key(name: str) -> str:
    """Comparison key of a user name (twin of ``teams::user_key`` in explorer-core).

    The app writes the *sanitised* settings name as changeset author (``Jürgen Müller`` ->
    ``J_rgen_M_ller``), so membership compares names the way the app writes them: every
    character outside ``[A-Za-z0-9_-]`` becomes ``_``, at most 40 characters, surrounding ``_``
    removed (empty -> ``user``), then ASCII lower case.  ``Person 1`` therefore is member
    ``person_1`` and matches the author ``Person_1``.
    """
    return sanitize_name(name).lower()


def is_member(session: Session, team_key: str, user: str) -> bool:
    wanted = user_key(user)
    return any(
        user_key(row[0]) == wanted
        for row in session.execute(
            text('SELECT "user" FROM team_members WHERE team_key=:t'), {"t": team_key})
    )


def edit_conflict(session: Session, definition, author: str) -> str | None:
    """The conflict reason if ``author`` may not change this field, else None.

    Contract v1.3: a team field only by the members of its team.  Contract v1.4: a personal
    field (``owner_user`` set) only by its creator, compared like a team member (``user_key``);
    a team member who is not the owner is refused too.  A guard against mistakes, not security:
    the author is a self-declared name.  Global fields are open to everyone.
    """
    owner = definition["owner_user"]
    if owner is not None:
        if user_key(owner) == user_key(author):
            return None
        return f"only {owner} can change this personal field"
    team_key = definition["team_key"]
    if team_key is None or is_member(session, team_key, author):
        return None
    label = team_label(session, team_key) or team_key
    return f"only members of {label} can change this field"


def _same(column: str, stored, wanted) -> bool:
    if column == "owner_user" and stored is not None and wanted is not None:
        return user_key(stored) == user_key(wanted)
    return stored == wanted


def define_field(
    session: Session, *, field_id: str, entity_type: str, key: str, label: str, type: str,
    is_match_key: bool = False, choices: list[str] | None = None, created_by: str, at: str,
    team: str | None = None, check_member: bool = False, personal_for: str | None = None,
) -> DefineOutcome:
    """``team`` (contract v1.3) makes it a team field; with ``check_member`` (changeset ingest)
    the author must be a member of that team, otherwise the operation conflicts.
    ``personal_for`` (contract v1.4) makes it a personal field of that user (stored sanitised);
    the changeset ingest passes the author, never a free-text owner.  Exclusive with ``team``
    and with a match key."""
    if personal_for is not None:
        if team is not None:
            return DefineOutcome("conflict", "a field cannot be both personal and a team field")
        if is_match_key:
            return DefineOutcome("conflict", "a match key cannot be a personal field")
        personal_for = sanitize_name(personal_for)
    if key in portal_columns(session, entity_type):
        return DefineOutcome("conflict", f"key '{key}' collides with a portal column")
    if team is not None:
        name = team_label(session, team)
        if name is None:
            return DefineOutcome("conflict", f"unknown team '{team}'")
        if check_member and not is_member(session, team, created_by):
            return DefineOutcome("conflict", f"only members of {name} can define fields for it")
    wanted = {
        "type": type,
        "is_match_key": 1 if is_match_key else 0,
        "choices_json": json.dumps(choices) if choices is not None else None,
        "team_key": team,
        "owner_user": personal_for,
    }
    by_id = session.execute(
        text("SELECT * FROM field_definitions WHERE id=:i"), {"i": field_id}
    ).mappings().first()
    by_key = field_by_key(session, entity_type, key)
    if by_id is not None:
        same = by_id["entity_type"] == entity_type and by_id["key"] == key and all(
            _same(k, by_id[k], v) for k, v in wanted.items()
        )
        return DefineOutcome("noop", "field already defined") if same else DefineOutcome(
            "conflict", "field id already used by a different definition"
        )
    if by_key is not None:
        if by_key["archived_at"]:
            return DefineOutcome(
                "conflict", f"key '{key}' belongs to an archived field; operator decides")
        if all(_same(k, by_key[k], v) for k, v in wanted.items()):
            return DefineOutcome(
                "applied", f"merged into existing definition {by_key['id']}", by_key["id"])
        if not _same("owner_user", by_key["owner_user"], personal_for):
            kind = ("as a team field" if by_key["team_key"] else "as a shared field")
            if by_key["owner_user"]:
                kind = f"as a personal field of {by_key['owner_user']}"
            return DefineOutcome(
                "conflict",
                f"key '{key}' already exists {kind} (this definition is "
                + ("personal" if personal_for else "not personal") + "); operator decides",
            )
        if by_key["team_key"] != team:
            return DefineOutcome(
                "conflict",
                f"key '{key}' already exists "
                + (f"in team '{by_key['team_key']}'" if by_key["team_key"] else "as a global field")
                + f" (this definition is {'for team ' + repr(team) if team else 'global'}); "
                "operator decides",
            )
        return DefineOutcome(
            "conflict",
            f"key '{key}' already exists with a different type/choices; operator decides",
        )
    session.execute(
        text(
            "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, "
            "choices_json, owner, created_by, created_at, team_key, owner_user) VALUES "
            "(:id,:e,:k,:l,:t,:m,:c,'user',:by,:at,:tk,:ou)"
        ),
        {"id": field_id, "e": entity_type, "k": key, "l": label, "t": type,
         "m": wanted["is_match_key"], "c": wanted["choices_json"], "by": created_by, "at": at,
         "tk": team, "ou": personal_for},
    )
    return DefineOutcome("applied")


def current_choices(definition) -> list[str]:
    raw = definition["choices_json"]
    return list(json.loads(raw)) if raw else []


def add_choices(session: Session, definition, choices: list[str]) -> ChoicesOutcome:
    """Append the values of ``choices`` that the field does not have yet, in the given order.

    Never removes or renames.  Conflict if the field is archived, not user-owned or not a choice
    field.  If every value exists already the result is ``applied`` with nothing added.
    """
    if definition["owner"] != "user":
        return ChoicesOutcome("conflict", "field is not editable (portal field)")
    if definition["archived_at"]:
        return ChoicesOutcome("conflict", "field is archived")
    if definition["type"] != "choice":
        return ChoicesOutcome("conflict", "field is not a choice field")
    existing = current_choices(definition)
    seen = set(existing)
    added: list[str] = []
    for value in choices:
        if value not in seen:
            seen.add(value)
            added.append(value)
    if not added:
        return ChoicesOutcome("applied", "no new values (all already present)")
    session.execute(
        text("UPDATE field_definitions SET choices_json=:c WHERE id=:i"),
        {"c": json.dumps(existing + added), "i": definition["id"]},
    )
    return ChoicesOutcome("applied", None, tuple(added))


def set_label(session: Session, field_id: str, label: str) -> None:
    session.execute(
        text("UPDATE field_definitions SET label=:l WHERE id=:i"), {"l": label, "i": field_id}
    )
