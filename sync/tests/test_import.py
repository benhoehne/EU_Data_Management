import copy
import json
from pathlib import Path

import pytest
from sqlalchemy import select

from portal_sync.domain.entities import EntityType
from portal_sync.errors import (
    SourceIncompleteError,
    SourceSchemaChangedError,
    SourceValidationError,
)
from portal_sync.persistence import repositories
from portal_sync.persistence.models import ChangeEvent, Proposal
from portal_sync.services.importer import import_records
from portal_sync.services.parser import extract_records

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ORG = "TEST_ORG"
PROPOSAL_ROOTS = ["proposalList", "odsOrganisationProposal"]


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def proposal_records():
    return extract_records(load("proposals.json"), EntityType.PROPOSALS, PROPOSAL_ROOTS)


def test_import_creates_records(session):
    outcome = import_records(session, EntityType.PROPOSALS, proposal_records(), ORG)
    assert outcome.received == 2
    assert outcome.new == 2
    assert outcome.changed == 0
    assert repositories.count_entities(session, EntityType.PROPOSALS, ORG) == 2
    proposal = session.scalars(
        select(Proposal).where(Proposal.internal_id == "P-1001")
    ).first()
    assert proposal.record_version == 1
    assert proposal.status_code == "SUBMITTED"


def test_idempotent_second_import(session):
    records = proposal_records()
    import_records(session, EntityType.PROPOSALS, records, ORG)
    outcome = import_records(session, EntityType.PROPOSALS, records, ORG)
    assert outcome.new == 0
    assert outcome.changed == 0
    assert outcome.unchanged == 2
    assert repositories.count_entities(session, EntityType.PROPOSALS, ORG) == 2
    proposal = session.scalars(
        select(Proposal).where(Proposal.internal_id == "P-1001")
    ).first()
    assert proposal.record_version == 1


def test_single_field_change_bumps_version(session):
    import_records(session, EntityType.PROPOSALS, proposal_records(), ORG)
    changed = copy.deepcopy(proposal_records())
    changed[0]["title"] = "Changed title"
    outcome = import_records(session, EntityType.PROPOSALS, changed, ORG)
    assert outcome.changed == 1
    assert outcome.unchanged == 1
    proposal = session.scalars(
        select(Proposal).where(Proposal.internal_id == "P-1001")
    ).first()
    assert proposal.record_version == 2
    assert proposal.title == "Changed title"
    events = session.scalars(
        select(ChangeEvent).where(ChangeEvent.run_id == outcome.run_id)
    ).all()
    assert len(events) == 1
    assert events[0].change_type == "updated"


def test_missing_root_raises_schema_error():
    with pytest.raises(SourceSchemaChangedError):
        extract_records(
            load("proposals_missing_root.json"), EntityType.PROPOSALS, PROPOSAL_ROOTS
        )


def test_empty_export_raises(session):
    records = extract_records(
        load("proposals_empty.json"), EntityType.PROPOSALS, PROPOSAL_ROOTS
    )
    with pytest.raises(SourceIncompleteError):
        import_records(session, EntityType.PROPOSALS, records, ORG)


def test_shortened_export_raises(session):
    import_records(session, EntityType.PROPOSALS, proposal_records(), ORG)
    with pytest.raises(SourceIncompleteError):
        import_records(
            session, EntityType.PROPOSALS, proposal_records()[:1], ORG, previous_count=4
        )


def test_duplicate_identity_rejects_entire_batch(session):
    from portal_sync.persistence.models import ImportRun

    base = proposal_records()[0]
    records = [base, copy.deepcopy(base), proposal_records()[1]]
    with pytest.raises(SourceValidationError, match="duplicate_identity"):
        import_records(session, EntityType.PROPOSALS, records, ORG)
    assert repositories.count_entities(session, EntityType.PROPOSALS, ORG) == 0
    assert session.query(ImportRun).count() == 0


def test_missing_identity_rejects_valid_rows_too(session):
    records = proposal_records() + [{"title": "No id", "status": "DRAFT"}]
    with pytest.raises(SourceValidationError, match="missing_identity"):
        import_records(session, EntityType.PROPOSALS, records, ORG)
    assert repositories.count_entities(session, EntityType.PROPOSALS, ORG) == 0


def test_partner_rows_persist_and_remain_idempotent(session):
    from portal_sync.persistence.models import ProposalPartner

    records = proposal_records()
    import_records(session, EntityType.PROPOSALS, records, ORG)
    partners = session.scalars(select(ProposalPartner)).all()
    assert len(partners) == 2
    original_ids = {partner.id for partner in partners}

    import_records(session, EntityType.PROPOSALS, records, ORG)
    assert {partner.id for partner in session.scalars(select(ProposalPartner))} == original_ids

    changed = copy.deepcopy(records)
    changed[0]["proposalPartnerList"][0]["role"] = "lead"
    outcome = import_records(session, EntityType.PROPOSALS, changed, ORG)
    assert outcome.changed == 1
    partners = session.scalars(select(ProposalPartner)).all()
    assert len(partners) == 2
    assert {partner.role for partner in partners} == {"lead", "partner"}


def test_unknown_fields_are_reported_and_valid_staging_is_saved(session):
    from portal_sync.persistence.models import StagingRecord

    records = proposal_records()
    records[0]["futureField"] = {"value": 1}
    outcome = import_records(session, EntityType.PROPOSALS, records, ORG)
    assert outcome.unknown_fields == ["futureField"]
    staging = session.scalars(
        select(StagingRecord).where(StagingRecord.run_id == outcome.run_id)
    ).all()
    assert len(staging) == 2
    assert all(row.validation_status == "valid" for row in staging)


def test_invalid_partner_structure_aborts_before_dry_run(session):
    records = proposal_records()
    records[0]["proposalPartnerList"] = {"not": "a list"}
    with pytest.raises(SourceSchemaChangedError, match="must be a list"):
        import_records(session, EntityType.PROPOSALS, records, ORG, dry_run=True)
    assert repositories.count_entities(session, EntityType.PROPOSALS, ORG) == 0


def test_annotation_preserved(session):
    from portal_sync.persistence.models import EntityFieldValue, FieldDefinition

    records = proposal_records()
    import_records(session, EntityType.PROPOSALS, records, ORG)
    proposal = session.scalars(select(Proposal)).first()
    session.add(
        EntityFieldValue(
            entity_type="proposal", entity_id=proposal.id,
            field_id=session.scalars(
                select(FieldDefinition.id).where(
                    FieldDefinition.entity_type == "proposal", FieldDefinition.key == "pi"
                )
            ).one(),
            value="alice", updated_by="t", updated_at="2024-01-01T00:00:00+00:00",
        )
    )
    session.commit()

    outcome = import_records(session, EntityType.PROPOSALS, records, ORG)
    assert outcome.changed == 0
    annotations = session.scalars(select(EntityFieldValue)).all()
    assert len(annotations) == 1
    assert annotations[0].value == "alice"


def test_not_seen_not_deleted(session):
    records = proposal_records()
    import_records(session, EntityType.PROPOSALS, records, ORG)
    outcome = import_records(session, EntityType.PROPOSALS, records[:1], ORG)
    assert outcome.not_seen == 1
    assert repositories.count_entities(session, EntityType.PROPOSALS, ORG) == 2


def test_dry_run_no_writes(session):
    from sqlalchemy import func

    from portal_sync.persistence.models import ImportRun

    outcome = import_records(
        session, EntityType.PROPOSALS, proposal_records(), ORG, dry_run=True
    )
    assert outcome.new == 2
    assert repositories.count_entities(session, EntityType.PROPOSALS, ORG) == 0
    assert session.scalar(select(func.count()).select_from(ImportRun)) == 0


def test_unique_constraint(session):
    from sqlalchemy.exc import IntegrityError

    session.add(
        Proposal(
            id="id-1", organisation_key=ORG, source_key="K", source_hash="h",
            normalizer_version="canonical-v1", record_version=1,
            first_imported_at="2024-01-01T00:00:00+00:00",
        )
    )
    session.add(
        Proposal(
            id="id-2", organisation_key=ORG, source_key="K", source_hash="h",
            normalizer_version="canonical-v1", record_version=1,
            first_imported_at="2024-01-01T00:00:00+00:00",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_actions_only_difference_is_unchanged(session):
    records = proposal_records()
    records[0]["actions"] = ["EDIT"]
    import_records(session, EntityType.PROPOSALS, records, ORG)
    again = copy.deepcopy(records)
    again[0]["actions"] = ["EDIT", "WITHDRAW"]
    outcome = import_records(session, EntityType.PROPOSALS, again, ORG)
    assert outcome.changed == 0
    assert outcome.unchanged == 2


def test_update_names_unmapped_source_fields_when_payload_retained(session):
    records = proposal_records()
    records[0]["dg"] = "RTD"
    import_records(session, EntityType.PROPOSALS, records, ORG, retain_raw_exports=True)
    changed = copy.deepcopy(records)
    changed[0]["dg"] = "EAC"
    outcome = import_records(
        session, EntityType.PROPOSALS, changed, ORG, retain_raw_exports=True
    )
    assert outcome.changed == 1
    event = session.scalars(
        select(ChangeEvent).where(ChangeEvent.run_id == outcome.run_id)
    ).one()
    assert "source:dg" in event.changed_fields_json
