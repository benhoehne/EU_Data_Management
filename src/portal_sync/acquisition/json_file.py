"""Offline import from a JSON file (guide §6)."""
from __future__ import annotations

import json
from pathlib import Path

from ..domain.entities import EntityType
from ..errors import SourceSchemaChangedError
from .base import AcquiredExport


def acquire_from_file(path: str | Path, entity_type: EntityType) -> AcquiredExport:
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"Input file not found: {target}")
    payload = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SourceSchemaChangedError("Top-level JSON must be an object")
    return AcquiredExport(
        entity_type=entity_type,
        payload=payload,
        meta={"source": str(target)},
    )