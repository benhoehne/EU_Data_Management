"""Offline import pipeline (guide §6, §7)."""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from ..domain.entities import EntityType
from ..domain.fields import build_mapped_values, build_partner_values, unknown_fields
from ..domain.identity import SourceIdentity, resolve_identity
from ..domain.normalizer import Normalizer
from ..errors import SourceIncompleteError, SourceValidationError
from ..persistence import repositories
from ..persistence.models import (
    ChangeEvent,
    ImportBatch,
    ImportRun,
    ProjectPartner,
    ProposalPartner,
    RecordPresence,
    StagingRecord,
    new_id,
    utc_now_iso,
)
from . import aliases


@dataclass
class ImportOutcome:
    entity_type: EntityType
    received: int = 0
    valid: int = 0
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    not_seen: int = 0
    blocked: int = 0
    linked: int = 0  # resolved to an existing record under a different source key (alias link)
    failed: int = 0
    errors: list[str] = field(default_factory=list)
    unknown_fields: list[str] = field(default_factory=list)
    run_id: str | None = None


def _summarize(record: dict) -> str:
    for field_name in ("internalId", "businessIdentifier", "number", "title"):
        if record.get(field_name) not in (None, ""):
            return f"{field_name}={record[field_name]}"
    return "(no identifier)"


def replace_partners(
    session: Session,
    entity_type: EntityType,
    entity_id: str,
    partner_values: list[dict[str, Any]],
) -> None:
    partner_model = ProposalPartner if entity_type is EntityType.PROPOSALS else ProjectPartner
    parent_column = (
        partner_model.proposal_id
        if entity_type is EntityType.PROPOSALS
        else partner_model.project_id
    )
    parent_key = "proposal_id" if entity_type is EntityType.PROPOSALS else "project_id"
    session.query(partner_model).filter(parent_column == entity_id).delete(
        synchronize_session=False
    )
    for values in partner_values:
        session.add(partner_model(**{parent_key: entity_id}, **values))


def import_records(
    session: Session,
    entity_type: EntityType,
    records: Sequence[dict],
    organisation_key: str,
    *,
    normalizer: Normalizer | None = None,
    dry_run: bool = False,
    retain_raw_exports: bool = False,
    min_records: int = 1,
    shrink_ratio: float = 0.5,
    previous_count: int | None = None,
    run_kind: str = "import_json",
    link_by_draft_id: bool = False,
) -> ImportOutcome:
    """Import one entity type's records atomically.

    Quarantine guard: empty or heavily shortened exports abort with
    ``SourceIncompleteError`` rather than deleting business data.
    """
    normalizer = normalizer or Normalizer()
    model = repositories.entity_model(entity_type)
    outcome = ImportOutcome(entity_type=entity_type, received=len(records))

    if len(records) < min_records:
        raise SourceIncompleteError(
            f"{entity_type.value}: export has {len(records)} records "
            f"(min {min_records}); refusing to run (quarantine)"
        )
    if previous_count is not None and previous_count > 0 and len(records) < previous_count * shrink_ratio:
        raise SourceIncompleteError(
            f"{entity_type.value}: export shrank from {previous_count} to {len(records)} "
            f"(below {shrink_ratio:.0%}); refusing to run (quarantine)"
        )

    # Validate the entire batch before writing even technical import state.
    resolved = [(resolve_identity(record), record) for record in records]
    identity_counts = Counter(
        identity.source_key for identity, _record in resolved if identity is not None
    )
    valid_records: list[tuple[SourceIdentity, dict]] = []
    blocked: list[tuple[dict, str]] = []
    for identity, record in resolved:
        if identity is None:
            blocked.append((record, "missing_identity"))
        elif identity_counts[identity.source_key] > 1:
            blocked.append((record, "duplicate_identity"))
        else:
            valid_records.append((identity, record))

    existing = repositories.existing_entities(session, entity_type, organisation_key)
    entities_by_id = {entity.id: entity for entity in existing.values()}
    alias_rows = aliases.load_alias_rows(session, entity_type, organisation_key)
    resolutions, alias_blocked = aliases.resolve_records(
        valid_records, alias_rows, entities_by_id, link_by_draft_id=link_by_draft_id
    )
    blocked.extend(alias_blocked)

    outcome.blocked = len(blocked)
    outcome.valid = len(valid_records)
    outcome.errors = [f"{error}: {_summarize(record)}" for record, error in blocked]
    if blocked:
        details = "; ".join(outcome.errors)
        raise SourceValidationError(
            f"{entity_type.value}: batch rejected; no records imported: {details}"
        )

    outcome.unknown_fields = sorted(
        {
            field_name
            for _identity, record in valid_records
            for field_name in unknown_fields(record, entity_type.value)
        }
    )
    partner_values = {
        identity.source_key: build_partner_values(
            record, entity_type.value, retain_raw_exports=retain_raw_exports
        )
        for identity, record in valid_records
    }

    now = utc_now_iso()

    creations: list[tuple[SourceIdentity, dict, str]] = []
    updates: list[tuple[Any, SourceIdentity, dict, str]] = []
    unchanged: list[tuple[Any, SourceIdentity, dict]] = []

    for resolution in resolutions:
        identity, record = resolution.identity, resolution.record
        source_hash = normalizer.hash(record)
        current = entities_by_id.get(resolution.entity_id) if resolution.entity_id else None
        if current is None:
            creations.append((identity, record, source_hash))
        elif current.source_hash != source_hash:
            updates.append((current, identity, record, source_hash))
        else:
            unchanged.append((current, identity, record))
        if resolution.linked:
            outcome.linked += 1

    outcome.new = len(creations)
    outcome.changed = len(updates)
    outcome.unchanged = len(unchanged)
    seen_ids = {resolution.entity_id for resolution in resolutions if resolution.entity_id}
    not_seen_ids = [entity_id for entity_id in entities_by_id if entity_id not in seen_ids]
    outcome.not_seen = len(not_seen_ids)

    if dry_run:
        return outcome

    run_id = new_id()
    outcome.run_id = run_id
    try:
        run = ImportRun(
            id=run_id,
            run_kind=run_kind,
            entity_type=entity_type.value,
            organisation_key=organisation_key,
            status="running",
            blocked=outcome.blocked,
            normalizer_version=normalizer.version,
            started_at=now,
        )
        session.add(run)
        session.flush()
        session.add(
            ImportBatch(
                run_id=run_id,
                entity_type=entity_type.value,
                sequence=0,
                received=len(records),
                created_at=now,
            )
        )

        for identity, record in valid_records:
            session.add(
                StagingRecord(
                    run_id=run_id,
                    entity_type=entity_type.value,
                    source_key=identity.source_key,
                    source_number=identity.source_number,
                    source_hash=normalizer.hash(record),
                    record_json=_dump(record) if retain_raw_exports else None,
                    identity_status="valid",
                    validation_status="valid",
                )
            )

        def register(entity_id: str, identity: SourceIdentity) -> None:
            aliases.register_aliases(
                session,
                alias_rows,
                organisation_key=organisation_key,
                entity_type=entity_type,
                entity_id=entity_id,
                identity=identity,
                run_id=run_id,
            )

        for identity, record, source_hash in creations:
            entity_id = new_id()
            entity = model(
                id=entity_id,
                organisation_key=organisation_key,
                source_key=identity.source_key,
                source_hash=source_hash,
                normalizer_version=normalizer.version,
                source_payload_json=_dump(record) if retain_raw_exports else None,
                record_version=1,
                first_imported_at=now,
                **build_mapped_values(record, identity),
            )
            session.add(entity)
            register(entity_id, identity)
            aliases.record_acronym(session, entity_type, entity_id, entity.acronym, now)
            replace_partners(
                session,
                entity_type,
                entity_id,
                partner_values[identity.source_key],
            )
            session.add(
                ChangeEvent(
                    run_id=run_id,
                    entity_type=entity_type.value,
                    entity_id=entity_id,
                    change_type="created",
                    old_version=None,
                    new_version=1,
                    source_hash=source_hash,
                    occurred_at=now,
                )
            )
            session.add(
                RecordPresence(
                    run_id=run_id,
                    entity_type=entity_type.value,
                    entity_id=entity_id,
                    seen=True,
                    created_at=now,
                )
            )

        for current, identity, record, source_hash in updates:
            new_values = build_mapped_values(record, identity)
            changed_fields = [
                column for column, value in new_values.items()
                if getattr(current, column, None) != value
            ]
            if current.source_payload_json:
                previous = json.loads(current.source_payload_json)
                changed_fields += [
                    f"source:{key}" for key in normalizer.changed_keys(previous, record)
                ]
            old_version = current.record_version
            for column, value in new_values.items():
                setattr(current, column, value)
            current.source_hash = source_hash
            current.normalizer_version = normalizer.version
            current.record_version = old_version + 1
            current.source_changed_at = now
            if retain_raw_exports:
                current.source_payload_json = _dump(record)
            register(current.id, identity)
            aliases.record_acronym(session, entity_type, current.id, current.acronym, now)
            replace_partners(
                session,
                entity_type,
                current.id,
                partner_values[identity.source_key],
            )
            session.add(
                ChangeEvent(
                    run_id=run_id,
                    entity_type=entity_type.value,
                    entity_id=current.id,
                    change_type="updated",
                    old_version=old_version,
                    new_version=current.record_version,
                    changed_fields_json=json.dumps(changed_fields, sort_keys=True) if changed_fields else None,
                    source_hash=source_hash,
                    occurred_at=now,
                )
            )
            session.add(
                RecordPresence(
                    run_id=run_id,
                    entity_type=entity_type.value,
                    entity_id=current.id,
                    seen=True,
                    created_at=now,
                )
            )

        for current, identity, _record in unchanged:
            session.add(
                RecordPresence(
                    run_id=run_id,
                    entity_type=entity_type.value,
                    entity_id=current.id,
                    seen=True,
                    created_at=now,
                )
            )
            register(current.id, identity)
            aliases.record_acronym(
                session, entity_type, current.id, current.acronym, now
            )

        for entity_id in not_seen_ids:
            session.add(
                RecordPresence(
                    run_id=run_id,
                    entity_type=entity_type.value,
                    entity_id=entity_id,
                    seen=False,
                    created_at=now,
                )
            )

        run.received = outcome.received
        run.valid = outcome.valid
        run.new = outcome.new
        run.changed = outcome.changed
        run.unchanged = outcome.unchanged
        run.not_seen = outcome.not_seen
        run.failed = outcome.failed
        run.status = "success"
        run.finished_at = utc_now_iso()
        session.commit()
    except Exception:
        session.rollback()
        raise

    return outcome


def _dump(record: dict) -> str:
    return json.dumps(record, sort_keys=True, ensure_ascii=False)