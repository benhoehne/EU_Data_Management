import copy
import json
from pathlib import Path

import pytest
from sqlalchemy import select

from portal_sync.domain.entities import EntityType
from portal_sync.errors import SourceIncompleteError, SourceSchemaChangedError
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


def test_duplicate_identity_blocked(session):
    base = proposal_records()[0]
    records = [base, copy.deepcopy(base)]
    outcome = import_records(session, EntityType.PROPOSALS, records, ORG)
    assert outcome.blocked == 1
    assert outcome.valid == 1
    assert outcome.new == 1
    assert repositories.count_entities(session, EntityType.PROPOSALS, ORG) == 1


def test_missing_identity_blocked(session):
    outcome = import_records(
        session, EntityType.PROPOSALS, [{"title": "No id", "status": "DRAFT"}], ORG
    )
    assert outcome.blocked == 1
    assert outcome.new == 0
    assert repositories.count_entities(session, EntityType.PROPOSALS, ORG) == 0


def test_annotation_preserved(session):
    from portal_sync.persistence.models import ProposalAnnotation

    records = proposal_records()
    import_records(session, EntityType.PROPOSALS, records, ORG)
    proposal = session.scalars(select(Proposal)).first()
    session.add(
        ProposalAnnotation(
            proposal_id=proposal.id, key="owner", value="alice",
            created_at="2024-01-01T00:00:00+00:00",
        )
    )
    session.commit()

    outcome = import_records(session, EntityType.PROPOSALS, records, ORG)
    assert outcome.changed == 0
    annotations = session.scalars(select(ProposalAnnotation)).all()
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