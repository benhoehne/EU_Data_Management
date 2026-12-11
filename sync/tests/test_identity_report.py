"""Identity report (plan v2, step A1) on synthetic export series only."""
from sqlalchemy import select
from typer.testing import CliRunner

from portal_sync.cli import app
from portal_sync.domain.entities import EntityType
from portal_sync.persistence import database
from portal_sync.persistence.models import StagingRecord
from portal_sync.services import identity_report as ir
from portal_sync.services.importer import import_records

ORG = "TEST_ORG"


def rec(internal, status, *, draft=None, number=None, bid=None, acronym="ACR", call="CALL-A"):
    r = {"internalId": internal, "status": status, "acronym": acronym, "call": call}
    if draft:
        r["draftId"] = draft
    if number:
        r["number"] = number
    if bid:
        r["businessIdentifier"] = bid
    return r


def series(*runs):
    return [ir.RunSnapshot(f"r{i}", f"2026-01-0{i + 1}", list(r)) for i, r in enumerate(runs)]


def test_draft_to_submitted_with_new_internal_id_linked_by_draft_id():
    report = ir.analyse(series(
        [rec("D-1", "DRAFT", acronym="ALPHA")],
        [rec("S-9", "SUBMITTED", draft="D-1", number="111", acronym="ALPHA")],
    ))
    assert report.events[ir.NEW_DRAFTID_LINK] == 1
    assert report.draftid["draftId_matches_earlier_internalId"] == 1
    assert ir.STABLE not in report.events
    assert report.status_transitions["DRAFT -> SUBMITTED (new internalId)"] == 1
    # same acronym, but the two internalIds are one linked proposal, not a reuse
    assert report.acronyms[ir.ACR_LINKED] == 1
    assert ir.ACR_OTHER_CALL not in report.acronyms
    assert not any("Draft -> Submitted" in n for n in report.notes)


def test_draft_to_submitted_with_same_internal_id():
    report = ir.analyse(series(
        [rec("P-1", "DRAFT")],
        [rec("P-1", "SUBMITTED", number="111", bid="SEP-1")],
    ))
    assert report.events[ir.STABLE] == 1
    assert report.status_transitions["DRAFT -> SUBMITTED"] == 1
    assert report.stability["status_changed_same_internalId"] == 1
    assert report.stability["number_filled_later"] == 1
    assert report.stability["businessIdentifier_filled_later"] == 1
    assert ir.NEW_DRAFTID_LINK not in report.events
    assert ir.NEW_UNLINKED not in report.events
    assert report.notes == []  # a Draft -> Submitted move was observed


def test_acronym_renamed_keeps_identity():
    report = ir.analyse(series(
        [rec("P-1", "DRAFT", acronym="OLD")],
        [rec("P-1", "DRAFT", acronym="NEW")],
    ))
    assert report.events[ir.STABLE] == 1
    assert report.stability["acronym_changed_same_internalId"] == 1
    assert report.acronyms["internalIds_with_renamed_acronym"] == 1
    assert report.acronyms["acronyms_with_multiple_internalIds"] == 0


def test_resubmission_same_acronym_other_call_is_acronym_reuse():
    report = ir.analyse(series(
        [rec("P-1", "SUBMITTED", number="111", acronym="Resub", call="CALL-A")],
        [
            rec("P-1", "SUBMITTED", number="111", acronym="Resub", call="CALL-A"),
            rec("P-2", "DRAFT", number="222", acronym="RESUB", call="CALL-B"),
        ],
    ))
    assert report.events[ir.NEW_UNLINKED] == 1
    assert report.acronyms[ir.ACR_OTHER_CALL] == 1
    assert ir.ACR_LINKED not in report.acronyms
    assert report.acronyms["acronyms_with_multiple_internalIds"] == 1


def test_resubmission_same_call_classified_separately():
    report = ir.analyse(series(
        [rec("P-1", "SUBMITTED", acronym="X")],
        [rec("P-1", "SUBMITTED", acronym="X"), rec("P-2", "DRAFT", acronym="X")],
    ))
    assert report.acronyms[ir.ACR_SAME_CALL] == 1


def test_new_internal_id_linked_by_number():
    report = ir.analyse(series(
        [rec("A", "DRAFT", number="111")],
        [rec("B", "SUBMITTED", number="111")],
    ))
    assert report.events[ir.NEW_NUMBER_LINK] == 1


def test_fill_by_status_uniqueness_and_shapes():
    report = ir.analyse(series(
        [
            rec("P-1001", "DRAFT"),
            rec("P-1002", "SUBMITTED", number="1010101010", bid="SEP-1234567"),
            rec("P-1003", "SUBMITTED", number="1010101010", bid="SEP-7654321"),
        ],
    ))
    sub = report.fill_by_status["SUBMITTED"]
    assert sub["records"] == 2
    assert sub["number"]["filled"] == 2
    assert sub["draftId"]["filled"] == 0
    assert sub["internalId"]["shapes"] == {"A-9{4}": 2}
    assert report.fill_by_status["DRAFT"]["number"]["filled"] == 0
    assert report.uniqueness["number"] == {"runs_with_duplicates": 1, "duplicate_values": 1}
    assert report.uniqueness["internalId"]["duplicate_values"] == 0
    assert "only one run" in report.notes[0]


def test_output_contains_no_record_content():
    runs = series(
        [rec("SECRET-ID-1", "DRAFT", acronym="Secretacronym", call="SECRET-CALL")],
        [rec("SECRET-ID-2", "SUBMITTED", draft="SECRET-ID-1", number="9876543210",
             acronym="Secretacronym", call="SECRET-CALL")],
    )
    text = ir.format_report(ir.analyse(runs))
    for forbidden in ("SECRET", "Secretacronym", "9876543210"):
        assert forbidden.lower() not in text.lower()


def test_load_runs_from_retained_exports(session):
    import_records(session, EntityType.PROPOSALS, [rec("D-1", "DRAFT")], ORG,
                   retain_raw_exports=True)
    import_records(session, EntityType.PROPOSALS,
                   [rec("S-9", "SUBMITTED", draft="D-1")], ORG, retain_raw_exports=True)
    runs, without = ir.load_runs(session, ORG)
    assert without == 0 and len(runs) == 2
    report = ir.analyse(runs)
    assert report.events[ir.NEW_DRAFTID_LINK] == 1


def test_load_runs_without_retention(session):
    import_records(session, EntityType.PROPOSALS, [rec("D-1", "DRAFT")], ORG)
    runs, without = ir.load_runs(session, ORG)
    assert runs == [] and without == 1


def _config(tmp_path):
    db = tmp_path / "db.sqlite3"
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        f'[portal]\norganisation_id = "{ORG}"\n[database]\npath = "{db.as_posix()}"\n',
        encoding="utf-8",
    )
    return cfg, db


def test_cli_clear_message_when_nothing_retained(tmp_path):
    cfg, db = _config(tmp_path)
    engine = database.make_engine(db)
    database.upgrade_db(engine)
    with database.make_session_factory(engine)() as s:
        import_records(s, EntityType.PROPOSALS, [rec("D-1", "DRAFT")], ORG)
    engine.dispose()
    result = CliRunner().invoke(app, ["identity-report", "--config", str(cfg)])
    assert result.exit_code == 3
    assert "retain_raw_exports = true" in result.output


def test_cli_missing_database_is_not_created(tmp_path):
    cfg, db = _config(tmp_path)
    result = CliRunner().invoke(app, ["identity-report", "--config", str(cfg)])
    assert result.exit_code == 2
    assert not db.exists()


def test_cli_report_and_database_unchanged(tmp_path):
    cfg, db = _config(tmp_path)
    engine = database.make_engine(db)
    database.upgrade_db(engine)
    with database.make_session_factory(engine)() as s:
        import_records(s, EntityType.PROPOSALS, [rec("D-1", "DRAFT")], ORG,
                       retain_raw_exports=True)
        import_records(s, EntityType.PROPOSALS, [rec("P-1", "SUBMITTED", draft="D-1")], ORG,
                       retain_raw_exports=True)
        before = len(s.scalars(select(StagingRecord)).all())
    engine.dispose()
    before_bytes = db.read_bytes()
    result = CliRunner().invoke(app, ["identity-report", "--config", str(cfg)])
    assert result.exit_code == 0, result.output
    assert "draftId_matches_earlier_internalId: 1" in result.output
    assert before == 2
    assert db.read_bytes() == before_bytes
