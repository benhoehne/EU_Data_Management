"""Source identity resolution (guide §5: candidate, not guaranteed)."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

# Priority order used to derive a stable source identity. Candidates only:
# stability, uniqueness and business meaning must be confirmed before production.
IDENTITY_FIELD_PRIORITY = ("internalId", "businessIdentifier", "number")


@dataclass(frozen=True)
class SourceIdentity:
    source_key: str
    source_number: str | None = None
    business_identifier: str | None = None
    internal_id: str | None = None


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text != "" else None


def resolve_identity(record: Mapping) -> SourceIdentity | None:
    key: str | None = None
    for field in IDENTITY_FIELD_PRIORITY:
        candidate = _text(record.get(field))
        if candidate is not None:
            key = candidate
            break
    if key is None:
        return None
    return SourceIdentity(
        source_key=key,
        source_number=_text(record.get("number")),
        business_identifier=_text(record.get("businessIdentifier")),
        internal_id=_text(record.get("internalId")),
    )