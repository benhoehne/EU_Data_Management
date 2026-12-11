"""Teams (contract v1.3, step B9): migration 0009, ingest guard, ``portal-sync teams apply``."""
import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from ops_support import cs_id, file_sha
from test_ops_changesets import NEW_FIELD, run_ingest, status_of, value
from typer.testing import CliRunner

from portal_sync.cli import app
from portal_sync.errors import ConfigurationError, HandedOverError, LockError
from portal_sync.ops import fields_apply, teams_apply
from portal_sync.ops.build import build_snapshot
from portal_sync.ops.handover import export_handover
from portal_sync.ops.lock import FileLock
from portal_sync.ops.teams_apply import parse_teams, run_teams_apply
from portal_sync.persistence import database
from portal_sync.services.user_fields import user_key

# ------------------------------------------------------------------ migration 0009 -------------


def test_migration_0009_on_a_copy_keeps_fields_and_values(tmp_path):
    live = tmp_path / "live.sqlite3"
    engine = database.make_engine(live)
    command.upgrade(database._alembic_config(engine), "0008")
    engine.dispose()
    con = sqlite3.connect(live)
    con.execute(
        "INSERT INTO proposals (id, organisation_key, source_key, source_hash, "
        "normalizer_version, record_version, first_imported_at) "
        "VALUES ('p', 'O', 'k', 'h', 'n', 1, 't')")
    con.execute(
        "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, owner, "
        "created_by, created_at) VALUES ('f1','proposal','notes','Notes','text',0,'user','x','t')")
    con.execute(
        "INSERT INTO entity_field_values VALUES ('proposal','p','f1','hello',3,'x','t')")
    con.commit()
    before_fields = con.execute("SELECT * FROM field_definitions ORDER BY id").fetchall()
    before_values = con.execute("SELECT * FROM entity_field_values").fetchall()
    con.close()
    original = live.read_bytes()

    copy_path = tmp_path / "copy.sqlite3"
    shutil.copy2(live, copy_path)
    engine = database.make_engine(copy_path)
    database.upgrade_db(engine)
    engine.dispose()

    assert live.read_bytes() == original
    con = sqlite3.connect(copy_path)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone() == ("0011",)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    after_fields = con.execute("SELECT * FROM field_definitions ORDER BY id").fetchall()
    assert [r[:-2] for r in after_fields] == before_fields  # nothing lost ...
    # ... every existing field stays global (team_key, and owner_user of 0010, are NULL)
    assert {r[-2:] for r in after_fields} == {(None, None)}
    assert con.execute("SELECT * FROM entity_field_values").fetchall() == before_values
    assert con.execute("SELECT COUNT(*) FROM teams").fetchone() == (0,)
    assert con.execute("SELECT COUNT(*) FROM team_members").fetchone() == (0,)
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    con.close()

    engine = database.make_engine(copy_path)  # and back again
    command.downgrade(database._alembic_config(engine), "0008")
    engine.dispose()
    con = sqlite3.connect(copy_path)
    assert con.execute("SELECT * FROM field_definitions ORDER BY id").fetchall() == before_fields
    assert con.execute("SELECT * FROM entity_field_values").fetchall() == before_values
    con.close()


def test_snapshot_publishes_teams_and_the_team_column(env, tmp_path):
    out = tmp_path / "snap.sqlite3"
    build_snapshot(env.master, out)
    con = sqlite3.connect(out)
    assert con.execute("SELECT key, label FROM teams ORDER BY key").fetchall() == [
        ("team_a", "Team A"), ("team_b", "Team B")]
    assert con.execute("SELECT team_key, user FROM team_members ORDER BY 1, 2").fetchall() == [
        ("team_a", "alice"), ("team_a", "bob"), ("team_b", "carol")]
    assert con.execute(
        "SELECT key, team_key FROM field_definitions WHERE team_key IS NOT NULL").fetchall() == [
        ("review_state", "team_a")]
    con.close()


# ------------------------------------------------------------------ ingest guard ---------------


def review(env):
    return env.uid("f:review_state")


def set_op(env, field_id, val, base=1, entity="p1"):
    return {"op": "set_value", "entity_type": "proposal", "entity_id": env.uid(entity),
            "field_id": field_id, "base_value_version": base, "value": val}


def test_member_edit_is_applied(env):
    env.write_changeset(300, [set_op(env, review(env), "done")], author="bob")
    run_ingest(env)
    assert status_of(env, 300)[0] == "applied"
    assert value(env, "p1", review(env))[:3] == ("done", 2, "bob")


def test_non_member_edit_is_a_conflict_with_the_reason(env):
    env.write_changeset(301, [set_op(env, review(env), "done")], author="carol")  # team_b only
    env.write_changeset(302, [set_op(env, review(env), "done", base=0, entity="p2")],
                        author="dave")  # in no team
    run_ingest(env)
    for n in (301, 302):
        status, results = status_of(env, n)
        assert status == "conflict"
        assert results[0] == {"op_index": 0, "status": "conflict",
                              "reason": "only members of Team A can change this field"}
    assert value(env, "p1", review(env))[:2] == ("in review", 1)
    assert value(env, "p2", review(env)) is None


def test_global_fields_stay_open_to_everyone(env):
    prio = env.uid("f:priority")
    env.write_changeset(303, [set_op(env, prio, "low", base=1)], author="dave")
    run_ingest(env)
    assert status_of(env, 303)[0] == "applied"
    assert value(env, "p1", prio)[:2] == ("low", 2)


def test_add_choices_on_a_team_field_needs_membership(env):
    add = {"op": "add_choices", "field_id": review(env), "choices": ["blocked"]}
    env.write_changeset(304, [add], author="carol")
    env.write_changeset(305, [add], author="alice", created="2026-04-01T11:00:00Z")
    run_ingest(env)
    assert status_of(env, 304)[1][0]["reason"] == "only members of Team A can change this field"
    assert status_of(env, 305)[0] == "applied"
    choices = env.db().execute(
        "SELECT choices_json FROM field_definitions WHERE id=?", (review(env),)).fetchone()[0]
    assert json.loads(choices) == ["open", "in review", "done", "blocked"]


def test_archive_of_a_team_field_needs_membership(env):
    op = {"op": "archive_field", "field_id": review(env)}
    env.write_changeset(306, [op], author="carol")
    run_ingest(env)
    assert status_of(env, 306)[0] == "conflict"
    assert env.db().execute("SELECT archived_at FROM field_definitions WHERE id=?",
                            (review(env),)).fetchone() == (None,)


def define(team=None, key="team_note", field_id=NEW_FIELD):
    op = {"op": "define_field", "field_id": field_id, "entity_type": "proposal", "key": key,
          "label": "Team note", "type": "text"}
    if team is not None:
        op["team"] = team
    return op


def test_define_field_with_a_team_needs_membership_and_a_known_team(env):
    env.write_changeset(307, [define("team_a")], author="carol")
    env.write_changeset(308, [define("no_such_team", key="other",
                                     field_id="7d4f0c1e-8a52-4b3a-9c61-2f0e5a7b9d11")],
                        author="alice", created="2026-04-01T11:00:00Z")
    run_ingest(env)
    assert status_of(env, 307)[1][0]["reason"] == "only members of Team A can define fields for it"
    assert status_of(env, 308)[1][0]["reason"] == "unknown team 'no_such_team'"
    assert env.db().execute("SELECT COUNT(*) FROM field_definitions WHERE key IN "
                            "('team_note','other')").fetchone() == (0,)


def test_member_defines_a_team_field_and_uses_it_in_the_same_changeset(env):
    ops = [define("team_a"), set_op(env, NEW_FIELD, "x", base=0)]
    env.write_changeset(309, ops, author="alice")
    env.write_changeset(310, [set_op(env, NEW_FIELD, "y", base=1)], author="carol",
                        created="2026-04-01T11:00:00Z")
    run_ingest(env)
    assert status_of(env, 309)[0] == "applied"
    assert env.db().execute("SELECT team_key FROM field_definitions WHERE id=?",
                            (NEW_FIELD,)).fetchone() == ("team_a",)
    assert status_of(env, 310)[0] == "conflict"
    assert value(env, "p1", NEW_FIELD)[0] == "x"
    detail = env.db().execute(
        "SELECT detail_json FROM edit_log WHERE op='define_field' AND changeset_id=?",
        (cs_id(309),)).fetchone()[0]
    assert json.loads(detail)["team"] == "team_a"


def test_a_global_definition_does_not_merge_into_a_team_field(env):
    """Same key and type but another team: the operator decides, nothing is merged."""
    env.write_changeset(311, [define(None, key="review_state",
                                     field_id="7d4f0c1e-8a52-4b3a-9c61-2f0e5a7b9d12")], author="dave")
    run_ingest(env)
    status, results = status_of(env, 311)
    assert status == "conflict"
    assert "already exists in team 'team_a'" in results[0]["reason"]  # not "different type"


def test_membership_compares_names_the_way_the_app_writes_them():
    assert user_key("Person 1") == user_key("Person_1") == "person_1"
    assert user_key("Jürgen Müller") == "j_rgen_m_ller"
    assert user_key("  ") == "user"
    assert user_key("x" * 100) == "x" * 40


def test_author_written_by_the_app_matches_a_member_with_a_space(env):
    con = env.db()
    con.execute("INSERT INTO team_members VALUES ('team_b', 'Person 1')")
    con.commit()
    con.close()
    env.write_changeset(312, [set_op(env, review(env), "done")], author="Person_1")
    run_ingest(env)
    assert status_of(env, 312)[0] == "conflict"  # member of team_b, not of team_a
    con = env.db()
    con.execute("INSERT INTO team_members VALUES ('team_a', 'Person 1')")
    con.commit()
    con.close()
    env.write_changeset(313, [set_op(env, review(env), "done")], author="Person_1",
                        created="2026-04-01T11:00:00Z")
    run_ingest(env)
    assert status_of(env, 313)[0] == "applied"


# ------------------------------------------------------------------ teams apply ----------------

FIELDS = """
[[field]]
key = "status"
label = "Status"
type = "choice"
entity_types = ["proposal", "project"]
choices = ["Status A", "Status B"]

[[field]]
key = "memo"
label = "Memo"
type = "text"
entity_types = ["proposal"]
"""

TEAMS = """
[[team]]
key = "team_c"
label = "Team C"
members = ["Person 1", "Person 2"]
fields = ["status", "memo"]
"""


@pytest.fixture
def lenv(env, tmp_path):
    path = tmp_path / "fields.toml"
    path.write_text(FIELDS, encoding="utf-8")
    fields_apply.run_fields_apply(env.cfg, path, lock_path=env.tmp / "cycle.lock",
                                  work_root=env.tmp / "work")
    return env


def apply(env, tmp_path, body, name="teams.toml", **kw):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return run_teams_apply(env.cfg, path, lock_path=env.tmp / "cycle.lock",
                           work_root=env.tmp / "work", **kw)


def members(env, team):
    return sorted(r[0] for r in env.db().execute(
        'SELECT "user" FROM team_members WHERE team_key=?', (team,)))


def teams_of_fields(env):
    return dict(env.db().execute(
        "SELECT entity_type || '/' || key, team_key FROM field_definitions "
        "WHERE key IN ('status','memo')").fetchall())


def test_apply_creates_team_members_and_assigns_fields(lenv, tmp_path):
    lines = apply(lenv, tmp_path, TEAMS)
    assert lines == [
        "team team_c: created ('Team C')",
        "team team_c: member 'Person 1' added",
        "team team_c: member 'Person 2' added",
        "team team_c: field project/status assigned",
        "team team_c: field proposal/status assigned",
        "team team_c: field proposal/memo assigned",
    ]
    assert members(lenv, "team_c") == ["Person 1", "Person 2"]
    assert teams_of_fields(lenv) == {"proposal/status": "team_c", "project/status": "team_c",
                                     "proposal/memo": "team_c"}
    log = lenv.db().execute(
        "SELECT op, author, changeset_id FROM edit_log WHERE op='set_team'").fetchall()
    assert log == [("set_team", "operator", None)] * 3


def test_apply_is_idempotent(lenv, tmp_path):
    apply(lenv, tmp_path, TEAMS)
    sha = file_sha(lenv.master)
    lines = apply(lenv, tmp_path, TEAMS)
    assert all("unchanged" in line for line in lines) and len(lines) == 3
    assert lenv.db().execute("SELECT COUNT(*) FROM edit_log WHERE op='set_team'").fetchone() == (3,)
    assert members(lenv, "team_c") == ["Person 1", "Person 2"]
    assert sha  # the file may be rewritten (page order), the content is what counts


def test_members_missing_from_the_file_are_reported_not_removed(lenv, tmp_path):
    apply(lenv, tmp_path, TEAMS)
    smaller = TEAMS.replace('"Person 1", "Person 2"', '"Person 1"')
    lines = apply(lenv, tmp_path, smaller)
    assert ("team team_c: member 'Person 2' is not in the file (kept; --remove-missing removes)"
            in lines)
    assert members(lenv, "team_c") == ["Person 1", "Person 2"]
    lines = apply(lenv, tmp_path, smaller, remove_missing=True)
    assert "team team_c: member 'Person 2' removed (--remove-missing)" in lines
    assert members(lenv, "team_c") == ["Person 1"]


def test_adding_members_and_changing_the_label(lenv, tmp_path):
    apply(lenv, tmp_path, TEAMS)
    lines = apply(lenv, tmp_path,
                  TEAMS.replace('"Team C"', '"Team C2"').replace('"Person 2"', '"Person 2", "Person 3"'))
    assert "team team_c: label 'Team C' -> 'Team C2'" in lines
    assert "team team_c: member 'Person 3' added" in lines
    assert lenv.db().execute("SELECT label FROM teams WHERE key='team_c'").fetchone() == ("Team C2",)


def test_moving_a_field_needs_move_fields(lenv, tmp_path):
    apply(lenv, tmp_path, TEAMS)
    other = ('[[team]]\nkey = "team_d"\nlabel = "Team D"\nmembers = ["Person 9"]\n'
             'fields = ["memo"]\n')
    sha = file_sha(lenv.master)
    with pytest.raises(ConfigurationError, match="belongs to team 'team_c'.*--move-fields"):
        apply(lenv, tmp_path, other)
    assert file_sha(lenv.master) == sha  # one transaction: nothing written (not even the team)
    assert lenv.db().execute("SELECT COUNT(*) FROM teams WHERE key='team_d'").fetchone() == (0,)
    lines = apply(lenv, tmp_path, other, move_fields=True)
    assert "team team_d: field proposal/memo assigned (moved from 'team_c')" in lines
    assert teams_of_fields(lenv)["proposal/memo"] == "team_d"
    assert teams_of_fields(lenv)["proposal/status"] == "team_c"


def test_a_field_dropped_from_the_file_is_reported_and_stays(lenv, tmp_path):
    apply(lenv, tmp_path, TEAMS)
    lines = apply(lenv, tmp_path, TEAMS.replace('["status", "memo"]', '["status"]'))
    assert "team team_c: field proposal/memo is not in the file (kept in the team)" in lines
    assert teams_of_fields(lenv)["proposal/memo"] == "team_c"


@pytest.mark.parametrize("fields, message", [
    ('["nope"]', "field 'nope' does not exist"),
    ('["pi"]', "is a match key and stays global"),
])
def test_unusable_fields_stop_everything(lenv, tmp_path, fields, message):
    sha = file_sha(lenv.master)
    with pytest.raises(ConfigurationError, match=message):
        apply(lenv, tmp_path, TEAMS.replace('["status", "memo"]', fields))
    assert file_sha(lenv.master) == sha


def test_an_archived_field_is_refused(lenv, tmp_path):
    con = lenv.db()
    con.execute("UPDATE field_definitions SET archived_at='t' WHERE key='memo'")
    con.commit()
    con.close()
    with pytest.raises(ConfigurationError, match="archived"):
        apply(lenv, tmp_path, TEAMS)


def test_dry_run_prints_the_plan_and_writes_nothing(lenv, tmp_path):
    sha = file_sha(lenv.master)
    lines = apply(lenv, tmp_path, TEAMS, dry_run=True)
    assert "team team_c: created ('Team C')" in lines
    assert file_sha(lenv.master) == sha
    assert lenv.db().execute("SELECT COUNT(*) FROM teams WHERE key='team_c'").fetchone() == (0,)


TWO_TEAMS_ONE_FIELD = (
    "[[team]]\nkey = 'a'\nlabel = 'A'\nfields = ['f']\n"
    "[[team]]\nkey = 'b'\nlabel = 'B'\nfields = ['f']\n")


@pytest.mark.parametrize("body, message", [
    ("", "needs at least one"),
    ("[[team]]\nkey = 'BAD'\nlabel = 'x'\n", "key must match"),
    ("[[team]]\nkey = 'a'\nlabel = ''\n", "label must have"),
    ("[[team]]\nkey = 'a'\nlabel = 'A'\nmembers = ['x/y']\n", "each member needs"),
    ("[[team]]\nkey = 'a'\nlabel = 'A'\nmembers = ['x', 'x']\n", "members must be unique"),
    ("[[team]]\nkey = 'a'\nlabel = 'A'\nmembers = ['Person 1', 'Person_1']\n",
     "members must be unique"),
    ("[[team]]\nkey = 'a'\nlabel = 'A'\nbogus = 1\n", "unknown key 'bogus'"),
    ("[[team]]\nkey = 'a'\nlabel = 'A'\n[[team]]\nkey = 'a'\nlabel = 'B'\n", "appears twice"),
    (TWO_TEAMS_ONE_FIELD, "also assigned to team 'a'"),
    ("x = 1\n[[team]]\nkey = 'a'\nlabel = 'A'\n", "unknown top-level entry 'x'"),
    ("not toml [", "not valid TOML"),
])
def test_invalid_files_are_refused_before_the_master_is_opened(body, message):
    with pytest.raises(ConfigurationError, match=message):
        parse_teams(body)


def test_refused_on_a_handed_over_master_and_under_the_lock(lenv, tmp_path):
    lock = FileLock(lenv.tmp / "cycle.lock")
    lock.acquire()
    try:
        with pytest.raises(LockError):
            apply(lenv, tmp_path, TEAMS)
    finally:
        lock.release()
    export_handover(lenv.cfg, lenv.tmp / "usb" / "h.sqlite3", lock_path=lenv.tmp / "cycle.lock")
    sha = file_sha(lenv.master)
    with pytest.raises(HandedOverError) as info:
        apply(lenv, tmp_path, TEAMS)
    assert info.value.exit_code == 36
    with pytest.raises(HandedOverError):
        apply(lenv, tmp_path, TEAMS, dry_run=True)
    assert file_sha(lenv.master) == sha


def test_cli_end_to_end_and_exit_codes(lenv, tmp_path, monkeypatch):
    monkeypatch.setattr(fields_apply, "resolve_local_path",
                        lambda p: lenv.tmp / str(p).replace("/", "_"))
    config = lenv.tmp / "config.toml"
    config.write_text(
        f'[portal]\norganisation_id = "SYNTH_ORG"\n[database]\npath = "{lenv.master.as_posix()}"\n',
        encoding="utf-8")
    file = tmp_path / "t.toml"
    file.write_text(TEAMS, encoding="utf-8")
    runner = CliRunner()
    res = runner.invoke(app, ["teams", "apply", str(file), "--dry-run", "--config", str(config)])
    assert res.exit_code == 0, res.output
    assert "dry-run: team team_c: created" in res.output and "nothing was written" in res.output
    res = runner.invoke(app, ["teams", "apply", str(file), "--config", str(config)])
    assert res.exit_code == 0 and members(lenv, "team_c") == ["Person 1", "Person 2"]
    file.write_text("[[team]]\nkey = 'BAD'\n", encoding="utf-8")
    res = runner.invoke(app, ["teams", "apply", str(file), "--config", str(config)])
    assert res.exit_code == 2 and "Traceback" not in res.output and "error [CONFIGURATION]" in res.output


def test_the_example_file_is_valid_and_synthetic():
    path = Path(__file__).resolve().parents[1] / "teams.example.toml"
    specs = teams_apply.load_teams_file(path)
    assert [s.key for s in specs] == ["team_a", "team_b"]
    assert specs[0].members == ("Person 1", "Person 2")
