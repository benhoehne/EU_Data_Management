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


# ------------------------------------------------------------------ on the fixture master ------
# fixture: alice/bob in team_a, carol in team_b, dave in none. p1 team_a (v1), p4 unassigned,
# j1 released (NULL, v2; inherits team_a from p1), j3 inherits team_b from p5.
import shutil

from alembic import command
from ops_support import cs_id
from test_ops_changesets import run_ingest, status_of
from test_ops_publish import cycle
from typer.testing import CliRunner

from portal_sync import cli
from portal_sync.ops.build import build_snapshot
from portal_sync.ops.guards import run_guards
from portal_sync.ops.recover import recover_from_snapshot
from portal_sync.services import merge


def assign_op(env, entity, record, team, base, etype="proposal"):
    return {"op": "assign_team", "entity_type": etype, "entity_id": env.uid(record),
            "team_key": team, "base_version": base}


def team_row(env, record, etype="proposal"):
    return env.db().execute(
        "SELECT team_key, version, updated_by, changeset_id FROM record_teams "
        "WHERE entity_type=? AND entity_id=?", (etype, env.uid(record))).fetchone()


def test_claim_is_logged_and_recorded_with_the_changeset(env):
    env.write_changeset(500, [assign_op(env, "p", "p4", "team_b", 0)], author="carol")
    run_ingest(env)
    assert status_of(env, 500)[0] == "applied"
    assert team_row(env, "p4") == ("team_b", 1, "carol", cs_id(500))
    log = env.db().execute(
        "SELECT op, author, entity_type, entity_id, field_id, old_value, new_value, changeset_id "
        "FROM edit_log WHERE op='assign_team'").fetchall()
    assert log == [("assign_team", "carol", "proposal", env.uid("p4"), None, None, "team_b",
                    cs_id(500))]


def test_a_member_of_another_team_may_reassign_but_a_user_in_no_team_is_refused(env):
    # B14a (2026-12-12): carol (team_b) moves team_a's p1 to team_b; dave (no team) is refused
    env.write_changeset(501, [assign_op(env, "p", "p1", "team_b", 1)], author="carol")
    env.write_changeset(504, [assign_op(env, "p", "p4", "team_a", 0)], author="dave")
    run_ingest(env)
    assert status_of(env, 501)[0] == "applied"
    assert team_row(env, "p1")[:2] == ("team_b", 2)
    status, results = status_of(env, 504)
    assert status == "conflict"
    assert results[0]["reason"] == record_teams.NO_TEAM_REASON
    assert team_row(env, "p4") is None
    assert env.db().execute("SELECT COUNT(*) FROM held_operations").fetchone() == (0,)


def hold_team(env):
    """alice (team_a) moves p1 to team_b; bob's release, made from the same version 1, is stale and
    differs: one open hold (#1)."""
    env.write_changeset(502, [assign_op(env, "p", "p1", "team_b", 1)], author="alice",
                        created="2026-04-01T10:00:00Z")
    env.write_changeset(503, [assign_op(env, "p", "p1", None, 1)], author="bob",
                        created="2026-04-01T10:05:00Z")
    run_ingest(env)


def test_stale_reassignment_by_a_member_is_held_with_the_marker(env):
    hold_team(env)
    assert status_of(env, 502)[0] == "applied" and team_row(env, "p1")[:2] == ("team_b", 2)
    # bob's release was made from the stale version 1 and differs: held for the operator
    status, results = status_of(env, 503)
    assert status == "partial" and results[0]["status"] == "held"
    row = env.db().execute(
        "SELECT id, author, entity_type, entity_id, field_id, held_value, base_value_version, "
        "current_value, current_version, status FROM held_operations").fetchall()
    assert row == [(1, "bob", "proposal", env.uid("p1"), "__team__", None, 1, "team_b", 2,
                    "open")]


@pytest.fixture
def cfg_file(env, monkeypatch):
    monkeypatch.setattr("portal_sync.ops.fields_apply.resolve_local_path",
                        lambda p: env.tmp / str(p).replace("/", "_"))
    path = env.tmp / "cfg.toml"
    path.write_text(
        f'[portal]\norganisation_id = "SYNTH_ORG"\n[database]\npath = "{env.master.as_posix()}"\n'
        f'[shared]\nroot = "{Path(env.cfg.shared.root).as_posix()}"\n'
        f'signing_key = "{Path(env.cfg.shared.signing_key).as_posix()}"\n', encoding="utf-8")
    return str(path)


def cli_run(cfg_file, *args):
    return CliRunner().invoke(cli.app, [*args, "--config", cfg_file])


def test_held_team_is_listed_and_resolved_with_conflicts_resolve(env, cfg_file):
    hold_team(env)
    res = cli_run(cfg_file, "conflicts", "list")
    assert res.exit_code == 0 and "field team" in res.output and "held (bob" in res.output
    assert cli_run(cfg_file, "conflicts", "resolve", "1", "--keep", "held",
                   "--dry-run").exit_code == 0
    assert team_row(env, "p1")[:2] == ("team_b", 2)  # dry run wrote nothing
    res = cli_run(cfg_file, "conflicts", "resolve", "1", "--keep", "held")
    assert res.exit_code == 0, res.output
    # released: the row stays, version +1, updated_by is the held author
    assert team_row(env, "p1") == (None, 3, "bob", None)
    assert env.db().execute(
        "SELECT status, decision, decided_by, resolved_value FROM held_operations").fetchone() == (
        "resolved", "keep_held", "operator", None)
    log = env.db().execute(
        "SELECT op, author, field_id, old_value, new_value, changeset_id FROM edit_log "
        "WHERE op='resolve_held'").fetchall()
    assert log == [("resolve_held", "operator", None, "team_b", None, None)]
    assert cli_run(cfg_file, "conflicts", "resolve", "1", "--keep", "current").exit_code == 3


def test_held_team_value_clear_current_and_unknown_team(env, cfg_file):
    hold_team(env)
    bad = cli_run(cfg_file, "conflicts", "resolve", "1", "--value", "team_z")
    assert bad.exit_code == 3 and "unknown team" in bad.output and "Traceback" not in bad.output
    assert team_row(env, "p1")[:2] == ("team_b", 2)
    assert cli_run(cfg_file, "conflicts", "resolve", "1", "--value", "team_a").exit_code == 0
    assert team_row(env, "p1") == ("team_a", 3, "operator", None)
    # keep current writes nothing
    env.write_changeset(504, [assign_op(env, "p", "p1", "team_b", 1)], author="alice",
                        created="2026-04-01T11:00:00Z")
    run_ingest(env)
    assert cli_run(cfg_file, "conflicts", "resolve", "2", "--keep", "current").exit_code == 0
    assert team_row(env, "p1")[:2] == ("team_a", 3)
    env.write_changeset(505, [assign_op(env, "p", "p1", "team_b", 1)], author="alice",
                        created="2026-04-01T12:00:00Z")
    run_ingest(env)
    assert cli_run(cfg_file, "conflicts", "resolve", "3", "--clear").exit_code == 0
    assert team_row(env, "p1")[:2] == (None, 4)


# ------------------------------------------------------------------ teams assign (operator) ----
def test_operator_assigns_releases_and_logs(env, cfg_file):
    res = cli_run(cfg_file, "teams", "assign", "proposal", "SYN-100004", "team_b")
    assert res.exit_code == 0, res.output
    assert team_row(env, "p4") == ("team_b", 1, "operator", None)
    # reassigning an assigned record: the operator may always
    assert cli_run(cfg_file, "teams", "assign", "proposal", env.uid("p1"), "team_b").exit_code == 0
    assert team_row(env, "p1")[:3] == ("team_b", 2, "operator")
    res = cli_run(cfg_file, "teams", "assign", "proposal", env.uid("p1"), "--none")
    assert res.exit_code == 0 and team_row(env, "p1")[:2] == (None, 3)
    log = env.db().execute(
        "SELECT author, old_value, new_value, changeset_id FROM edit_log WHERE op='assign_team' "
        "AND entity_id=?", (env.uid("p1"),)).fetchall()
    assert log == [("operator", "team_a", "team_b", None), ("operator", "team_b", None, None)]
    # the same value again changes nothing
    res = cli_run(cfg_file, "teams", "assign", "proposal", env.uid("p1"), "--none")
    assert res.exit_code == 0 and "nothing changed" in res.output and team_row(env, "p1")[1] == 3


def test_operator_assign_validates_and_dry_run_writes_nothing(env, cfg_file):
    before = env.db().execute("SELECT * FROM record_teams ORDER BY 1,2").fetchall()
    for args in (["proposal", env.uid("p4"), "team_z"], ["proposal", "nope", "team_a"],
                 ["proposal", env.uid("p4")], ["proposal", env.uid("p4"), "team_a", "--none"],
                 ["widget", env.uid("p4"), "team_a"]):
        res = cli_run(cfg_file, "teams", "assign", *args)
        assert res.exit_code in (2, 3), (args, res.output)
        assert "Traceback" not in res.output
    res = cli_run(cfg_file, "teams", "assign", "proposal", env.uid("p4"), "team_a", "--dry-run")
    assert res.exit_code == 0 and "nothing was written" in res.output
    assert env.db().execute("SELECT * FROM record_teams ORDER BY 1,2").fetchall() == before


def test_operator_assign_resolves_a_merged_record_and_a_released_project(env, cfg_file):
    # p3 is merged into p2 (fixture, p2 is team_a)
    res = cli_run(cfg_file, "teams", "assign", "proposal", env.uid("p3"), "team_b")
    assert res.exit_code == 0 and "merged into" in res.output
    assert team_row(env, "p2")[:2] == ("team_b", 2) and team_row(env, "p3")[:2] == ("team_a", 1)
    # j2 has its own team_b: releasing it falls back to p2 (team_b now); the output says so
    res = cli_run(cfg_file, "teams", "assign", "project", env.uid("j2"), "--none")
    assert res.exit_code == 0 and "inherits team_b" in res.output, res.output
    assert team_row(env, "j2", "project")[:2] == (None, 2)
    # a project that has no own team: nothing to release
    res = cli_run(cfg_file, "teams", "assign", "project", env.uid("j1"), "--none")
    assert res.exit_code == 0 and "nothing changed" in res.output


# ------------------------------------------------------------------ merges ----------------------
def _session(env):
    engine = database.make_engine(env.master)
    return engine, database.make_session_factory(engine)()


def test_merge_survivor_keeps_its_own_team_or_takes_the_absorbed_one_and_undo_restores(env):
    engine, session = _session(env)
    try:
        # survivor p4 has no team, absorbed p1 is team_a: p4 takes it (version 1)
        log = merge.apply_merge(session, "proposal", env.uid("p4"), env.uid("p1"), by="op")
        session.commit()
        assert team_row(env, "p4")[:3] == ("team_a", 1, "op")
        assert team_row(env, "p1")[:2] == ("team_a", 1)  # the absorbed row is untouched
        assert json.loads(log.detail_json)["team_filled"] == {
            "prev_team_key": None, "prev_version": 0, "new_version": 1}
        merge.undo_merge(session, log.id, by="op")
        session.commit()
        # restored as a NEW version: NULL at version 2
        assert team_row(env, "p4")[:2] == (None, 2)
        # survivor p5 (team_b) absorbs p2 (team_a): keeps team_b
        log = merge.apply_merge(session, "proposal", env.uid("p5"), env.uid("p2"), by="op")
        session.commit()
        assert team_row(env, "p5")[:2] == ("team_b", 1)
        assert json.loads(log.detail_json)["team_filled"] is None
    finally:
        session.close()
        engine.dispose()


def test_undo_keeps_a_later_change(env):
    engine, session = _session(env)
    try:
        log = merge.apply_merge(session, "proposal", env.uid("p4"), env.uid("p1"), by="op")
        session.commit()
        merge_id = log.id
    finally:
        session.close()
        engine.dispose()
    env.write_changeset(510, [assign_op(env, "p", "p4", "team_b", 1)], author="alice")
    run_ingest(env)
    assert team_row(env, "p4")[:2] == ("team_b", 2)
    engine, session = _session(env)
    try:
        merge.undo_merge(session, merge_id, by="op")
        session.commit()
    finally:
        session.close()
        engine.dispose()
    assert team_row(env, "p4")[:2] == ("team_b", 2)


def test_assignment_for_an_absorbed_record_is_logged_with_the_redirect(env):
    env.write_changeset(511, [assign_op(env, "p", "p3", "team_b", 1)], author="alice")
    run_ingest(env)
    assert status_of(env, 511)[1][0]["reason"] == f"redirected to {env.uid('p2')}"
    assert team_row(env, "p2")[:2] == ("team_b", 2)
    detail = env.db().execute(
        "SELECT detail_json FROM edit_log WHERE op='assign_team'").fetchone()[0]
    assert json.loads(detail) == {"redirected_from": env.uid("p3")}


# ------------------------------------------------------------------ snapshot, guard, recover ----
def test_snapshot_publishes_record_teams_and_old_readers_lose_nothing(env, tmp_path):
    out = tmp_path / "snap.sqlite3"
    build_snapshot(env.master, out)
    con = sqlite3.connect(out)
    assert con.execute("SELECT COUNT(*) FROM record_teams").fetchone()[0] == 9
    assert con.execute("PRAGMA user_version").fetchone() == (1,)
    con.close()


def test_guard_blocks_a_silent_change_of_an_assignment(env, tmp_path):
    prev = tmp_path / "prev.sqlite3"
    build_snapshot(env.master, prev)
    con = env.db()
    with con:
        con.execute("UPDATE record_teams SET team_key='team_b', version=version+1 "
                    "WHERE entity_id=?", (env.uid("p1"),))
    con.close()
    new = tmp_path / "new.sqlite3"
    build_snapshot(env.master, new)
    failed = [r for r in run_guards(new, prev, shrink_ratio=0.5, size_tolerance=0.9)
              if not r.ok]
    assert [r.name for r in failed] == ["1b team assignments"]
    # a logged change (operator command / changeset) passes
    con = env.db()
    with con:
        con.execute(
            "INSERT INTO edit_log (op, author, at, entity_type, entity_id) VALUES "
            "('assign_team','operator','t','proposal',?)", (env.uid("p1"),))
    con.close()
    build_snapshot(env.master, new)
    assert not [r for r in run_guards(new, prev, shrink_ratio=0.5, size_tolerance=0.9)
                if not r.ok]


def test_cycle_ingests_publishes_and_recover_restores_assignments(env):
    env.write_changeset(520, [assign_op(env, "p", "p4", "team_b", 0)], author="carol")
    assert cycle(env).exit_code == 0
    from portal_sync.ops.layout import read_current

    snapshot = env.layout.snapshot_path(read_current(env.layout, env.public).manifest["snapshot"])
    con = sqlite3.connect(snapshot)
    published = con.execute("SELECT entity_type, entity_id, team_key, version, updated_by "
                            "FROM record_teams ORDER BY 1, 2").fetchall()
    con.close()
    assert ("proposal", env.uid("p4"), "team_b", 1, "carol") in published
    con = env.db()
    before = con.execute("SELECT * FROM record_teams ORDER BY 1,2").fetchall()
    con.close()  # Windows cannot delete a file that is still open
    env.master.unlink()
    recover_from_snapshot(env.cfg, snapshot)
    con = env.db()
    after = con.execute("SELECT * FROM record_teams ORDER BY 1,2").fetchall()
    con.close()
    assert after == before


def test_migration_0013_up_and_down_on_a_copy(env, tmp_path):
    copy_path = tmp_path / "copy.sqlite3"
    shutil.copy2(env.master, copy_path)
    engine = database.make_engine(copy_path)
    command.downgrade(database._alembic_config(engine), "0012")
    engine.dispose()
    con = sqlite3.connect(copy_path)
    assert "record_teams" not in {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert con.execute("SELECT version_num FROM alembic_version").fetchone() == ("0012",)
    values = con.execute("SELECT * FROM entity_field_values ORDER BY 1,2,3").fetchall()
    con.close()
    engine = database.make_engine(copy_path)
    database.upgrade_db(engine)
    engine.dispose()
    con = sqlite3.connect(copy_path)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone() == ("0013",)
    assert con.execute("SELECT COUNT(*) FROM record_teams").fetchone() == (0,)
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert con.execute("SELECT * FROM entity_field_values ORDER BY 1,2,3").fetchall() == values
    con.close()
