"""sync-backlog-2: content-based no-op publish, system fields, stale/schema checks of the
operator commands (fields apply / teams apply / cycle)."""
import os
import shutil
import sqlite3

import pytest
from ops_support import file_sha
from test_ops_publish import current, cycle, phase
from typer.testing import CliRunner

from portal_sync.cli import app
from portal_sync.errors import ConfigurationError, SchemaBehindError, StaleMasterError
from portal_sync.ops import fields_apply
from portal_sync.ops.build import build_snapshot, content_hash
from portal_sync.ops.fields_apply import run_fields_apply
from portal_sync.ops.recover import recover_from_snapshot
from portal_sync.ops.teams_apply import run_teams_apply
from portal_sync.persistence import database
from portal_sync.publishing import fixture

FIELDS = """
[[field]]
key = "status"
label = "Status"
type = "choice"
entity_types = ["proposal"]
choices = ["A"]
"""


def fields(env, tmp_path, body=FIELDS, **kw):
    path = tmp_path / "f.toml"
    path.write_text(body, encoding="utf-8")
    return run_fields_apply(env.cfg, path, lock_path=env.tmp / "cycle.lock",
                            work_root=env.tmp / "work", **kw)


# ------------------------------------------------------------- 1 content-based no-op ---------
def test_recovered_master_does_not_republish_an_identical_snapshot(env):
    assert cycle(env).exit_code == 0
    state = current(env)
    snapshot = env.layout.snapshot_path(state.manifest["snapshot"])
    manifest = env.layout.manifest.read_bytes()
    os.unlink(env.master)
    recover_from_snapshot(env.cfg, snapshot)
    report = cycle(env)
    assert report.exit_code == 0, report.render()
    assert phase(report, 7).status == "skipped" and "nothing changed" in phase(report, 7).detail
    assert env.layout.manifest.read_bytes() == manifest
    assert current(env).manifest["seq"] == 1


def test_recovered_master_with_a_real_change_still_publishes(env):
    from test_ops_publish import touch_master

    cycle(env)
    snapshot = env.layout.snapshot_path(current(env).manifest["snapshot"])
    os.unlink(env.master)
    recover_from_snapshot(env.cfg, snapshot)
    touch_master(env)
    report = cycle(env)
    assert phase(report, 7).status == "ok" and current(env).manifest["seq"] == 2


def test_content_hash_ignores_file_layout_but_sees_content(env, tmp_path):
    a = build_snapshot(env.master, tmp_path / "a.sqlite3")
    copy = tmp_path / "copy.sqlite3"
    shutil.copy(a.path, copy)
    con = sqlite3.connect(copy)
    con.execute("CREATE TABLE junk (x)")  # churn pages, then undo
    con.execute("DROP TABLE junk")
    con.commit()
    con.close()
    assert file_sha(copy) != a.sha256 and content_hash(copy) == a.content_hash
    con = sqlite3.connect(copy)
    con.execute("UPDATE proposals SET title = title || '!' WHERE rowid = 1")
    con.commit()
    con.close()
    assert content_hash(copy) != a.content_hash


# ------------------------------------------------------------- 2 system fields ---------------
def test_fields_apply_leaves_system_fields_alone(env, tmp_path):
    before = env.db().execute(
        "SELECT label FROM field_definitions WHERE entity_type='proposal' AND key='pi'"
    ).fetchone()[0]
    body = '[[field]]\nkey = "pi"\nlabel = "Other label"\ntype = "text"\nentity_types = ["proposal"]\n'
    assert fields(env, tmp_path, body) == ["proposal/pi: system field, unchanged"]
    assert env.db().execute(
        "SELECT label FROM field_definitions WHERE entity_type='proposal' AND key='pi'"
    ).fetchone()[0] == before
    # even with a wrong type: reported, not an error
    body = body.replace('"text"', '"number"')
    assert fields(env, tmp_path, body) == ["proposal/pi: system field, unchanged"]


def test_teams_apply_refuses_to_assign_a_system_field(env, tmp_path):
    fields(env, tmp_path)
    con = env.db()
    with con:
        con.execute("UPDATE field_definitions SET created_by='system' WHERE key='status'")
    con.close()
    path = tmp_path / "t.toml"
    path.write_text('[[team]]\nkey = "t1"\nlabel = "T1"\nfields = ["status"]\n', encoding="utf-8")
    with pytest.raises(ConfigurationError, match="system field and cannot be assigned"):
        run_teams_apply(env.cfg, path, lock_path=env.tmp / "cycle.lock", work_root=env.tmp / "w")
    assert env.db().execute("SELECT COUNT(*) FROM teams WHERE key='t1'").fetchone()[0] == 0


# ------------------------------------------------------------- 3 stale master ----------------
def test_fields_apply_refuses_when_the_shared_folder_is_ahead(env, tmp_path):
    cycle(env)
    fixture.publish_snapshot(env.layout.root, env.pair, 2)  # another machine published
    sha = file_sha(env.master)
    for dry in (False, True):
        with pytest.raises(StaleMasterError) as info:
            fields(env, tmp_path, dry_run=dry)
        assert info.value.exit_code == 35
    assert file_sha(env.master) == sha


def test_fields_apply_in_step_with_the_shared_folder_works(env, tmp_path):
    cycle(env)
    assert fields(env, tmp_path) == ["proposal/status: defined"]


def test_missing_shared_config_skips_the_stale_check_with_a_note(env, tmp_path):
    env.cfg.shared = None
    notes: list[str] = []
    assert fields(env, tmp_path, notes=notes) == ["proposal/status: defined"]
    assert notes and "stale-master check skipped" in notes[0]


# ------------------------------------------------------------- 4 schema behind ---------------
def downgrade(env, revision="0008"):
    from alembic import command

    engine = database.make_engine(env.master)
    command.downgrade(database._alembic_config(engine), revision)
    engine.dispose()


def test_commands_stop_early_when_the_schema_is_behind(env, tmp_path):
    downgrade(env)
    sha = file_sha(env.master)
    with pytest.raises(SchemaBehindError, match="run `portal-sync db upgrade`"):
        cycle(env)
    with pytest.raises(SchemaBehindError, match="portal-sync db upgrade"):
        cycle(env, dry_run=True)
    with pytest.raises(SchemaBehindError):
        fields(env, tmp_path)
    path = tmp_path / "t.toml"
    path.write_text('[[team]]\nkey = "t1"\nlabel = "T1"\n', encoding="utf-8")
    with pytest.raises(SchemaBehindError):
        run_teams_apply(env.cfg, path, lock_path=env.tmp / "cycle.lock", work_root=env.tmp / "w")
    assert file_sha(env.master) == sha  # nothing was migrated or written
    database.upgrade_db(database.make_engine(env.master))
    assert cycle(env).exit_code == 0


def test_schema_newer_than_the_code_says_update_portal_sync(env, tmp_path):
    con = env.db()
    with con:
        con.execute("UPDATE alembic_version SET version_num='9999_future'")
    con.close()
    with pytest.raises(SchemaBehindError, match="newer than this portal-sync"):
        fields(env, tmp_path)


def test_cli_prints_one_line_without_a_traceback(env, tmp_path, monkeypatch):
    downgrade(env)
    monkeypatch.setattr(fields_apply, "resolve_local_path",
                        lambda p: env.tmp / str(p).replace("/", "_"))
    config = env.tmp / "config.toml"
    config.write_text(
        f'[portal]\norganisation_id = "SYNTH_ORG"\n[database]\npath = "{env.master.as_posix()}"\n',
        encoding="utf-8")
    file = tmp_path / "f.toml"
    file.write_text(FIELDS, encoding="utf-8")
    res = CliRunner().invoke(app, ["fields", "apply", str(file), "--config", str(config)])
    assert res.exit_code == 2
    assert "database schema is behind; run `portal-sync db upgrade`" in res.output
    assert "Traceback" not in res.output
