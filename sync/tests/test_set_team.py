"""Self-service team membership (contract v1.6, plan D18 / step B11): the ``set_team`` operation,
the parity cases in contracts/fixtures/set_team_cases.json, and ``teams apply`` next to it."""
import json
import sqlite3
from pathlib import Path

import pytest
from test_ops_changesets import run_ingest, status_of, value
from test_teams import TEAMS, apply, lenv, members, review, set_op  # noqa: F401

from portal_sync.ops import changesets
from portal_sync.ops.build import build_snapshot
from portal_sync.ops.contract import validator
from portal_sync.ops.cycle import run_cycle
from portal_sync.ops.matching_hooks import MatchingHooks
from portal_sync.persistence import database

CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts" / "fixtures" / "set_team_cases.json")
    .read_text(encoding="utf-8"))


def team_op(key):
    return {"op": "set_team", "team_key": key}


def build_case_db(tmp_path):
    path = tmp_path / "case.sqlite3"
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    engine.dispose()
    con = sqlite3.connect(path)
    for n, e in enumerate(CASES["entities"]):
        con.execute(
            "INSERT INTO proposals (id, organisation_key, source_key, source_hash, "
            "normalizer_version, record_version, first_imported_at) "
            "VALUES (?, 'O', ?, 'h', 'n', 1, 't')", (e, f"k{n}"))
    for team, names in CASES["teams"].items():
        con.execute("INSERT INTO teams (key, label) VALUES (?, ?)", (team, team.upper()))
        for m in names:
            con.execute("INSERT INTO team_members VALUES (?, ?)", (team, m))
    for f in CASES["fields"]:
        con.execute(
            "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, "
            "owner, created_by, created_at, team_key) VALUES (?,?,?,?,?,0,'user','x','t',?)",
            (f["id"], f["entity_type"], f["key"], f["key"], f["type"], f.get("team")))
    con.commit()
    con.close()
    return path


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["name"] for c in CASES["cases"]])
def test_parity_case(tmp_path, case):
    schema = validator("changeset.schema.json")
    path = build_case_db(tmp_path)
    engine = database.make_engine(path)
    got = {}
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
    finally:
        engine.dispose()
    assert got == {(o["changeset_id"], o["op_index"]): o["status"]
                   for o in case["expect"]["ops"]}
    con = sqlite3.connect(path)
    assert sorted(con.execute("SELECT team_key, user FROM team_members").fetchall()) == sorted(
        tuple(m) for m in case["expect"]["members"])
    rows = con.execute(
        "SELECT entity_id, field_id, value, value_version FROM entity_field_values").fetchall()
    con.close()
    assert sorted(rows) == sorted((v["entity_id"], v["field_id"], v["value"], v["version"])
                                  for v in case["expect"]["values"])


# ------------------------------------------------------------------ on the fixture master ------
def test_join_then_edit_in_the_same_changeset_and_the_log(env):
    # carol is in team_b only; she joins team_a and edits its field in one changeset
    env.write_changeset(400, [team_op("team_a"), set_op(env, review(env), "done")], author="carol")
    run_ingest(env)
    status, results = status_of(env, 400)
    assert status == "applied" and [r["status"] for r in results] == ["applied", "applied"]
    assert value(env, "p1", review(env))[:3] == ("done", 2, "carol")
    assert env.db().execute(
        'SELECT team_key, "user" FROM team_members WHERE "user"=\'carol\'').fetchall() == [
        ("team_a", "carol")]
    log = env.db().execute(
        "SELECT op, author, at, old_value, new_value, detail_json, changeset_id FROM edit_log "
        "WHERE op='set_member_team'").fetchall()
    assert log == [("set_member_team", "carol", "2026-04-01T10:00:00Z", "team_b", "team_a",
                    json.dumps({"from": ["team_b"], "to": "team_a", "user": "carol"},
                               sort_keys=True), env.db().execute(
                        "SELECT changeset_id FROM edit_log WHERE op='set_member_team'"
                    ).fetchone()[0])]


def test_noop_writes_no_log_and_leave_works(env):
    env.write_changeset(401, [team_op("team_b"), team_op(None), team_op(None)], author="carol")
    run_ingest(env)
    assert [r["status"] for r in status_of(env, 401)[1]] == ["noop", "applied", "noop"]
    assert env.db().execute("SELECT COUNT(*) FROM edit_log WHERE op='set_member_team'"
                            ).fetchone() == (1,)
    assert env.db().execute('SELECT COUNT(*) FROM team_members WHERE "user"=\'carol\''
                            ).fetchone() == (0,)


def test_unknown_team_is_a_conflict_for_the_author(env):
    env.write_changeset(402, [team_op("team_z")], author="carol")
    run_ingest(env)
    status, results = status_of(env, 402)
    assert status == "conflict" and results[0]["reason"] == "unknown team 'team_z'"
    assert env.db().execute('SELECT team_key FROM team_members WHERE "user"=\'carol\''
                            ).fetchall() == [("team_b",)]


def test_operator_listed_name_with_a_space_is_the_same_member(env):
    con = sqlite3.connect(env.master)
    con.execute("INSERT INTO team_members VALUES ('team_a', 'Person 1')")
    con.commit()
    con.close()
    env.write_changeset(403, [team_op("team_b")], author="Person_1")
    run_ingest(env)
    assert env.db().execute(
        'SELECT team_key, "user" FROM team_members WHERE "user" LIKE \'Person%\'').fetchall() == [
        ("team_b", "Person_1")]


def test_snapshot_publishes_the_new_membership(env, tmp_path):
    env.write_changeset(404, [team_op("team_a")], author="carol")
    run_ingest(env)
    out = tmp_path / "snap.sqlite3"
    build_snapshot(env.master, out)
    con = sqlite3.connect(out)
    assert ("team_a", "carol") in con.execute("SELECT team_key, user FROM team_members").fetchall()
    # the authors of applied changesets are published too: the app lists them as known names
    assert ("carol",) in con.execute("SELECT author FROM applied_changesets").fetchall()
    con.close()


def test_schema_rejects_bad_set_team():
    schema = validator("changeset.schema.json")
    base = {"changeset_id": "01900000-0000-7000-8000-000000000001", "format_version": 1,
            "author": "x", "created_at": "2026-04-01T10:00:00Z", "app_version": "0.1.0",
            "base_snapshot_seq": 1}
    ok = [{"op": "set_team", "team_key": "team_a"}, {"op": "set_team", "team_key": None}]
    for op in ok:
        assert not list(schema.iter_errors({**base, "operations": [op]}))
    for bad in ({"op": "set_team"}, {"op": "set_team", "team_key": "Team A"},
                {"op": "set_team", "team_key": 3}, {"op": "set_team", "team_key": None, "x": 1}):
        assert list(schema.iter_errors({**base, "operations": [bad]})), bad


# ------------------------------------------------------------------ teams apply next to it ------
def test_teams_apply_does_not_undo_a_self_service_choice(lenv, tmp_path):  # noqa: F811
    apply(lenv, tmp_path, TEAMS)  # team_c: Person 1, Person 2
    lenv.write_changeset(410, [team_op("team_a")], author="Person_1")  # switches to team_a
    lenv.write_changeset(412, [team_op(None)], author="Person_2", created="2026-04-01T10:01:00Z")
    run_ingest(lenv)
    assert "Person_1" in members(lenv, "team_a") and members(lenv, "team_c") == []
    lines = apply(lenv, tmp_path, TEAMS)  # the operator's old file is applied again
    # a switch and a leave both stand: the file does not add them back, and says so
    for name in ("Person 1", "Person 2"):
        assert (f"team team_c: member '{name}' not added: they chose their team in the app "
                "(self-service); --remove-missing lets the file win") in lines
    assert members(lenv, "team_c") == [] and "Person_1" in members(lenv, "team_a")
    # a person without self-service history is still added by the file
    apply(lenv, tmp_path, TEAMS.replace('"Person 2"', '"Person 2", "Person 3"'))
    assert members(lenv, "team_c") == ["Person 3"]
    # the explicit way: the file wins
    apply(lenv, tmp_path, TEAMS, remove_missing=True)
    assert members(lenv, "team_c") == ["Person 1", "Person 2"]
    # a member who is in the team under another spelling is not added twice
    again = apply(lenv, tmp_path, TEAMS, remove_missing=True)
    assert not any("added" in line for line in again)


def test_remove_missing_is_the_explicit_way_to_follow_the_file(lenv, tmp_path):  # noqa: F811
    lenv.write_changeset(411, [team_op("team_a")], author="Person_9")
    run_ingest(lenv)
    only_c = '[[team]]\nkey = "team_a"\nlabel = "Team A"\nmembers = ["alice", "bob"]\n'
    lines = apply(lenv, tmp_path, only_c)
    assert any("member 'Person_9' is not in the file (kept" in line for line in lines)
    assert "Person_9" in members(lenv, "team_a")
    apply(lenv, tmp_path, only_c, remove_missing=True)
    assert "Person_9" not in members(lenv, "team_a")


# ------------------------------------------------------------------ guarded cycle ---------------
def published_members(env, who):
    snap = max(env.layout.snapshots.glob("*.sqlite3"))
    con = sqlite3.connect(snap)
    try:
        return sorted(con.execute(
            'SELECT team_key FROM team_members WHERE "user"=?', (who,)).fetchall())
    finally:
        con.close()


def test_cycle_with_join_switch_leave_passes_the_publish_guards(env):
    # carol is in team_b; one changeset joins team_a, switches back, leaves, joins team_a again
    env.write_changeset(420, [team_op("team_a"), team_op("team_b"), team_op(None),
                              team_op("team_a")], author="carol")
    report = run_cycle(env.cfg, hooks=MatchingHooks(), **env.kwargs())
    assert report.exit_code == 0, report.render()
    assert published_members(env, "carol") == [("team_a",)]
    # leaving and a later changeset: the removal is published (no guard treats it as lost data)
    env.write_changeset(421, [team_op(None)], author="carol", created="2026-04-01T11:00:00Z")
    report = run_cycle(env.cfg, hooks=MatchingHooks(), **env.kwargs())
    assert report.exit_code == 0, report.render()
    assert published_members(env, "carol") == []
    log = env.db().execute(
        "SELECT old_value, new_value FROM edit_log WHERE op='set_member_team' ORDER BY id"
    ).fetchall()
    assert log == [("team_b", "team_a"), ("team_a", "team_b"), ("team_b", None), (None, "team_a"),
                   ("team_a", None)]


def test_two_files_in_reverse_order_follow_created_at(env):
    # the join was written later in the folder listing but earlier in time: the edit after it passes
    env.write_changeset(430, [set_op(env, review(env), "done")], author="carol",
                        created="2026-04-01T10:05:00Z", name="a-first.json")
    env.write_changeset(431, [team_op("team_a")], author="carol",
                        created="2026-04-01T10:00:00Z", name="z-second.json")
    run_ingest(env)
    assert status_of(env, 430)[0] == "applied" and status_of(env, 431)[0] == "applied"
    assert value(env, "p1", review(env))[:3] == ("done", 2, "carol")
