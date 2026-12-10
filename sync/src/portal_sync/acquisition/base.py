"""Shared acquisition result."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..domain.entities import EntityType


@dataclass
class AcquiredExport:
    entity_type: EntityType
    payload: dict[str, Any]
    meta: dict[str, Any] = field(default_factory=dict)