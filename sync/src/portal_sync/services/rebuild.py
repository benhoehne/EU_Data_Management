"""Re-derive partner rows from retained source payloads (no business-data change).

Needed when the partner mapping improves (e.g. the real organisation/partnerRole
structure was not mapped before). Hashes, versions and change events are NOT touched:
partner rows are derived data. Entities without a retained payload are skipped and
reported, never guessed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.entities import ALL_ENTITY_TYPES, EntityType
from ..domain.fields import build_partner_values
from ..persistence import repositories
from .importer import replace_partners


@dataclass
class RebuildResult:
    entity_type: EntityType
    rebuilt: int = 0
    skipped_no_payload: int = 0


def rebuild_partners(
    session: Session, organisation_key: str, *, retain_raw_exports: bool = False
) -> list[RebuildResult]:
    results: list[RebuildResult] = []
    try:
        for entity_type in ALL_ENTITY_TYPES:
            model = repositories.entity_model(entity_type)
            result = RebuildResult(entity_type)
            rows = session.scalars(
                select(model).where(model.organisation_key == organisation_key)
            ).all()
            for row in rows:
                if not row.source_payload_json:
                    result.skipped_no_payload += 1
                    continue
                values = build_partner_values(
                    json.loads(row.source_payload_json),
                    entity_type.value,
                    retain_raw_exports=retain_raw_exports,
                )
                replace_partners(session, entity_type, row.id, values)
                result.rebuilt += 1
            results.append(result)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return results
