"""Entity types."""
from __future__ import annotations

from enum import Enum


class EntityType(str, Enum):
    PROPOSALS = "proposals"
    PROJECTS = "projects"


ALL_ENTITY_TYPES = (EntityType.PROPOSALS, EntityType.PROJECTS)


def entity_type_from(value: str) -> EntityType:
    try:
        return EntityType(value.strip().lower())
    except ValueError as exc:
        raise ValueError(f"Unknown entity type {value!r}; expected proposals or projects") from exc