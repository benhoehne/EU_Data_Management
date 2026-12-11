"""Alias-based identity (step A2): migration 0004, resolution, D1 link switch."""
import copy
import shutil
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import select, text

from portal_sync.config import AppConfig
from portal_sync.domain.entities import EntityType
from portal_sync.errors import SourceValidationError
from portal_sync.persistence import database
from portal_sync.persistence.models import (
    AcronymHistory,
    ChangeEvent,
    EntityAlias,
    EntityFieldValue,
    FieldDefinition,
    Proposal,
)
from portal_sync.services.importer import import_records
from portal_sync.services.ingest import ingest_payload

ORG = "TEST_ORG"
P = EntityType.PROPOSALS


def draft(**extra):
    base = {"internalId": "D-1", "acronym": "ALPHA", "title": "Alpha", "status": "DRAFT",
            "call": "CALL-1"}
    base.update(extra)
    return base


def submitted(**extra):
    base = {"internalId": "S-9", "draftId": "D-1", "number": "N-100", "acronym": "ALPHA",
            "title": "Alpha", "status": "SUBMITTED", "call": "CALL-1"}
    base.update(extra)
    return base


def aliases(session):
    rows = session.scalars(select(EntityAlias)).all()
    return {(r.alias_kind, r.alias_value): r.entity_id for r in rows}


def proposals(session):
    return session.scalars(select(Proposal)).all()


def add_user_field(session, entity_id):
    field = session.scalars(select(FieldDefinition).where(FieldDefinition.key == "pi")).first()
    session.add(EntityFieldValue(entity_type="proposal", entity_id=entity_id, field_id=field.id,
                                 value="Dr. Doe", updated_by="u", updated_at="t"))
    session.commit()


# --- D1 switch -----------------------------------------------------------------------------


def test_draft_to_submitted_links_and_keeps_user_fields_when_on(session):
    import_records(session, P, [draft()], ORG, link_by_draft_id=True)
    original = proposals(session)[0]
    original_id = original.id
    add_user_field(session, original_id)

    outcome = import_records(session, P, [submitted()], ORG, link_by_draft_id=True)
    assert (outcome.new, outcome.changed, outcome.linked) == (0, 1, 1)
    rows = proposals(session)
    assert len(rows) == 1
    assert rows[0].id == original_id
    assert rows[0].record_version == 2
    assert rows[0].internal_id == "S-9"
    assert rows[0].source_key == "D-1"  # stable key of the first sighting
    value = session.scalars(select(EntityFieldValue)).one()
    assert (value.entity_id, value.value) == (original_id, "Dr. Doe")
    assert aliases(session) == {
        ("internal_id", "D-1"): original_id,
        ("internal_id", "S-9"): original_id,
        ("draft_id", "D-1"): original_id,
        ("number", "N-100"): original_id,
    }
    events = session.scalars(
        select(ChangeEvent).where(ChangeEvent.run_id == outcome.run_id)
    ).all()
    assert [e.change_type for e in events] == ["updated"]

    again = import_records(session, P, [submitted()], ORG, link_by_draft_id=True)
    assert (again.new, again.changed, again.unchanged, again.not_seen) == (0, 0, 1, 0)
    assert proposals(session)[0].record_version == 2


def test_draft_to_submitted_creates_new_record_when_off(session):
    import_records(session, P, [draft()], ORG)
    outcome = import_records(session, P, [submitted()], ORG)  # default: OFF
    assert (outcome.new, outcome.changed, outcome.linked) == (1, 0, 0)
    assert len(proposals(session)) == 2
    assert outcome.not_seen == 1  # the draft is "not seen", never deleted
    # the draftId is recorded as evidence but did not link
    assert ("draft_id", "D-1") in aliases(session)
    # identical re-import changes nothing
    again = import_records(session, P, [draft(), submitted()], ORG)
    assert (again.new, again.changed, again.unchanged) == (0, 0, 2)


def test_two_records_sharing_a_draft_id_off_do_not_collide(session):
    one = submitted(internalId="S-1", number="N-1")
    two = submitted(internalId="S-2", number="N-2")
    outcome = import_records(session, P, [one, two], ORG)
    assert outcome.new == 2


def test_config_switch_is_wired_through_ingest(session, example_config):
    assert example_config.identity.link_by_draft_id is False
    envelope = {"proposalList": {"odsOrganisationProposal": [draft()]}}
    ingest_payload(session, P, envelope, example_config)
    on: AppConfig = example_config.model_copy(deep=True)
    on.identity.link_by_draft_id = True
    off = ingest_payload(session, P, {"proposalList": {"odsOrganisationProposal": [submitted()]}}, example_config)
    assert off.new == 1 and off.linked == 0
    # fresh start with the switch on
    session.query(Proposal).delete()
    session.query(EntityAlias).delete()
    session.commit()
    ingest_payload(session, P, {"proposalList": {"odsOrganisationProposal": [draft()]}}, on)
    result = ingest_payload(session, P, {"proposalList": {"odsOrganisationProposal": [submitted()]}}, on)
    assert (result.new, result.changed, result.linked) == (0, 1, 1)


# --- conflicts ------------------------------------------------------------------------------


def test_conflicting_aliases_block_without_writing(session):
    import_records(session, P, [draft(number="N-1"), draft(internalId="D-2", number="N-2")], ORG)
    snapshot = session.execute(text("SELECT id, record_version FROM proposals ORDER BY id")).all()
    runs_before = session.execute(text("SELECT COUNT(*) FROM import_runs")).scalar()
    conflicting = draft(internalId="D-1", number="N-2")
    with pytest.raises(SourceValidationError, match="conflicting_aliases"):
        import_records(session, P, [conflicting], ORG)
    session.rollback()
    assert session.execute(text("SELECT id, record_version FROM proposals ORDER BY id")).all() == snapshot
    assert session.execute(text("SELECT COUNT(*) FROM import_runs")).scalar() == runs_before


def test_draft_id_pointing_at_two_records_blocks_when_on(session):
    import_records(session, P, [draft(), draft(internalId="D-2", acronym="B", number="N-2")],
                   ORG, link_by_draft_id=True)
    clash = submitted(internalId="S-5", draftId="D-1", number="N-2")
    with pytest.raises(SourceValidationError, match="conflicting_aliases"):
        import_records(session, P, [clash], ORG, link_by_draft_id=True)


def test_two_incoming_records_for_one_existing_record_block(session):
    import_records(session, P, [draft()], ORG, link_by_draft_id=True)
    batch = [draft(), submitted()]  # the old draft is still listed next to its successor
    with pytest.raises(SourceValidationError, match="duplicate_identity"):
        import_records(session, P, batch, ORG, link_by_draft_id=True)


def test_new_records_claiming_the_same_number_block(session):
    batch = [draft(number="N-1"), draft(internalId="D-2", number="N-1")]
    with pytest.raises(SourceValidationError, match="duplicate_alias"):
        import_records(session, P, batch, ORG)


def test_dry_run_resolves_but_writes_nothing(session):
    import_records(session, P, [draft()], ORG, link_by_draft_id=True)
    outcome = import_records(session, P, [submitted()], ORG, link_by_draft_id=True, dry_run=True)
    assert (outcome.changed, outcome.linked, outcome.run_id) == (1, 1, None)
    assert aliases(session).get(("internal_id", "S-9")) is None


# --- other aliases, acronym history ---------------------------------------------------------


def test_new_internal_id_with_known_number_links_to_the_same_record(session):
    import_records(session, P, [draft(internalId="D-1", number="N-1")], ORG)
    outcome = import_records(session, P, [draft(internalId="D-2", number="N-1")], ORG)
    assert (outcome.new, outcome.changed, outcome.linked) == (0, 1, 1)
    assert len(proposals(session)) == 1


def test_acronym_history_records_renames(session):
    import_records(session, P, [draft()], ORG)
    import_records(session, P, [draft(acronym="GAMMA")], ORG)
    import_records(session, P, [draft(acronym="ALPHA")], ORG)  # renamed back
    rows = session.scalars(select(AcronymHistory)).all()
    assert sorted(r.acronym for r in rows) == ["ALPHA", "GAMMA"]
    assert len(proposals(session)) == 1


def test_identical_reimport_means_zero_changes(session):
    batch = [draft(), draft(internalId="D-2", acronym="B", number="N-2")]
    import_records(session, P, batch, ORG)
    snapshot = session.execute(
        text("SELECT id, record_version, source_changed_at FROM proposals ORDER BY id")
    ).all()
    again = import_records(session, P, copy.deepcopy(batch), ORG)
    assert (again.new, again.changed, again.unchanged) == (0, 0, 2)
    assert session.execute(
        text("SELECT id, record_version, source_changed_at FROM proposals ORDER BY id")
    ).all() == snapshot
    assert session.scalars(
        select(ChangeEvent).where(ChangeEvent.run_id == again.run_id)
    ).all() == []


# --- migration 0004 -------------------------------------------------------------------------


def _at_0003(path: Path) -> None:
    from alembic import command

    engine = database.make_engine(path)
    command.upgrade(database._alembic_config(engine), "0003")
    engine.dispose()


def _insert(con, id_, key, first, **cols):
    values = {"id": id_, "organisation_key": "O", "source_key": key, "source_hash": "h",
              "normalizer_version": "n", "record_version": 1, "first_imported_at": first, **cols}
    con.execute(
        f"INSERT INTO proposals ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
        list(values.values()),
    )


def test_migration_backfills_aliases_on_a_copy_of_a_populated_db(tmp_path):
    original = tmp_path / "live.sqlite3"
    _at_0003(original)
    con = sqlite3.connect(original)
    _insert(con, "a", "I-1", "2024-01-01", internal_id="I-1", source_number="N-1",
            business_identifier="B-1", acronym="AAA",
            source_payload_json='{"draftId": "I-0"}')
    _insert(con, "b", "I-2", "2024-01-02", internal_id="I-2", acronym="BBB")
    # a pre-existing duplicate number: the first record keeps the alias, the migration survives
    _insert(con, "c", "I-3", "2024-01-03", internal_id="I-3", source_number="N-1")
    con.commit()
    con.close()
    before = original.read_bytes()

    copy_path = tmp_path / "copy.sqlite3"
    shutil.copy2(original, copy_path)
    engine = database.make_engine(copy_path)
    database.upgrade_db(engine)
    engine.dispose()

    assert original.read_bytes() == before
    con = sqlite3.connect(copy_path)
    got = set(con.execute("SELECT entity_id, alias_kind, alias_value FROM entity_aliases"))
    assert got == {
        ("a", "internal_id", "I-1"), ("a", "number", "N-1"), ("a", "business_identifier", "B-1"),
        ("a", "draft_id", "I-0"), ("b", "internal_id", "I-2"), ("c", "internal_id", "I-3"),
    }
    assert set(con.execute("SELECT entity_id, acronym FROM acronym_history")) == {
        ("a", "AAA"), ("b", "BBB")}
    assert con.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == 3  # nothing deleted
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone() == ("0007",)
    con.close()

    # the migrated copy is immediately usable by the importer: identical data = no changes
    engine = database.make_engine(copy_path)
    with database.make_session_factory(engine)() as s:
        outcome = import_records(s, P, [{"internalId": "I-2", "acronym": "BBB"}], "O",
                                 min_records=1, shrink_ratio=0.0)
        assert outcome.new == 0
    engine.dispose()


def test_migration_downgrade_to_0003(tmp_path):
    from alembic import command

    path = tmp_path / "d.sqlite3"
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    command.downgrade(database._alembic_config(engine), "0003")
    with engine.connect() as c:
        tables = {r[0] for r in c.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not tables & {"entity_aliases", "acronym_history"}
    engine.dispose()
