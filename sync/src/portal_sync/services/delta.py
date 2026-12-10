"""Delta decision logic (guide §7)."""
from __future__ import annotations

from enum import Enum


class DeltaAction(str, Enum):
    CREATE = "create"
    UPDATE = "update"
    UNCHANGED = "unchanged"


def decide(existing: object | None, source_hash: str) -> DeltaAction:
    """Classify a record against its previous state.

    Only the normalized source hash drives change verdicts; a full re-fetch is
    never a full overwrite. Missing records are handled separately (presence).
    """
    if existing is None:
        return DeltaAction.CREATE
    if existing.source_hash == source_hash:
        return DeltaAction.UNCHANGED
    return DeltaAction.UPDATE