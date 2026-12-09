"""JSON envelope validation (guide §2.5, §6)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..domain.entities import EntityType
from ..errors import SourceSchemaChangedError


def extract_records(payload: Any, entity_type: EntityType, roots: Sequence[str]) -> list[dict]:
    """Walk the documented envelope and return the list of record objects.

    A missing envelope or a non-list result raises ``SourceSchemaChangedError``;
    an empty list is NOT substituted and must be handled by the importer's
    quarantine guard.
    """
    node: Any = payload
    for key in roots:
        if not isinstance(node, Mapping) or key not in node:
            raise SourceSchemaChangedError(
                f"{entity_type.value}: missing envelope key {key!r}"
            )
        node = node[key]

    if not isinstance(node, list):
        raise SourceSchemaChangedError(
            f"{entity_type.value}: expected a list at {'.'.join(roots)!r}, "
            f"got {type(node).__name__}"
        )

    records: list[dict] = []
    for item in node:
        if not isinstance(item, Mapping):
            raise SourceSchemaChangedError(
                f"{entity_type.value}: record is not an object ({type(item).__name__})"
            )
        records.append(dict(item))
    return records