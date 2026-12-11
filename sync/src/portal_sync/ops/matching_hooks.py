"""Pluggable matching hook (cycle phase 3 and ingest of match operations).

The merge/match functions live in ``services.match_decisions`` and ``services.matching`` (step A3,
done).  This module is the only place that knows about them, so the cycle and the changeset ingest
keep one narrow interface (and tests can inject fakes):

* ``load_hooks()`` adapts A3's functions (``services.match_decisions``, ``services.matching``)
  to this interface:

  - ``apply_decide_match(session, *, candidate_id, decision, author, changeset_id, at)``
  - ``apply_create_match(session, *, kind, left_id, right_id, note, author, changeset_id, at)``
  - ``apply_undo_merge(session, *, merge_id, author, changeset_id, at)``
  - ``generate_candidates(session, *, at)``

  Each ``apply_*`` returns ``None`` / ``{"status": "applied"|"noop"|"conflict", "reason": ...}``
  or raises ``MatchConflict`` (a conflict, recorded for the author).  ``generate_candidates``
  returns an optional summary dict.  The functions must not commit (ingest owns the transaction).
* ``load_hooks()`` returns hooks that are all ``None`` only if those modules cannot be imported
  (then phase 3 is a no-op and changesets with match operations stay in ``inbox/``, reported as
  pending, instead of being half-applied).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


class MatchConflict(Exception):
    """Raised by a match function when the operation conflicts with the current state."""


@dataclass
class MatchingHooks:
    decide_match: Callable | None = None
    create_match: Callable | None = None
    undo_merge: Callable | None = None
    generate_candidates: Callable | None = None

    def for_op(self, op: str) -> Callable | None:
        return getattr(self, op, None)

    @property
    def available(self) -> bool:
        return all(
            getattr(self, name) is not None
            for name in ("decide_match", "create_match", "undo_merge")
        )


def _as_dict(result) -> dict:
    return {"status": result.status, "reason": result.reason}


def load_hooks() -> MatchingHooks:
    """Adapt step A3 (``services.match_decisions`` / ``services.matching``) to the hook interface.

    A3's functions take ``base_status`` and do not know ``at``; ingest has already checked that
    the candidate is still open, so the adapter passes ``base_status="open"``.
    """
    try:
        from ..services import match_decisions as md
        from ..services import matching
    except ImportError:
        return MatchingHooks()

    def decide(session, *, author, changeset_id, at, candidate_id, decision):
        return _as_dict(md.apply_decide_match(
            session, candidate_id=candidate_id, decision=decision, base_status="open",
            author=author, changeset_id=changeset_id))

    def create(session, *, author, changeset_id, at, kind, left_id, right_id, note=None):
        return _as_dict(md.apply_create_match(
            session, kind=kind, left_id=left_id, right_id=right_id, author=author, note=note,
            changeset_id=changeset_id))

    def undo(session, *, author, changeset_id, at, merge_id):
        return _as_dict(md.apply_undo_merge(
            session, merge_id=merge_id, author=author, changeset_id=changeset_id))

    def generate(session, *, at=None):
        # Exact-number proposal -> project links (A4) belong to the same phase as in
        # `portal-sync matches generate`; they are idempotent and never guess.
        from ..services.links import link_by_number

        links = link_by_number(session)
        report = matching.generate_candidates(session)
        return (f"links by number: created={links.created} already={links.already_linked} "
                f"ambiguous={links.ambiguous}; {report}")

    return MatchingHooks(
        decide_match=decide, create_match=create, undo_merge=undo, generate_candidates=generate
    )


MATCH_OPS = ("decide_match", "create_match", "undo_merge")
