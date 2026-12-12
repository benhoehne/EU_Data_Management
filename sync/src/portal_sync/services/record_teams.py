"""Team of a proposal or project (contract v1.8, plan B14): rules shared by changeset ingest, the
operator command ``portal-sync teams assign`` and the merge service.

``record_teams`` keeps one row per record that was ever assigned; ``team_key`` NULL = released and
the row stays, so ``version`` never restarts.  A team key that is not in ``teams`` counts as "not
assigned" everywhere (never an error).  A project inherits the effective own team of ONE linked
proposal until it has an own team (same linked-proposal rule as the contact person, v1.7).  The
functions write to the session but never commit and never log; the caller owns both.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from .user_fields import user_key

# ``held_operations.field_id`` of a held assignment (the column is NOT NULL and published).
HELD_TEAM_MARKER = "__team__"

# The one permission refusal of an assignment (rule 4): the author is in no team.
NO_TEAM_REASON = "join a team first: only members of a team can assign records"


@dataclass(frozen=True)
class OwnTeam:
    team_key: str | None  # raw stored key (may name a team that no longer exists)
    version: int  # 0 = no row


@dataclass(frozen=True)
class Effective:
    team_key: str | None  # a team that exists, else None
    inherited: bool


def team_exists(session: Session, key: str) -> bool:
    return session.execute(text("SELECT 1 FROM teams WHERE key=:k"), {"k": key}).first() is not None


def in_a_team(session: Session, author: str) -> bool:
    """Is the author a member of at least one existing team (``user_key`` comparison; the author's
    own earlier ``set_team`` is already in the tables)?"""
    wanted = user_key(author)
    return any(
        user_key(row[0]) == wanted
        for row in session.execute(text(
            'SELECT m."user" FROM team_members m JOIN teams t ON t.key = m.team_key')))


def own_row(session: Session, entity_type: str, entity_id: str) -> OwnTeam:
    row = session.execute(
        text("SELECT team_key, version FROM record_teams WHERE entity_type=:t AND entity_id=:i"),
        {"t": entity_type, "i": entity_id},
    ).first()
    return OwnTeam(row[0], row[1]) if row else OwnTeam(None, 0)


def own_known_team(session: Session, entity_type: str, entity_id: str) -> str | None:
    """The record's own team if the row names an existing team, else None."""
    key = own_row(session, entity_type, entity_id).team_key
    return key if key is not None and team_exists(session, key) else None


def linked_proposal(session: Session, project_id: str) -> str | None:
    """The proposal a project inherits from: not merged, latest ``submission_date``, lowest id."""
    return session.execute(
        text(
            "SELECT pr.id FROM proposal_project_links l JOIN proposals pr ON pr.id = l.proposal_id "
            "WHERE l.project_id = :p AND pr.merged_into IS NULL "
            "ORDER BY CAST(pr.submission_date AS INTEGER) DESC, pr.id LIMIT 1"
        ),
        {"p": project_id},
    ).scalar()


def effective_team(session: Session, entity_type: str, entity_id: str) -> Effective:
    own = own_known_team(session, entity_type, entity_id)
    if own is not None:
        return Effective(own, False)
    if entity_type == "project":
        proposal = linked_proposal(session, entity_id)
        if proposal is not None:
            inherited = own_known_team(session, "proposal", proposal)
            if inherited is not None:
                return Effective(inherited, True)
    return Effective(None, False)


def write_team(session: Session, entity_type: str, entity_id: str, team_key: str | None, *,
               by: str, at: str, changeset_id: str | None) -> int:
    """Set the own team (version +1, a missing row is created with version 1); returns the version."""
    current = own_row(session, entity_type, entity_id)
    params = {"t": entity_type, "i": entity_id, "k": team_key, "by": by, "at": at,
              "c": changeset_id}
    if current.version == 0:
        session.execute(
            text("INSERT INTO record_teams (entity_type, entity_id, team_key, version, updated_by, "
                 "updated_at, changeset_id) VALUES (:t,:i,:k,1,:by,:at,:c)"), params)
        return 1
    session.execute(
        text("UPDATE record_teams SET team_key=:k, version=version+1, updated_by=:by, "
             "updated_at=:at, changeset_id=:c WHERE entity_type=:t AND entity_id=:i"), params)
    return current.version + 1


@dataclass
class Decision:
    status: str  # applied | noop | conflict | held
    reason: str | None = None


def decide(session: Session, entity_type: str, target: str, team_key: str | None,
           base_version: int, author: str) -> Decision:
    """The prediction rule 2-7 of ``contracts/schema.md`` for an existing record (rule 1 is the
    caller's: unknown record / merge redirect)."""
    if team_key is not None and not team_exists(session, team_key):
        return Decision("conflict", f"unknown team '{team_key}'")
    own = own_row(session, entity_type, target)
    if team_key == own.team_key:
        return Decision("noop", "team already set")
    # B14a (2026-12-12): any member of any team may assign, reassign or release any record to or
    # from any team; the only permission refusal is "in no team at all".
    if not in_a_team(session, author):
        return Decision("conflict", NO_TEAM_REASON)
    if base_version != own.version:
        return Decision(
            "held",
            f"held for the operator: base_version {base_version} != current {own.version} and "
            "the team differs")
    return Decision("applied")
