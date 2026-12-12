"""Personal fields (contract v1.4, step B9a): migration 0010, ingest guard, operator commands."""
import json
import shutil
import sqlite3

import pytest
from alembic import command
from ops_support import cs_id
from test_ops_changesets import NEW_FIELD, run_ingest, status_of, value

from portal_sync.errors import ConfigurationError
from portal_sync.ops import fields_apply, teams_apply
from portal_sync.ops.build import build_snapshot
from portal_sync.persistence import database

OTHER_FIELD = "7d4f0c1e-8a52-4b3a-9c61-2f0e5a7b9d13"
REASON = "only alice can change this personal field"


def todo(env):
    return env.uid("f:alice_todo")


def set_op(env, field_id, val, base=1, entity="p1"):
    return {"op": "set_value", "entity_type": "proposal", "entity_id": env.uid(entity),
            "field_id": field_id, "base_value_version": base, "value": val}


def define(personal=True, key="my_note", field_id=NEW_FIELD, **extra):
    op = {"op": "define_field", "field_id": field_id, "entity_type": "proposal", "key": key,
          "label": "My note", "type": "text", **extra}
    if personal is not None:
        op["personal"] = personal
    return op


# ------------------------------------------------------------------ migration 0010 -------------


def test_migration_0010_on_a_copy_keeps_fields_and_values_and_downgrades(tmp_path):
    live = tmp_path / "live.sqlite3"
    engine = database.make_engine(live)
    command.upgrade(database._alembic_config(engine), "0009")
    engine.dispose()
    con = sqlite3.connect(live)
    con.execute(
        "INSERT INTO proposals (id, organisation_key, source_key, source_hash, "
        "normalizer_version, record_version, first_imported_at) "
        "VALUES ('p', 'O', 'k', 'h', 'n', 1, 't')")
    con.execute(
        "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, owner, "
        "created_by, created_at, team_key) "
        "VALUES ('f1','proposal','notes','Notes','text',0,'user','x','t','team_a')")
    con.execute("INSERT INTO entity_field_values VALUES ('proposal','p','f1','hello',3,'x','t')")
    con.commit()
    before_fields = con.execute("SELECT * FROM field_definitions").fetchall()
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
    assert con.execute("SELECT version_num FROM alembic_version").fetchone() == ("0012",)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    after = con.execute("SELECT * FROM field_definitions").fetchall()
    assert [r[:-1] for r in after] == before_fields and {r[-1] for r in after} == {None}
    assert con.execute("SELECT * FROM entity_field_values").fetchall() == before_values
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    con.close()

    engine = database.make_engine(copy_path)
    command.downgrade(database._alembic_config(engine), "0009")
    engine.dispose()
    con = sqlite3.connect(copy_path)
    assert con.execute("SELECT * FROM field_definitions").fetchall() == before_fields
    assert con.execute("SELECT * FROM entity_field_values").fetchall() == before_values
    con.close()


def test_migration_0010_round_trip_on_a_copy_of_the_fixture_database(env, tmp_path):
    """Built by the contract fixture (teams, a personal field, values, edit log): downgrade to 0009
    and upgrade again on a copy; the live file is untouched."""
    original = env.master.read_bytes()
    copy_path = tmp_path / "copy.sqlite3"
    shutil.copy2(env.master, copy_path)

    def snapshot(path):
        con = sqlite3.connect(path)
        try:
            return {
                "fields": con.execute(
                    "SELECT id, entity_type, key, label, type, is_match_key, choices_json, owner, "
                    "created_by, created_at, archived_at, team_key FROM field_definitions "
                    "ORDER BY id").fetchall(),
                "values": con.execute("SELECT * FROM entity_field_values ORDER BY 1,2,3").fetchall(),
                "teams": con.execute("SELECT * FROM team_members ORDER BY 1,2").fetchall(),
                "log": con.execute("SELECT COUNT(*) FROM edit_log").fetchone(),
            }
        finally:
            con.close()

    def owners(path):
        con = sqlite3.connect(path)
        try:
            return dict(con.execute("SELECT key, owner_user FROM field_definitions").fetchall())
        finally:
            con.close()

    def healthy(path):
        con = sqlite3.connect(path)
        try:
            return (con.execute("PRAGMA integrity_check").fetchone(),
                    con.execute("PRAGMA foreign_key_check").fetchall(),
                    con.execute("SELECT version_num FROM alembic_version").fetchone())
        finally:
            con.close()

    before = snapshot(copy_path)
    assert owners(copy_path)["alice_todo"] == "alice"
    assert any(f[2] == "review_state" and f[11] == "team_a" for f in before["fields"])

    engine = database.make_engine(copy_path)
    command.downgrade(database._alembic_config(engine), "0009")
    engine.dispose()
    assert healthy(copy_path) == (("ok",), [], ("0009",))
    assert snapshot(copy_path) == before  # fields, values, team_key, edit log survive
    con = sqlite3.connect(copy_path)
    assert "owner_user" not in {r[1] for r in con.execute("PRAGMA table_info(field_definitions)")}
    con.close()

    engine = database.make_engine(copy_path)
    database.upgrade_db(engine)
    engine.dispose()
    assert healthy(copy_path) == (("ok",), [], ("0012",))
    assert snapshot(copy_path) == before
    # owner_user comes back NULL: a downgrade turns personal fields into shared ones
    assert set(owners(copy_path).values()) == {None}
    assert env.master.read_bytes() == original


def test_snapshot_carries_the_owner(env, tmp_path):
    out = tmp_path / "snap.sqlite3"
    build_snapshot(env.master, out)
    con = sqlite3.connect(out)
    assert con.execute(
        "SELECT key, owner_user FROM field_definitions WHERE owner_user IS NOT NULL"
    ).fetchall() == [("alice_todo", "alice")]
    con.close()


# ------------------------------------------------------------------ ingest guard ---------------


def test_owner_edit_is_applied(env):
    env.write_changeset(400, [set_op(env, todo(env), "done")], author="alice")
    run_ingest(env)
    assert status_of(env, 400)[0] == "applied"
    assert value(env, "p1", todo(env))[:3] == ("done", 2, "alice")


@pytest.mark.parametrize("author", ["bob", "carol", "dave"])
def test_non_owner_edit_is_a_conflict_with_the_reason(env, author):
    """bob is in alice's team, carol in another team, dave in none: none of them is the owner."""
    env.write_changeset(401, [set_op(env, todo(env), "done")], author=author)
    run_ingest(env)
    status, results = status_of(env, 401)
    assert status == "conflict"
    assert results[0] == {"op_index": 0, "status": "conflict", "reason": REASON}
    assert value(env, "p1", todo(env))[:2] == ("call the partner", 1)


def test_non_owner_cannot_add_choices_or_archive(env):
    con = env.db()
    con.execute("INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, "
                "choices_json, owner, created_by, created_at, owner_user) VALUES "
                "(?, 'proposal', 'alice_pick', 'Pick', 'choice', 0, '[\"a\"]', 'user', 'alice', "
                "'2026-01-01T00:00:00Z', 'alice')", (OTHER_FIELD,))
    con.commit()
    con.close()
    add = {"op": "add_choices", "field_id": OTHER_FIELD, "choices": ["b"]}
    arch = {"op": "archive_field", "field_id": OTHER_FIELD}
    env.write_changeset(402, [add], author="bob")
    env.write_changeset(403, [arch], author="carol", created="2026-04-01T11:00:00Z")
    run_ingest(env)
    for n in (402, 403):
        assert status_of(env, n)[1][0]["reason"] == REASON
    row = env.db().execute("SELECT choices_json, archived_at FROM field_definitions WHERE id=?",
                           (OTHER_FIELD,)).fetchone()
    assert row == ('["a"]', None)
    env.write_changeset(404, [add], author="alice", created="2026-04-02T11:00:00Z")
    env.write_changeset(405, [arch], author="alice", created="2026-04-03T11:00:00Z")
    run_ingest(env)
    assert status_of(env, 404)[0] == "applied" and status_of(env, 405)[0] == "applied"
    row = env.db().execute("SELECT choices_json, archived_at FROM field_definitions WHERE id=?",
                           (OTHER_FIELD,)).fetchone()
    assert json.loads(row[0]) == ["a", "b"] and row[1] is not None


def test_owner_is_compared_like_a_team_member(env):
    """The app writes the sanitised name: owner `Person 1` is the author `Person_1`."""
    env.write_changeset(406, [define(), set_op(env, NEW_FIELD, "x", base=0)], author="Person_1")
    run_ingest(env)
    assert status_of(env, 406)[0] == "applied"
    env.write_changeset(407, [set_op(env, NEW_FIELD, "y", base=1)], author="person_1",
                        created="2026-04-01T11:00:00Z")
    env.write_changeset(408, [set_op(env, NEW_FIELD, "z", base=1)], author="Person_2",
                        created="2026-04-02T11:00:00Z")
    run_ingest(env)
    assert status_of(env, 407)[0] == "applied"
    assert status_of(env, 408)[1][0]["reason"] == "only Person_1 can change this personal field"


def test_other_fields_are_unaffected(env):
    prio = env.uid("f:priority")
    env.write_changeset(409, [set_op(env, prio, "low")], author="dave")
    run_ingest(env)
    assert status_of(env, 409)[0] == "applied"


# ------------------------------------------------------------------ define_field ---------------


def test_define_personal_owner_is_the_author_and_usable_in_the_same_changeset(env):
    env.write_changeset(410, [define(), set_op(env, NEW_FIELD, "x", base=0)], author="bob")
    run_ingest(env)
    assert status_of(env, 410)[0] == "applied"
    assert env.db().execute(
        "SELECT owner_user, team_key, created_by FROM field_definitions WHERE id=?",
        (NEW_FIELD,)).fetchone() == ("bob", None, "bob")
    assert value(env, "p1", NEW_FIELD)[0] == "x"
    detail = env.db().execute(
        "SELECT detail_json FROM edit_log WHERE op='define_field' AND changeset_id=?",
        (cs_id(410),)).fetchone()[0]
    assert json.loads(detail)["personal"] is True


def test_a_free_text_owner_is_not_trusted(env):
    """`owner` is not a key of define_field; the schema rejects it before ingest."""
    env.write_changeset(411, [define(owner="alice")], author="bob")
    run_ingest(env)
    status, _ = status_of(env, 411)
    assert status != "applied"
    assert env.db().execute("SELECT COUNT(*) FROM field_definitions WHERE key='my_note'"
                            ).fetchone() == (0,)


def test_personal_and_team_together_are_rejected(env):
    env.write_changeset(412, [define(team="team_a")], author="alice")
    run_ingest(env)
    assert status_of(env, 412)[0] != "applied"
    assert env.db().execute("SELECT COUNT(*) FROM field_definitions WHERE key='my_note'"
                            ).fetchone() == (0,)


def test_personal_false_is_a_shared_field(env):
    env.write_changeset(413, [define(personal=False)], author="dave")
    run_ingest(env)
    assert status_of(env, 413)[0] == "applied"
    assert env.db().execute("SELECT owner_user FROM field_definitions WHERE id=?",
                            (NEW_FIELD,)).fetchone() == (None,)


def test_user_in_no_team_may_define_a_personal_field(env):
    env.write_changeset(414, [define()], author="dave")
    run_ingest(env)
    assert status_of(env, 414)[0] == "applied"


def test_same_definition_by_the_owner_merges_but_not_for_another_user(env):
    env.write_changeset(415, [define()], author="alice")
    env.write_changeset(416, [define(field_id=OTHER_FIELD)], author="alice",
                        created="2026-04-01T11:00:00Z")
    env.write_changeset(417, [define(field_id="7d4f0c1e-8a52-4b3a-9c61-2f0e5a7b9d14")],
                        author="bob", created="2026-04-02T11:00:00Z")
    env.write_changeset(418, [define(personal=False, field_id="7d4f0c1e-8a52-4b3a-9c61-2f0e5a7b9d15")],
                        author="alice", created="2026-04-03T11:00:00Z")
    run_ingest(env)
    assert status_of(env, 415)[0] == "applied" and status_of(env, 416)[0] == "applied"
    assert env.db().execute("SELECT COUNT(*) FROM field_definitions WHERE key='my_note'"
                            ).fetchone() == (1,)  # merged
    reason = status_of(env, 417)[1][0]["reason"]
    assert "already exists as a personal field of alice" in reason
    assert "already exists as a personal field of alice" in status_of(env, 418)[1][0]["reason"]


def test_a_personal_definition_does_not_merge_into_a_shared_field(env):
    env.write_changeset(419, [define(key="notes")], author="alice")  # `notes` is global
    run_ingest(env)
    status, results = status_of(env, 419)
    assert status == "conflict" and "as a shared field" in results[0]["reason"]


# ------------------------------------------------------------------ operator commands ----------

FILE = """
[[field]]
key = "private_memo"
label = "Private memo"
type = "text"
entity_types = ["proposal", "project"]
personal_for = "Person 1"
"""


def run_apply(env, tmp_path, body, **kw):
    path = tmp_path / "fields.toml"
    path.write_text(body, encoding="utf-8")
    return fields_apply.run_fields_apply(env.cfg, path, lock_path=env.tmp / "cycle.lock",
                                         work_root=env.tmp / "work", **kw)


def test_fields_apply_defines_personal_fields_for_a_named_user(env, tmp_path):
    lines = run_apply(env, tmp_path, FILE)
    assert lines == ["proposal/private_memo: defined", "project/private_memo: defined"]
    assert env.db().execute(
        "SELECT entity_type, owner_user, team_key FROM field_definitions "
        "WHERE key='private_memo' ORDER BY entity_type").fetchall() == [
        ("project", "Person_1", None), ("proposal", "Person_1", None)]
    # idempotent, and the owner of the existing field is not changed
    assert all("unchanged" in line for line in run_apply(env, tmp_path, FILE))
    with pytest.raises(ConfigurationError, match="personal field of Person_1"):
        run_apply(env, tmp_path, FILE.replace("Person 1", "Person 2"))
    with pytest.raises(ConfigurationError, match="personal field of Person_1"):
        run_apply(env, tmp_path, FILE.replace('personal_for = "Person 1"\n', ""))
    # the ingest then enforces the owner
    env.write_changeset(420, [set_op(env, env.db().execute(
        "SELECT id FROM field_definitions WHERE key='private_memo' AND entity_type='proposal'"
    ).fetchone()[0], "x", base=0)], author="Person_2")
    run_ingest(env)
    assert status_of(env, 420)[1][0]["reason"] == "only Person_1 can change this personal field"


def test_fields_apply_refuses_a_personal_claim_on_an_existing_shared_field(env, tmp_path):
    with pytest.raises(ConfigurationError, match="as a shared/team field"):
        run_apply(env, tmp_path, FILE.replace("private_memo", "notes"))


@pytest.mark.parametrize("bad", ['personal_for = ""', "personal_for = 3", 'personal_for = "a/b"',
                                 'personal_for = "' + "x" * 41 + '"'])
def test_fields_apply_validates_personal_for(env, tmp_path, bad):
    with pytest.raises(ConfigurationError, match="personal_for"):
        run_apply(env, tmp_path, FILE.replace('personal_for = "Person 1"', bad))


def test_teams_apply_refuses_to_assign_a_personal_field(env, tmp_path):
    path = tmp_path / "teams.toml"
    path.write_text('[[team]]\nkey = "team_a"\nlabel = "Team A"\nfields = ["alice_todo"]\n',
                    encoding="utf-8")
    with pytest.raises(ConfigurationError, match="personal field of alice"):
        teams_apply.run_teams_apply(env.cfg, path, lock_path=env.tmp / "cycle.lock",
                                    work_root=env.tmp / "work")
