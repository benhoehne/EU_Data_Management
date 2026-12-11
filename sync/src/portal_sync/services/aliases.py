"""Alias-based record resolution (plan step A2).

Every portal identifier a record has carried is an alias of the stable local record id.
The importer resolves an incoming record through *all* of its aliases:

- no alias known                      -> new record
- all known aliases agree on a record -> that record (update, version +1)
- aliases point at different records  -> conflict, the batch is blocked (never guessed)

``draftId`` only counts as a lookup key when ``identity.link_by_draft_id`` is on (decision D1).
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.entities import EntityType
from ..domain.identity import SourceIdentity, lookup_aliases, own_aliases
from ..persistence.models import AcronymHistory, EntityAlias

AliasKey = tuple[str, str]


@dataclass
class Resolution:
    identity: SourceIdentity
    record: dict
    entity_id: str | None  # None = create
    linked: bool = False  # matched an existing record under a different source key


def load_alias_rows(
    session: Session, entity_type: EntityType, organisation_key: str
) -> dict[AliasKey, EntityAlias]:
    rows = session.scalars(
        select(EntityAlias).where(
            EntityAlias.organisation_key == organisation_key,
            EntityAlias.entity_type == entity_type.value,
        )
    ).all()
    return {(row.alias_kind, row.alias_value): row for row in rows}


def resolve_records(
    records: Sequence[tuple[SourceIdentity, dict]],
    alias_rows: dict[AliasKey, EntityAlias],
    entities_by_id: dict[str, Any],
    *,
    link_by_draft_id: bool,
) -> tuple[list[Resolution], list[tuple[dict, str]]]:
    """Resolve each record to an existing entity id (or None) and collect blocking conflicts."""
    entities_by_source_key = {e.source_key: e for e in entities_by_id.values()}

    def visible(entity_id: str) -> str:
        """Follow ``merged_into`` (step A3): group records of one merge so they do not conflict."""
        seen: set[str] = set()
        while entity_id not in seen:
            seen.add(entity_id)
            target = getattr(entities_by_id.get(entity_id), "merged_into", None)
            if not target or target not in entities_by_id:
                break
            entity_id = target
        return entity_id

    resolutions: list[Resolution] = []
    blocked: list[tuple[dict, str]] = []
    for identity, record in records:
        hits: dict[str, list[str]] = defaultdict(list)  # visible record -> alias kinds
        direct: dict[str, set[str]] = defaultdict(set)  # visible record -> records hit itself
        for kind, value in lookup_aliases(identity, link_by_draft_id=link_by_draft_id):
            row = alias_rows.get((kind, value))
            if row is not None:
                hits[visible(row.entity_id)].append(kind)
                direct[visible(row.entity_id)].add(row.entity_id)
        by_source = entities_by_source_key.get(identity.source_key)
        if by_source is not None:
            hits[visible(by_source.id)].append("source_key")
            direct[visible(by_source.id)].add(by_source.id)
        if len(hits) > 1:
            kinds = "; ".join(f"{'+'.join(sorted(set(k)))}" for k in hits.values())
            blocked.append((record, f"conflicting_aliases ({kinds} point at different records)"))
            continue
        # a hidden (merged-away) record keeps receiving its own portal data: the survivor's
        # portal fields are never overwritten by it, and an undo restores both exactly
        entity_id = None
        if by_source is not None:
            entity_id = by_source.id
        elif hits:
            group = direct[next(iter(hits))]
            # the record that owns the alias itself (an absorbed one stays addressable); if the
            # aliases name several records of one merge group, fall back to the visible one
            entity_id = next(iter(group)) if len(group) == 1 else next(iter(hits))
        linked = False
        if entity_id is not None:
            owner = entities_by_id.get(entity_id)
            linked = owner is not None and owner.source_key != identity.source_key
        resolutions.append(Resolution(identity, record, entity_id, linked))

    # Two incoming records must not end up as the same record, nor claim the same new alias.
    by_entity: dict[str, list[Resolution]] = defaultdict(list)
    claims: dict[AliasKey, list[Resolution]] = defaultdict(list)
    for resolution in resolutions:
        if resolution.entity_id is not None:
            by_entity[resolution.entity_id].append(resolution)
        for kind, value in own_aliases(resolution.identity):
            if kind != "draft_id" or link_by_draft_id:
                claims[(kind, value)].append(resolution)
    bad: dict[int, str] = {}
    for group in by_entity.values():
        if len(group) > 1:
            for resolution in group:
                bad[id(resolution)] = "duplicate_identity (resolves to the same existing record)"
    for (kind, _value), group in claims.items():
        if len(group) > 1:
            for resolution in group:
                bad.setdefault(id(resolution), f"duplicate_alias ({kind} used by several records)")
    kept: list[Resolution] = []
    for resolution in resolutions:
        reason = bad.get(id(resolution))
        if reason is None:
            kept.append(resolution)
        else:
            blocked.append((resolution.record, reason))
    return kept, blocked


def register_aliases(
    session: Session,
    alias_rows: dict[AliasKey, EntityAlias],
    *,
    organisation_key: str,
    entity_type: EntityType,
    entity_id: str,
    identity: SourceIdentity,
    run_id: str,
) -> None:
    """Record the record's own aliases; refresh ``last_seen_run`` of the known ones.

    A ``draftId`` already owned by another record is skipped (only possible while D1 linking
    is off; it is not used for identity then).
    """
    for kind, value in own_aliases(identity):
        row = alias_rows.get((kind, value))
        if row is None:
            row = EntityAlias(
                organisation_key=organisation_key,
                entity_type=entity_type.value,
                entity_id=entity_id,
                alias_kind=kind,
                alias_value=value,
                first_seen_run=run_id,
                last_seen_run=run_id,
            )
            session.add(row)
            alias_rows[(kind, value)] = row
        elif row.entity_id == entity_id:
            row.last_seen_run = run_id


def record_acronym(
    session: Session, entity_type: EntityType, entity_id: str, acronym: str | None, now: str
) -> None:
    if acronym is None or acronym == "":
        return
    row = session.scalars(
        select(AcronymHistory).where(
            AcronymHistory.entity_type == entity_type.value,
            AcronymHistory.entity_id == entity_id,
            AcronymHistory.acronym == acronym,
        )
    ).first()
    if row is None:
        session.add(
            AcronymHistory(
                entity_type=entity_type.value,
                entity_id=entity_id,
                acronym=acronym,
                first_seen_at=now,
                last_seen_at=now,
            )
        )
    else:
        row.last_seen_at = now
