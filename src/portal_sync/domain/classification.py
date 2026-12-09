"""Portal classification objects (programme, funding scheme, call, topic).

The portal sends these as objects ``{abbreviation, description, id, classId, context}``;
the importer stores them as JSON text. Users know the short code (``abbreviation``) and
the human-readable ``description``; ``id``/``classId``/``context`` are internal and are
deliberately not exposed as columns.

The SQL twin of this function lives in ``services.explore.classification_expr``; a test
asserts that both produce identical results.
"""
from __future__ import annotations

import json
from typing import Any


def _clean(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list, bool)):
        return None
    text = str(value).strip()
    return text or None


def classification_parts(raw: Any) -> tuple[str | None, str | None]:
    """Return ``(abbreviation, description)`` from a stored classification value.

    Values that are not a JSON object (legacy plain text, numbers, arrays) are treated as
    the code itself, with no description. Nothing is guessed: a missing part stays None.
    """
    if raw is None:
        return None, None
    text = str(raw).strip()
    if not text:
        return None, None
    try:
        data = json.loads(text)
    except ValueError:
        return text, None
    if isinstance(data, dict):
        return _clean(data.get("abbreviation")), _clean(data.get("description"))
    return text, None
