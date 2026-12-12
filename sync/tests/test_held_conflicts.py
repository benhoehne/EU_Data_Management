"""Held conflicts (contract v1.5, plan D19 / step B10): ingest, migration 0011, operator commands,
snapshot, cycle report, and the parity cases in contracts/fixtures/set_value_cases.json."""
import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from ops_support import cs_id
from test_ops_changesets import pi, run_ingest, set_op, status_of, value
from typer.testing import CliRunner

from portal_sync import cli
from portal_sync.ops import changesets
from portal_sync.ops.build import build_snapshot
from portal_sync.ops.contract import validator
from portal_sync.ops.cycle import run_cycle
from portal_sync.ops.matching_hooks import MatchingHooks
from portal_sync.persistence import database

CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts" / "fixtures" / "set_value_cases.json")
    .read_text(encoding="utf-8"))


# ------------------------------------------------------------------ parity cases ---------------
def build_case_db(tmp_path, case):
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
    for team, members in CASES["teams"].items():
        con.execute("INSERT INTO teams (key, label) VALUES (?, ?)", (team, team.upper()))
        for m in members:
            con.execute("INSERT INTO team_members VALUES (?, ?)", (team, m))
    for f in CASES["fields"]:
        con.execute(
            "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, "
            "choices_json, owner, created_by, created_at, archived_at, team_key, owner_user) "
            "VALUES (?,?,?,?,?,0,?,'user','x','t',?,?,?)",
            (f["id"], f["entity_type"], f["key"], f["key"], f["type"],
             json.dumps(f["choices"]) if f.get("choices") else None,
             "t" if f.get("archived") else None, f.get("team"), f.get("owner_user")))
    for v in case["values"]:
        con.execute("INSERT INTO entity_field_values VALUES ('proposal', ?, ?, ?, ?, 'x', 't')",
                    (v["entity_id"], v["field_id"], v["value"], v["version"]))
    con.commit()
    con.close()
    return path


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["name"] for c in CASES["cases"]])
def test_parity_case(tmp_path, case):
    schema = validator("changeset.schema.json")
    path = build_case_db(tmp_path, case)
    engine = database.make_engine(path)
    got_ops = {}
    try:
        with database.make_session_factory(engine)() as session:
            docs = []
            for cs in case["changesets"]:
                doc = {"format_version": 1, "app_version": "0.1.0", "base_snapshot_seq": 1, **cs}
                assert not list(schema.iter_errors(doc)), cs["changeset_id"]
                docs.append(doc)
            # the ingest order of the contract: (created_at, changeset_id)
            for doc in sorted(docs, key=lambda d: (d["created_at"], d["changeset_id"])):
                _status, results = changesets.apply_changeset(session, doc, MatchingHooks())
                for r in results:
                    got_ops[(doc["changeset_id"], r["op_index"])] = r["status"]
            session.commit()
    finally:
        engine.dispose()
    want_ops = {(o["changeset_id"], o["op_index"]): o["status"] for o in case["expect"]["ops"]}
    assert got_ops == want_ops
    con = sqlite3.connect(path)
    rows = con.execute(
        "SELECT entity_id, field_id, value, value_version FROM entity_field_values").fetchall()
    con.close()
    want = [(v["entity_id"], v["field_id"], v["value"], v["version"])
            for v in case["expect"]["values"]]
    assert sorted(rows, key=repr) == sorted(want, key=repr)


# ------------------------------------------------------------------ ingest -----------------------
def hold_one(env):
    """alice's stale edit clashes with carol's applied one: one open hold (#1)."""
    env.write_changeset(201, [set_op(env, "p1", pi(env), 2, "Carol value")], author="carol")
    env.write_changeset(202, [set_op(env, "p1", pi(env), 2, "Alice value")], author="alice",
                        created="2026-04-01T10:05:00Z")
    run_ingest(env)


def test_clash_is_held_and_other_refusals_stay_conflicts(env):
    hold_one(env)
    assert value(env, "p1", pi(env))[:2] == ("Carol value", 3)
    status, results = status_of(env, 202)
    assert status == "partial" and results == [
        {"op_index": 0, "status": "held", "reason": results[0]["reason"]}]
    row = env.db().execute(
        "SELECT id, author, held_value, base_value_version, current_value, current_version, "
        "status, entity_id, field_id FROM held_operations").fetchall()
    assert row == [(1, "alice", "Alice value", 2, "Carol value", 3, "open", env.uid("p1"), pi(env))]
    reason = env.db().execute(
        "SELECT reason FROM applied_changesets WHERE changeset_id=?", (cs_id(202),)).fetchone()[0]
    assert reason == "1 held for the operator"
    # an invalid value stays a conflict for the author and creates no hold
    env.write_changeset(203, [set_op(env, "p1", env.uid("f:priority"), 1, "urgent")], author="alice")
    run_ingest(env)
    assert status_of(env, 203)[0] == "conflict"
    assert env.db().execute("SELECT COUNT(*) FROM held_operations").fetchone()[0] == 1


def test_changeset_with_held_and_applied_ops_is_partial_and_applies_the_rest(env):
    env.write_changeset(204, [set_op(env, "p1", pi(env), 1, "Stale"),
                              set_op(env, "p4", env.uid("f:notes"), 0, "fresh note")])
    run_ingest(env)
    status, results = status_of(env, 204)
    assert status == "partial" and [r["status"] for r in results] == ["held", "applied"]
    assert value(env, "p4", env.uid("f:notes"))[0] == "fresh note"


def test_reingesting_the_same_changeset_does_not_hold_twice(env):
    hold_one(env)
    env.write_changeset(202, [set_op(env, "p1", pi(env), 2, "Alice value")], author="alice",
                        created="2026-04-01T10:05:00Z", name="copy-PC2.json")
    run_ingest(env)
    assert env.db().execute("SELECT COUNT(*) FROM held_operations").fetchone()[0] == 1


# ------------------------------------------------------------------ migration 0011 ---------------
def test_migration_0011_on_a_copy_of_the_fixture_database(env, tmp_path):
    original = env.master.read_bytes()
    copy_path = tmp_path / "copy.sqlite3"
    shutil.copy2(env.master, copy_path)
    engine = database.make_engine(copy_path)
    command.downgrade(database._alembic_config(engine), "0010")
    engine.dispose()

    def snap():
        con = sqlite3.connect(copy_path)
        try:
            return (con.execute("SELECT * FROM entity_field_values ORDER BY 1,2,3").fetchall(),
                    con.execute("SELECT * FROM applied_changesets ORDER BY 1").fetchall(),
                    con.execute("SELECT version_num FROM alembic_version").fetchone(),
                    {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")})
        finally:
            con.close()

    values0, applied0, rev, tables = snap()
    assert rev == ("0010",) and "held_operations" not in tables
    engine = database.make_engine(copy_path)
    database.upgrade_db(engine)
    engine.dispose()
    values1, applied1, rev, tables = snap()
    assert rev == ("0013",) and "held_operations" in tables
    assert (values1, applied1) == (values0, applied0)
    con = sqlite3.connect(copy_path)
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert con.execute("SELECT COUNT(*) FROM held_operations").fetchone() == (0,)
    con.close()
    assert env.master.read_bytes() == original


# ------------------------------------------------------------------ operator commands ------------
@pytest.fixture
def cfg_file(env, monkeypatch):
    for target in ("portal_sync.ops.fields_apply.resolve_local_path",):
        monkeypatch.setattr(target, lambda p: env.tmp / str(p).replace("/", "_"))
    path = env.tmp / "cfg.toml"
    path.write_text(
        f'[portal]\norganisation_id = "SYNTH_ORG"\n[database]\npath = "{env.master.as_posix()}"\n'
        f'[shared]\nroot = "{Path(env.cfg.shared.root).as_posix()}"\n'
        f'signing_key = "{Path(env.cfg.shared.signing_key).as_posix()}"\n', encoding="utf-8")
    return str(path)


def conflicts(cfg_file, *args):
    return CliRunner().invoke(cli.app, ["conflicts", *args, "--config", cfg_file])


def test_list_shows_open_holds_and_all(env, cfg_file):
    hold_one(env)
    res = conflicts(cfg_file, "list")
    assert res.exit_code == 0, res.output
    assert "#1" in res.output and "'Alice value'" in res.output and "'Carol value'" in res.output
    assert "1 held operation(s) open" in res.output
    assert conflicts(cfg_file, "resolve", "1", "--keep", "current").exit_code == 0
    assert "0 held operation(s) open" in conflicts(cfg_file, "list").output
    res = conflicts(cfg_file, "list", "--all")
    assert "[resolved]" in res.output and "keep_current" in res.output


def test_resolve_keep_held_writes_the_held_value_with_a_new_version(env, cfg_file):
    hold_one(env)
    res = conflicts(cfg_file, "resolve", "1", "--keep", "held")
    assert res.exit_code == 0, res.output
    assert value(env, "p1", pi(env)) == ("Alice value", 4, "alice")  # held author is updated_by
    row = env.db().execute("SELECT status, decision, decided_by, resolved_value "
                           "FROM held_operations").fetchone()
    assert row == ("resolved", "keep_held", "operator", "Alice value")
    log = env.db().execute(
        "SELECT op, author, old_value, new_value, changeset_id FROM edit_log "
        "WHERE op='resolve_held'").fetchall()
    assert log == [("resolve_held", "operator", "Carol value", "Alice value", None)]


def test_resolve_keep_current_changes_no_value(env, cfg_file):
    hold_one(env)
    assert conflicts(cfg_file, "resolve", "1", "--keep", "current").exit_code == 0
    assert value(env, "p1", pi(env))[:2] == ("Carol value", 3)
    assert env.db().execute("SELECT decision FROM held_operations").fetchone() == ("keep_current",)


def test_resolve_with_value_and_clear_and_validation(env, cfg_file):
    hold_one(env)
    res = conflicts(cfg_file, "resolve", "1", "--value", "Operator value")
    assert res.exit_code == 0, res.output
    assert value(env, "p1", pi(env)) == ("Operator value", 4, "operator")
    # resolving twice is refused
    again = conflicts(cfg_file, "resolve", "1", "--keep", "current")
    assert again.exit_code == 3 and "already resolved" in again.output
    assert "Traceback" not in again.output
    # clear
    env.write_changeset(205, [set_op(env, "p1", pi(env), 3, "Late")], author="dave",
                        created="2026-04-01T11:00:00Z")
    run_ingest(env)
    assert conflicts(cfg_file, "resolve", "2", "--clear").exit_code == 0
    assert value(env, "p1", pi(env))[:2] == (None, 5)


def test_resolve_rejects_bad_input_and_writes_nothing(env, cfg_file):
    env.write_changeset(206, [set_op(env, "p1", env.uid("f:priority"), 0, "high")], author="carol")
    env.write_changeset(207, [set_op(env, "p1", env.uid("f:priority"), 0, "low")], author="dave",
                        created="2026-04-01T10:05:00Z")
    run_ingest(env)
    before = env.db().execute("SELECT * FROM entity_field_values ORDER BY 1,2,3").fetchall()
    for args in (["resolve", "1"], ["resolve", "1", "--keep", "maybe"],
                 ["resolve", "1", "--keep", "held", "--value", "x"],
                 ["resolve", "1", "--value", "urgent"],  # not a choice
                 ["resolve", "99", "--keep", "current"]):
        res = conflicts(cfg_file, *args)
        assert res.exit_code in (2, 3), (args, res.output)
        assert "Traceback" not in res.output
    assert env.db().execute("SELECT * FROM entity_field_values ORDER BY 1,2,3").fetchall() == before
    assert env.db().execute("SELECT status FROM held_operations").fetchone() == ("open",)
    # a valid typed choice works
    assert conflicts(cfg_file, "resolve", "1", "--value", "high").exit_code == 0


def test_resolve_dry_run_writes_nothing(env, cfg_file):
    hold_one(env)
    res = conflicts(cfg_file, "resolve", "1", "--keep", "held", "--dry-run")
    assert res.exit_code == 0 and "nothing was written" in res.output
    assert value(env, "p1", pi(env))[:2] == ("Carol value", 3)
    assert env.db().execute("SELECT status FROM held_operations").fetchone() == ("open",)


def test_number_value_is_typed(env, cfg_file):
    score = env.uid("f:score")
    env.db().close()
    con = sqlite3.connect(env.master)
    con.execute(
        "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, owner, "
        "created_by, created_at) VALUES (?, 'proposal', 'score', 'Score', 'number', 0, 'user', "
        "'x', 't')", (score,))
    con.commit()
    con.close()
    env.write_changeset(208, [set_op(env, "p1", score, 0, 1)], author="carol")
    env.write_changeset(209, [set_op(env, "p1", score, 0, 2)], author="dave",
                        created="2026-04-01T10:05:00Z")
    run_ingest(env)
    assert conflicts(cfg_file, "resolve", "1", "--value", "abc").exit_code == 3
    assert conflicts(cfg_file, "resolve", "1", "--value", "7.5").exit_code == 0
    assert value(env, "p1", score)[:2] == ("7.5", 2)


# ------------------------------------------------------------------ snapshot, cycle, status ------
def test_snapshot_publishes_held_operations(env, tmp_path):
    hold_one(env)
    out = tmp_path / "snap.sqlite3"
    build_snapshot(env.master, out)
    con = sqlite3.connect(out)
    rows = con.execute("SELECT id, author, status, held_value, current_value FROM held_operations"
                       ).fetchall()
    assert rows == [(1, "alice", "open", "Alice value", "Carol value")]
    con.close()


def test_cycle_report_says_how_many_are_held_and_publishes_resolution(env):
    env.write_changeset(210, [set_op(env, "p1", pi(env), 2, "Carol value")], author="carol")
    env.write_changeset(211, [set_op(env, "p1", pi(env), 2, "Alice value")], author="alice",
                        created="2026-04-01T10:05:00Z")
    report = run_cycle(env.cfg, hooks=MatchingHooks(), **env.kwargs())
    assert report.exit_code == 0
    assert "held: 1 open (run `portal-sync conflicts list`)" in report.render()
    snap = max(env.layout.snapshots.glob("*.sqlite3"))
    con = sqlite3.connect(snap)
    assert con.execute("SELECT status FROM held_operations").fetchone() == ("open",)
    con.close()
    # operator resolves, next cycle publishes the decision
    from portal_sync.ops.held import resolve_held
    engine = database.make_engine(env.master)
    with database.make_session_factory(engine)() as session:
        resolve_held(session, 1, keep="held")
        session.commit()
    engine.dispose()
    report = run_cycle(env.cfg, hooks=MatchingHooks(), **env.kwargs())
    assert "held:" not in report.render()
    snap = max(env.layout.snapshots.glob("*.sqlite3"))
    con = sqlite3.connect(snap)
    assert con.execute("SELECT status, decision FROM held_operations").fetchone() == (
        "resolved", "keep_held")
    assert con.execute(
        "SELECT value, value_version FROM entity_field_values WHERE entity_id=? AND field_id=?",
        (env.uid("p1"), pi(env))).fetchone() == ("Alice value", 4)
    con.close()
