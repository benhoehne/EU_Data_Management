"""Canonical normalization and hashing (guide §7)."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

NORMALIZER_VERSION = "canonical-v1"

# Lists whose order carries no business meaning and are sorted before hashing.
PARTNER_LIST_KEYS = ("proposalPartnerList", "partners")
UNORDERED_LIST_KEYS = ("keywords", "freeKeywords", "activityCodes", "projectTags")

# Known date and monetary fields normalized to a canonical representation.
DATE_KEYS = {
    "submissionDate",
    "callClosureDate",
    "startDate",
    "endDate",
    "effectiveClosureDate",
}
DECIMAL_KEYS = {"requestedEcContribution", "totalCost"}


def _normalize_decimal(value: Any) -> str:
    try:
        decimal = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    text = format(decimal, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


def _normalize_date_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        text = value.strip()
        try:
            if "T" in text or " " in text:
                return datetime.fromisoformat(text).isoformat()
            return date.fromisoformat(text).isoformat()
        except ValueError:
            return text
    return value


def _sortable_repr(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class Normalizer:
    """Deterministic canonical JSON plus SHA-256 hashing."""

    version = NORMALIZER_VERSION

    def normalize(self, value: Any) -> str:
        canonical = self._canonify(value, key=None)
        return json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    def hash(self, value: Any) -> str:
        return hashlib.sha256(self.normalize(value).encode("utf-8")).hexdigest()

    def _canonify(self, value: Any, key: str | None) -> Any:
        if isinstance(value, dict):
            return {k: self._canonify(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return self._canonify_list(value, key)
        if isinstance(value, bool):
            return value
        if key in DATE_KEYS:
            return _normalize_date_value(value)
        if key in DECIMAL_KEYS and isinstance(value, (int, float, str)):
            return _normalize_decimal(value)
        return value

    def _canonify_list(self, value: list, key: str | None) -> list:
        if key in PARTNER_LIST_KEYS:
            items = [self._canonify(item, key) for item in value]
            items.sort(key=_sortable_repr)
            return items
        if key in UNORDERED_LIST_KEYS:
            return sorted(self._canonify(item, key) for item in value)
        return [self._canonify(item, key) for item in value]