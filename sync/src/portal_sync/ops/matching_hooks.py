"""Pluggable matching hook (cycle phase 3 and ingest of match operations).

Step A3 (parallel) provides the merge/match functions.  This module is the only place that knows
about them, so A6 works before and after A3 lands:

* ``load_hooks()`` looks for these callables in ``portal_sync.services.matching`` (then
  ``portal_sync.services.merge``), by name:

  - ``apply_decide_match(session, *, candidate_id, decision, author, changeset_id, at)``
  - ``apply_create_match(session, *, kind, left_id, right_id, note, author, changeset_id, at)``
  - ``apply_undo_merge(session, *, merge_id, author, changeset_id, at)``
  - ``generate_candidates(session, *, at)``

  Each ``apply_*`` returns ``None`` / ``{"status": "applied"|"noop"|"conflict", "reason": ...}``
  or raises ``MatchConflict`` (a conflict, recorded for the author).  ``generate_candidates``
  returns an optional summary dict.  The functions must not commit (ingest owns the transaction).
* Without them every hook is ``None``: phase 3 is a no-op and changesets that contain match
  operations stay in ``inbox/`` (reported as pending) instead of being half-applied.
"""
from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass

MODULES = ("portal_sync.services.matching", "portal_sync.services.merge")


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


_NAMES = {
    "decide_match": "apply_decide_match",
    "create_match": "apply_create_match",
    "undo_merge": "apply_undo_merge",
    "generate_candidates": "generate_candidates",
}


def load_hooks() -> MatchingHooks:
    found: dict[str, Callable] = {}
    for module_name in MODULES:
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        for key, attr in _NAMES.items():
            if key not in found and callable(getattr(module, attr, None)):
                found[key] = getattr(module, attr)
    return MatchingHooks(**found)


MATCH_OPS = ("decide_match", "create_match", "undo_merge")
