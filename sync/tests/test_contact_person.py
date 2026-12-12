"""Contact person of a proposal (contract v1.7, step B13-backend): mapping, backfill, migration 0012."""
from __future__ import annotations

import sqlite3

import pytest
from alembic import command
from sqlalchemy import text

from portal_sync.domain.entities import EntityType
from portal_sync.domain.fields import build_contact_values, build_partner_values
from portal_sync.persistence import database
from portal_sync.persistence.models import Proposal, ProposalPartner
from portal_sync.services import explore
from portal_sync.services.importer import import_records
from portal_sync.services.rebuild import rebuild_partners

ORG = "TEST_ORG"
TZ = "Europe/Brussels"


def partner(pic, contact="absent", role="COORDINATOR"):
    entry = {"organisation": {"pic": pic, "legalName": "Synthetic Univ"}, "partnerRole": role}
    if contact != "absent":
        entry["contactInfo"] = contact
    return entry


def proposal(internal_id, partners, submission=None):
    return {"internalId": internal_id, "number": internal_id, "acronym": internal_id,
            "title": f"Title {internal_id}", "submissionDate": submission,
            "proposalPartnerList": partners}


# ------------------------------------------------------------------ mapping -------------------
@pytest.mark.parametrize("info, expected", [
    ({"email": " a@example.org ", "firstName": " Ada ", "lastName": "Example ",
      "contactRole": "Participant Representative", "isCoordinatorContactRole": False,
      "ecasId": "x"},
     ("a@example.org", "Ada Example", "Participant Representative")),
    ({"email": "", "firstName": "Ada", "lastName": None, "contactRole": "  "},
     (None, "Ada", None)),
    ({"email": None, "firstName": None, "lastName": "Example", "contactRole": None},
     (None, "Example", None)),
    ({"firstName": " ", "lastName": ""}, (None, None, None)),
    (None, (None, None, None)),
    ("not an object", (None, None, None)),
    ({"email": {"nested": 1}, "firstName": ["x"]}, (None, None, None)),
])
def test_contact_values(info, expected):
    got = build_contact_values({"contactInfo": info})
    assert (got["contact_email"], got["contact_name"], got["contact_role"]) == expected


def test_missing_contact_info_is_null_and_projects_get_no_contact_keys():
    values = build_partner_values({"proposalPartnerList": [partner("P")]}, "proposals")
    assert values[0]["contact_email"] is None
    projects = build_partner_values({"partners": [partner("P", {"email": "x@example.org"})]},
                                    "projects")
    assert "contact_email" not in projects[0]  # project_partners has no contact columns


# ------------------------------------------------------------------ import + rebuild ----------
def contact(email, first, last, role="Scientific Representative"):
    return {"email": email, "firstName": first, "lastName": last, "contactRole": role}


def test_import_stores_the_contact_and_rebuild_backfills_it(session):
    record = proposal("P1", [partner(ORG, contact("p1@example.org", "Ada", "Example")),
                             partner("OTHER", contact("o@example.org", "Oto", "Other"))])
    import_records(session, EntityType.PROPOSALS, [record], ORG, retain_raw_exports=True)
    rows = {p.source_key: p for p in session.query(ProposalPartner)}
    assert rows[ORG].contact_name == "Ada Example" and rows[ORG].contact_email == "p1@example.org"
    # simulate rows imported before migration 0012: the columns are empty, the payload is kept
    session.query(ProposalPartner).update(
        {"contact_email": None, "contact_name": None, "contact_role": None})
    session.commit()
    # a re-import reports the record as unchanged and does not touch the partner rows
    outcome = import_records(session, EntityType.PROPOSALS, [record], ORG, retain_raw_exports=True)
    assert outcome.unchanged == 1
    assert session.query(ProposalPartner).filter(ProposalPartner.contact_email.isnot(None)).count() == 0
    version = session.query(Proposal).one().record_version
    result = rebuild_partners(session, ORG, retain_raw_exports=True)
    assert result[0].rebuilt == 1
    rows = {p.source_key: p for p in session.query(ProposalPartner)}
    assert (rows[ORG].contact_email, rows[ORG].contact_role) == (
        "p1@example.org", "Scientific Representative")
    assert rows["OTHER"].contact_name == "Oto Other"
    assert session.query(Proposal).one().record_version == version  # derived data only


def test_rebuild_without_retained_payload_leaves_the_columns_null(session):
    import_records(session, EntityType.PROPOSALS,
                   [proposal("P1", [partner(ORG, contact("p1@example.org", "Ada", "Example"))])], ORG)
    session.query(ProposalPartner).update({"contact_email": None})
    session.commit()
    result = rebuild_partners(session, ORG)
    assert result[0].rebuilt == 0 and result[0].skipped_no_payload == 1
    assert session.query(ProposalPartner).one().contact_email is None


# ------------------------------------------------------------------ explore rule --------------
def link(session, proposal_row, project_row):
    session.execute(text(
        "INSERT INTO proposal_project_links (id, proposal_id, project_id) VALUES (:i, :a, :b)"),
        {"i": f"{proposal_row.internal_id}-{project_row.internal_id}", "a": proposal_row.id,
         "b": project_row.id})


def project_contacts(session):
    ctx = explore.make_context(session, EntityType.PROJECTS, ORG, TZ)
    query = explore.parse_query(
        EntityType.PROJECTS, [("columns", "acronym,contact_email,contact_role")])
    page = explore.run_query(session, query, ctx)
    return {r["acronym"]: (r["contact_email"], r["contact_role"]) for r in page.rows}


def test_project_picks_latest_submission_then_lowest_id_and_skips_merged(session):
    old = proposal("OLD", [partner(ORG, contact("old@example.org", "O", "Ld"))], submission=1000)
    new = proposal("NEW", [partner(ORG, contact("new@example.org", "N", "Ew"))], submission=2000)
    nodate = proposal("NODATE", [partner(ORG, contact("nodate@example.org", "N", "D"))])
    tie_a = proposal("TIEA", [partner(ORG, contact("tie-a@example.org", "T", "A"))], submission=3000)
    tie_b = proposal("TIEB", [partner(ORG, contact("tie-b@example.org", "T", "B"))], submission=3000)
    absorbed = proposal("GONE", [partner(ORG, contact("gone@example.org", "G", "One"))],
                        submission=9000)
    import_records(session, EntityType.PROPOSALS, [old, new, nodate, tie_a, tie_b, absorbed], ORG)
    import_records(session, EntityType.PROJECTS, [
        {"internalId": n, "number": n, "acronym": n, "title": n}
        for n in ("J_TWO", "J_NODATE", "J_TIE", "J_MERGED", "J_NONE")], ORG)
    p = {r.internal_id: r for r in session.query(Proposal)}
    from portal_sync.persistence.models import Project
    j = {r.internal_id: r for r in session.query(Project)}
    p["GONE"].merged_into = p["NEW"].id
    for a, b in (("OLD", "J_TWO"), ("NEW", "J_TWO"), ("OLD", "J_NODATE"), ("NODATE", "J_NODATE"),
                 ("TIEA", "J_TIE"), ("TIEB", "J_TIE"), ("GONE", "J_MERGED")):
        link(session, p[a], j[b])
    session.commit()
    got = project_contacts(session)
    assert got["J_TWO"][0] == "new@example.org"  # latest submission
    assert got["J_NODATE"][0] == "old@example.org"  # a missing date sorts last
    expected_tie = "tie-a@example.org" if p["TIEA"].id < p["TIEB"].id else "tie-b@example.org"
    assert got["J_TIE"][0] == expected_tie  # same date: lowest proposal id
    assert got["J_MERGED"] == (None, None)  # absorbed proposals are ignored
    assert got["J_NONE"] == (None, None)  # unlinked


# ------------------------------------------------------------------ migration 0012 ------------
def test_migration_0012_up_and_down_on_a_scratch_database(tmp_path):
    path = tmp_path / "scratch.sqlite3"
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    with engine.begin() as con:
        con.execute(text(
            "INSERT INTO proposals (id, organisation_key, source_key, source_hash, normalizer_version,"
            " record_version, first_imported_at) VALUES ('x', 'O', 'K', 'h', 'v', 1, 't')"))
        con.execute(text(
            "INSERT INTO proposal_partners (id, proposal_id, source_key, role, contact_email)"
            " VALUES ('a', 'x', 'PIC', 'COORDINATOR', 'a@example.org')"))
    command.downgrade(database._alembic_config(engine), "0011")
    engine.dispose()
    con = sqlite3.connect(path)
    cols = {r[1] for r in con.execute("PRAGMA table_info(proposal_partners)")}
    assert not cols & {"contact_email", "contact_name", "contact_role"}
    assert con.execute("SELECT id, role FROM proposal_partners").fetchall() == [("a", "COORDINATOR")]
    con.close()
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    engine.dispose()
    con = sqlite3.connect(path)
    cols = {r[1] for r in con.execute("PRAGMA table_info(proposal_partners)")}
    assert {"contact_email", "contact_name", "contact_role"} <= cols
    assert con.execute(
        "SELECT role, contact_email, contact_name FROM proposal_partners").fetchall() == [
        ("COORDINATOR", None, None)]  # existing rows stay NULL; nothing else changed
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    con.close()
