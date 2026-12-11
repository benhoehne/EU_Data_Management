"""Recorded match decisions (step A3): the only way a candidate becomes a merge or a link.

Entry points for the changeset ingest (A6) and the operator CLI:
``apply_decide_match``, ``apply_create_match``, ``apply_undo_merge``.  Each returns an
:class:`ApplyResult` (``applied`` or ``conflict``) and leaves the database unchanged on conflict
(work happens in a SAVEPOINT).  They flush but never commit.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..persistence.models import EditLog, MatchCandidate, new_id, utc_now_iso
from .merge import MatchConflict, apply_merge, choose_survivor, resolve, undo_merge

KINDS = ("same_proposal", "duplicate", "resubmission", "proposal_project")
MERGE_KINDS = ("same_proposal", "duplicate")


@dataclass
class ApplyResult:
    status: str  # "applied" | "conflict"
    reason: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "applied"


def _entity_types(kind: str) -> tuple[str, str]:
    return ("proposal", "project") if kind == "proposal_project" else ("proposal", "proposal")


def _log(session: Session, op: str, author: str, now: str, changeset_id, op_index,
         entity_type, entity_id, detail: dict) -> None:
    session.add(EditLog(
        changeset_id=changeset_id, op_index=op_index, op=op, author=author, at=now,
        entity_type=entity_type, entity_id=entity_id,
        detail_json=json.dumps(detail, sort_keys=True)))


def _accept(session: Session, cand: MatchCandidate, author: str, now: str, changeset_id,
            op_index, note: str | None = None) -> dict[str, Any]:
    """Apply an accepted candidate: merge for same_proposal/duplicate, link otherwise."""
    left_t, right_t = _entity_types(cand.kind)
    left = resolve(session, left_t, cand.left_id)
    right = resolve(session, right_t, cand.right_id)
    if left is None or right is None:
        raise MatchConflict("a record of the candidate no longer exists")
    detail: dict[str, Any] = {"kind": cand.kind}
    if cand.kind in MERGE_KINDS:
        if left == right:
            raise MatchConflict("both records are already merged into one")
        survivor, absorbed = choose_survivor(session, "proposal", left, right)
        log = apply_merge(session, "proposal", survivor, absorbed, by=author,
                          candidate_id=cand.id, changeset_id=changeset_id, op_index=op_index,
                          now=now)
        detail.update(merge_id=log.id, survivor_id=survivor, merged_id=absorbed)
    elif cand.kind == "resubmission":
        if left == right:
            raise MatchConflict("both records are the same proposal")
        a, b = sorted((left, right))
        session.execute(text(
            "INSERT OR IGNORE INTO proposal_links (id, left_id, right_id, link_kind, "
            "candidate_id, created_by, created_at, note) "
            "VALUES (:i, :l, :r, 'resubmission', :c, :b, :t, :n)"),
            {"i": new_id(), "l": a, "r": b, "c": cand.id, "b": author, "t": now, "n": note})
        detail.update(link="proposal_links", left_id=a, right_id=b)
    else:  # proposal_project
        session.execute(text(
            "INSERT OR IGNORE INTO proposal_project_links (id, proposal_id, project_id, "
            "link_source, candidate_id, created_at, note) "
            "VALUES (:i, :p, :q, 'candidate', :c, :t, :n)"),
            {"i": new_id(), "p": left, "q": right, "c": cand.id, "t": now, "n": note})
        detail.update(link="proposal_project_links", proposal_id=left, project_id=right)
    return detail


def _decide(session, cand, decision, author, now, changeset_id, op_index) -> dict[str, Any]:
    detail: dict[str, Any] = {"decision": decision}
    if decision == "accept":
        detail.update(_accept(session, cand, author, now, changeset_id, op_index))
        cand.status = "accepted"
    else:
        cand.status = "rejected"
    cand.decided_by, cand.decided_at, cand.decision_changeset_id = author, now, changeset_id
    _log(session, "decide_match", author, now, changeset_id, op_index, None, None,
         {"candidate_id": cand.id, **detail})
    return detail


def apply_decide_match(
    session: Session,
    *,
    candidate_id: str,
    decision: str,
    base_status: str,
    author: str,
    changeset_id: str | None = None,
    op_index: int | None = None,
    now: str | None = None,
) -> ApplyResult:
    """Accept/reject an open candidate. Anything but ``base_status == 'open'`` is a conflict."""
    now = now or utc_now_iso()
    if decision not in ("accept", "reject"):
        return ApplyResult("conflict", f"unknown decision {decision!r}")
    cand = session.get(MatchCandidate, candidate_id)
    if cand is None:
        return ApplyResult("conflict", "candidate does not exist")
    if base_status != "open":
        return ApplyResult("conflict", f"base_status must be 'open', got {base_status!r}")
    if cand.status != "open":
        who = f" by {cand.decided_by}" if cand.decided_by else ""
        return ApplyResult("conflict", f"candidate is already {cand.status}{who}",
                           {"status": cand.status, "decided_by": cand.decided_by})
    try:
        with session.begin_nested():
            detail = _decide(session, cand, decision, author, now, changeset_id, op_index)
    except MatchConflict as exc:
        return ApplyResult("conflict", str(exc))
    return ApplyResult("applied", None, detail)


def apply_create_match(
    session: Session,
    *,
    kind: str,
    left_id: str,
    right_id: str,
    author: str,
    note: str | None = None,
    changeset_id: str | None = None,
    op_index: int | None = None,
    now: str | None = None,
) -> ApplyResult:
    """The author found a pair the matcher missed: create the candidate and accept it."""
    now = now or utc_now_iso()
    if kind not in KINDS:
        return ApplyResult("conflict", f"unknown kind {kind!r}")
    if left_id == right_id:
        return ApplyResult("conflict", "a record cannot be matched with itself")
    left_t, right_t = _entity_types(kind)
    for etype, rid in ((left_t, left_id), (right_t, right_id)):
        if resolve(session, etype, rid) is None:
            return ApplyResult("conflict", f"{etype} {rid} does not exist")
    pair = {(left_id, right_id), (right_id, left_id)} if left_t == right_t else {(left_id, right_id)}
    existing = [c for c in session.query(MatchCandidate).order_by(MatchCandidate.created_at)
                if (c.left_id, c.right_id) in pair
                and (c.kind == "proposal_project") == (kind == "proposal_project")]
    live = [c for c in existing if c.status in ("open", "accepted")]
    if any(c.status == "accepted" for c in live):
        return ApplyResult("conflict", "this pair was already accepted")
    try:
        with session.begin_nested():
            for c in existing:
                if c.status in ("open", "rejected"):
                    c.status = "superseded"
            cand = MatchCandidate(
                id=new_id(), kind=kind, left_id=left_id, right_id=right_id, score=1.0,
                evidence_json=json.dumps({"created_by_user": True, "note": note}, sort_keys=True),
                status="open", created_at=now)
            session.add(cand)
            session.flush()
            detail = _decide(session, cand, "accept", author, now, changeset_id, op_index)
            detail["candidate_id"] = cand.id
    except MatchConflict as exc:
        return ApplyResult("conflict", str(exc))
    return ApplyResult("applied", None, detail)


def apply_undo_merge(
    session: Session,
    *,
    merge_id: str,
    author: str,
    changeset_id: str | None = None,
    op_index: int | None = None,
    now: str | None = None,
) -> ApplyResult:
    try:
        with session.begin_nested():
            log = undo_merge(session, merge_id, by=author, changeset_id=changeset_id,
                             op_index=op_index, now=now)
    except MatchConflict as exc:
        return ApplyResult("conflict", str(exc))
    return ApplyResult("applied", None, {"merge_id": log.id, "survivor_id": log.survivor_id,
                                         "merged_id": log.merged_id})
