"""Shared ingest pipeline: envelope validation -> import (guide §6, §7).

Used by both the offline ``import-json`` command and the browser ``fetch``
command so that both paths apply identical validation and quarantine rules.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..config import AppConfig
from ..domain.entities import EntityType
from ..persistence import repositories
from .importer import ImportOutcome, import_records
from .parser import extract_records


def ingest_payload(
    session: Session,
    entity_type: EntityType,
    payload: Any,
    config: AppConfig,
    *,
    dry_run: bool = False,
    run_kind: str = "import_json",
) -> ImportOutcome:
    roots = config.response_roots.for_entity(entity_type.value)
    records = extract_records(payload, entity_type, roots)
    organisation_key = config.portal.organisation_id
    return import_records(
        session,
        entity_type,
        records,
        organisation_key,
        dry_run=dry_run,
        retain_raw_exports=config.import_.retain_raw_exports,
        min_records=config.import_.min_records,
        shrink_ratio=config.import_.shrink_ratio,
        previous_count=repositories.count_entities(session, entity_type, organisation_key),
        run_kind=run_kind,
        link_by_draft_id=config.identity.link_by_draft_id,
    )
