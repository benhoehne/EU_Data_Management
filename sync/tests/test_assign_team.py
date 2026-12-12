"""Team of a record (contract v1.8, plan B14): the ``assign_team`` operation against the shared
parity cases in contracts/fixtures/assign_team_cases.json, held assignments and the operator
decision, merges and undo, the published table and recovery."""
import json
import sqlite3
from pathlib import Path

import pytest

from portal_sync.ops import changesets
from portal_sync.ops.contract import validator
from portal_sync.ops.matching_hooks import MatchingHooks
from portal_sync.persistence import database
from portal_sync.services import record_teams

CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts" / "fixtures" / "assign_team_cases.json")
    .read_text(encoding="utf-8"))


def build_case_db(tmp_path, initial=()):
    path = tmp_path / "case.sqlite3"
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    engine.dispose()
    con = sqlite3.connect(path)
    for n, p in enumerate(CASES["proposals"]):
        con.execute(
            "INSERT INTO proposals (id, organisation_key, source_key, source_hash, "
            "normalizer_version, record_version, first_imported_at, submission_date, merged_into) "
            "VALUES (?, 'O', ?, 'h', 'n', 1, 't', ?, ?)",
            (p["id"], f"k{n}", p["submission_date"], p.get("merged_into")))
    for n, j in enumerate(CASES["projects"]):
        con.execute(
            "INSERT INTO projects (id, organisation_key, source_key, source_hash, "
            "normalizer_version, record_version, first_imported_at, merged_into) "
            "VALUES (?, 'O', ?, 'h', 'n', 1, 't', ?)", (j["id"], f"j{n}", j.get("merged_into")))
    for n, (proposal, project) in enumerate(CASES["links"]):
        con.execute(
            "INSERT INTO proposal_project_links (id, proposal_id, project_id) VALUES (?,?,?)",
            (f"l{n}", proposal, project))
    for team, names in CASES["teams"].items():
        con.execute("INSERT INTO teams (key, label) VALUES (?, ?)", (team, team.upper()))
        for m in names:
            con.execute("INSERT INTO team_members VALUES (?, ?)", (team, m))
    for r in initial:
        con.execute(
            "INSERT INTO record_teams (entity_type, entity_id, team_key, version, updated_by, "
            "updated_at) VALUES (?,?,?,?, 'x', 't')",
            (r["entity_type"], r["entity_id"], r["team_key"], r["version"]))
    con.commit()
    con.close()
    return path


def rows_of(path):
    con = sqlite3.connect(path)
    try:
        return con.execute(
            "SELECT entity_type, entity_id, team_key, version FROM record_teams "
            "ORDER BY entity_type, entity_id").fetchall()
    finally:
        con.close()


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["name"] for c in CASES["cases"]])
def test_parity_case(tmp_path, case):
    schema = validator("changeset.schema.json")
    path = build_case_db(tmp_path, case.get("initial", ()))
    engine = database.make_engine(path)
    got, effective = {}, []
    try:
        with database.make_session_factory(engine)() as session:
            docs = []
            for cs in case["changesets"]:
                doc = {"format_version": 1, "app_version": "0.1.0", "base_snapshot_seq": 1, **cs}
                assert not list(schema.iter_errors(doc)), cs["changeset_id"]
                docs.append(doc)
            for doc in sorted(docs, key=lambda d: (d["created_at"], d["changeset_id"])):
                _status, results = changesets.apply_changeset(session, doc, MatchingHooks())
                for r in results:
                    got[(doc["changeset_id"], r["op_index"])] = r["status"]
            session.commit()
            for e in case["expect"].get("effective", []):
                eff = record_teams.effective_team(session, e["entity_type"], e["entity_id"])
                effective.append((e["entity_type"], e["entity_id"], eff.team_key, eff.inherited))
    finally:
        engine.dispose()
    assert got == {(o["changeset_id"], o["op_index"]): o["status"] for o in case["expect"]["ops"]}
    want_rows = sorted((r["entity_type"], r["entity_id"], r["team_key"], r["version"])
                       for r in case["expect"]["rows"])
    assert rows_of(path) == want_rows
    assert effective == [(e["entity_type"], e["entity_id"], e["team_key"], e["inherited"])
                         for e in case["expect"].get("effective", [])]
