"""SQLAlchemy data model (guide §5).

Conventions:
- IDs as TEXT (UUIDs).
- Timestamps as ISO-8601 UTC strings.
- Monetary values as decimal TEXT (currency remains subject to clarification §15).
- Separate business tables ``proposals`` and ``projects`` plus separate
  user-field tables (``field_definitions`` / ``entity_field_values``, migration 0005);
  typed foreign keys wherever a real relation exists. ``record_presence``/``record_observations`` use an
  explicit ``entity_type`` discriminator (soft reference, not a foreign key).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_id() -> str:
    return str(uuid.uuid4())


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class Base(DeclarativeBase):
    pass


class EntityColumns:
    """Common business columns shared by ``proposals`` and ``projects``."""

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organisation_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    source_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    source_number: Mapped[str | None] = mapped_column(String(255), nullable=True)
    business_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    internal_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    acronym: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    phase: Mapped[str | None] = mapped_column(String(100), nullable=True)
    program_code: Mapped[str | None] = mapped_column(String(255), nullable=True)
    funding_scheme: Mapped[str | None] = mapped_column(String(255), nullable=True)
    call_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    topic: Mapped[str | None] = mapped_column(String(255), nullable=True)

    start_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    end_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    requested_ec_contribution: Mapped[str | None] = mapped_column(String(64), nullable=True)
    total_cost: Mapped[str | None] = mapped_column(String(64), nullable=True)
    duration: Mapped[str | None] = mapped_column(String(40), nullable=True)
    number_of_partners: Mapped[int | None] = mapped_column(Integer, nullable=True)

    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    normalizer_version: Mapped[str] = mapped_column(String(64), nullable=False)
    source_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_imported_at: Mapped[str] = mapped_column(String(40), nullable=False)
    source_changed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    merged_into: Mapped[str | None] = mapped_column(String(36), nullable=True)


class Proposal(EntityColumns, Base):
    __tablename__ = "proposals"

    submission_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    call_closure_date: Mapped[str | None] = mapped_column(String(40), nullable=True)

    __table_args__ = (
        UniqueConstraint("organisation_key", "source_key", name="uq_proposals_org_source"),
    )


class Project(EntityColumns, Base):
    __tablename__ = "projects"

    effective_closure_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    keywords: Mapped[str | None] = mapped_column(Text, nullable=True)
    free_keywords: Mapped[str | None] = mapped_column(Text, nullable=True)
    activity_codes: Mapped[str | None] = mapped_column(Text, nullable=True)
    project_tags: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("organisation_key", "source_key", name="uq_projects_org_source"),
    )


class ProposalPartner(Base):
    __tablename__ = "proposal_partners"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    proposal_id: Mapped[str] = mapped_column(
        ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str | None] = mapped_column(String(255), nullable=True)
    data_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    partner_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    total_cost: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_ec_contribution: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # contract v1.7 (migration 0012): contact person of the partner entry (portal contactInfo)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_role: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ProjectPartner(Base):
    __tablename__ = "project_partners"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str | None] = mapped_column(String(255), nullable=True)
    data_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    partner_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    total_cost: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_ec_contribution: Mapped[str | None] = mapped_column(String(64), nullable=True)


class FieldDefinition(Base):
    """User-defined (or portal-owned) field; ``is_match_key`` fields feed the matcher."""

    __tablename__ = "field_definitions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    is_match_key: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    choices_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner: Mapped[str] = mapped_column(String(20), nullable=False, default="user")
    created_by: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    archived_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # contract v1.3 (migration 0009): NULL = global field, else the key of a team
    team_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # contract v1.4 (migration 0010): NULL = not personal, else the sanitised name of the creator
    owner_user: Mapped[str | None] = mapped_column(String(40), nullable=True)

    __table_args__ = (
        UniqueConstraint("entity_type", "key", name="uq_field_definitions_entity_key"),
    )


class Team(Base):
    """A team (contract v1.3): organises fields and limits who edits them."""

    __tablename__ = "teams"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    label: Mapped[str] = mapped_column(String(100), nullable=False)


class TeamMember(Base):
    __tablename__ = "team_members"

    team_key: Mapped[str] = mapped_column(
        ForeignKey("teams.key", ondelete="CASCADE"), primary_key=True
    )
    user: Mapped[str] = mapped_column(String(40), primary_key=True)


class RecordTeam(Base):
    """Team of a proposal or project (contract v1.8, migration 0013). ``team_key`` NULL = released;
    the row stays so that ``version`` never restarts."""

    __tablename__ = "record_teams"

    entity_type: Mapped[str] = mapped_column(String(40), primary_key=True)
    entity_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    team_key: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    updated_by: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)
    changeset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class EntityFieldValue(Base):
    __tablename__ = "entity_field_values"

    entity_type: Mapped[str] = mapped_column(String(40), primary_key=True)
    entity_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    field_id: Mapped[str] = mapped_column(
        ForeignKey("field_definitions.id"), primary_key=True, index=True
    )
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class EditLog(Base):
    """Append-only history of user edits (UPDATE/DELETE are blocked by triggers)."""

    __tablename__ = "edit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    changeset_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    op_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    op: Mapped[str] = mapped_column(String(40), nullable=False)
    author: Mapped[str] = mapped_column(String(100), nullable=False)
    at: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    field_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class AppliedChangeset(Base):
    __tablename__ = "applied_changesets"

    changeset_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_at: Mapped[str] = mapped_column(String(40), nullable=False)
    author: Mapped[str | None] = mapped_column(String(100), nullable=True)
    results_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    base_snapshot_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)


class HeldOperation(Base):
    """A ``set_value`` held for the operator (contract v1.5, migration 0011): value-vs-value clash."""

    __tablename__ = "held_operations"
    __table_args__ = (UniqueConstraint("changeset_id", "op_index", name="uq_held_operations_op"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    changeset_id: Mapped[str] = mapped_column(String(36), nullable=False)
    op_index: Mapped[int] = mapped_column(Integer, nullable=False)
    author: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    field_id: Mapped[str] = mapped_column(String(36), nullable=False)
    held_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    base_value_version: Mapped[int] = mapped_column(Integer, nullable=False)
    current_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open",
                                        server_default="open", index=True)
    decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    resolved_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class PublishLog(Base):
    """Operator-side record of every publication (never part of the published snapshot)."""

    __tablename__ = "publish_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # pending|published|aborted
    snapshot: Mapped[str] = mapped_column(String(128), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    published_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class HandoverLog(Base):
    """Append-only operator hand-over bookkeeping (local; never part of the published snapshot)."""

    __tablename__ = "handover_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event: Mapped[str] = mapped_column(String(20), nullable=False)  # export|export_aborted|import
    at: Mapped[str] = mapped_column(String(40), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    operator: Mapped[str] = mapped_column(String(255), nullable=False)
    last_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class MatchCandidate(Base):
    __tablename__ = "match_candidates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    left_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    right_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    evidence_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    decided_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    decision_changeset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class MergeLog(Base):
    __tablename__ = "merge_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    survivor_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    merged_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    candidate_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    merged_by: Mapped[str] = mapped_column(String(100), nullable=False)
    merged_at: Mapped[str] = mapped_column(String(40), nullable=False)
    undone_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    undone_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class ProposalProjectLink(Base):
    __tablename__ = "proposal_project_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    proposal_id: Mapped[str] = mapped_column(
        ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    verified_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    link_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    candidate_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[str | None] = mapped_column(String(40), nullable=True)

    __table_args__ = (
        UniqueConstraint("proposal_id", "project_id", name="uq_proposal_project_link"),
    )


class ProposalLink(Base):
    """Link between two proposals that stay separate records (e.g. a resubmission)."""

    __tablename__ = "proposal_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    left_id: Mapped[str] = mapped_column(
        ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    right_id: Mapped[str] = mapped_column(
        ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    link_kind: Mapped[str] = mapped_column(String(30), nullable=False)
    candidate_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("left_id", "right_id", "link_kind", name="uq_proposal_links_pair"),
    )


class ImportRun(Base):
    __tablename__ = "import_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_kind: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    organisation_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    changed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unchanged: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    normalizer_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[str] = mapped_column(String(40), nullable=False)
    finished_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("import_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class StagingRecord(Base):
    __tablename__ = "staging_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("import_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    batch_id: Mapped[str | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="CASCADE"), nullable=True
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_number: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    record_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    identity_status: Mapped[str] = mapped_column(String(40), nullable=False)
    validation_status: Mapped[str] = mapped_column(String(40), nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class RecordPresence(Base):
    __tablename__ = "record_presence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("import_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    seen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class ChangeEvent(Base):
    __tablename__ = "change_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("import_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    change_type: Mapped[str] = mapped_column(String(40), nullable=False)
    old_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_version: Mapped[int] = mapped_column(Integer, nullable=False)
    changed_fields_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[str] = mapped_column(String(40), nullable=False)


class RecordObservation(Base):
    __tablename__ = "record_observations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    observation_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class SyncTarget(Base):
    __tablename__ = "sync_targets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    config_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class SyncLink(Base):
    __tablename__ = "sync_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    target_id: Mapped[str] = mapped_column(
        ForeignKey("sync_targets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    external_item_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    confirmed_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    synced_at: Mapped[str | None] = mapped_column(String(40), nullable=True)

    __table_args__ = (
        UniqueConstraint("target_id", "entity_type", "entity_id", name="uq_sync_link_target_entity"),
    )


class SyncCursor(Base):
    __tablename__ = "sync_cursors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    target_id: Mapped[str] = mapped_column(
        ForeignKey("sync_targets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class SyncOutbox(Base):
    __tablename__ = "sync_outbox"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    target_id: Mapped[str] = mapped_column(
        ForeignKey("sync_targets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class SyncConflict(Base):
    __tablename__ = "sync_conflicts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    target_id: Mapped[str] = mapped_column(
        ForeignKey("sync_targets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    base_value_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    local_value_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_value_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class ExportRun(Base):
    """Audit record for one successfully written output adapter run."""

    __tablename__ = "export_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    adapter: Mapped[str] = mapped_column(String(40), nullable=False)
    profile: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(40), nullable=False)
    organisation_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_path: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[str] = mapped_column(String(40), nullable=False)
    completed_at: Mapped[str] = mapped_column(String(40), nullable=False)


class ExcelExportState(Base):
    """Last confirmed profile-specific representation of an exported entity."""

    __tablename__ = "excel_export_states"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile: Mapped[str] = mapped_column(String(100), nullable=False)
    organisation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    target_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    confirmed_version: Mapped[int] = mapped_column(Integer, nullable=False)
    exported_at: Mapped[str] = mapped_column(String(40), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "profile",
            "organisation_key",
            "entity_type",
            "entity_id",
            name="uq_excel_export_state_entity",
        ),
    )


class EntityAlias(Base):
    """Every portal identifier a record was seen under (migration 0004, step A2)."""

    __tablename__ = "entity_aliases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organisation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    alias_kind: Mapped[str] = mapped_column(String(30), nullable=False)
    alias_value: Mapped[str] = mapped_column(String(255), nullable=False)
    first_seen_run: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_seen_run: Mapped[str | None] = mapped_column(String(36), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "organisation_key", "entity_type", "alias_kind", "alias_value",
            name="uq_entity_aliases_value",
        ),
    )


class AcronymHistory(Base):
    __tablename__ = "acronym_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    acronym: Mapped[str] = mapped_column(String(255), nullable=False)
    first_seen_at: Mapped[str] = mapped_column(String(40), nullable=False)
    last_seen_at: Mapped[str] = mapped_column(String(40), nullable=False)

    __table_args__ = (
        UniqueConstraint("entity_type", "entity_id", "acronym", name="uq_acronym_history"),
    )
