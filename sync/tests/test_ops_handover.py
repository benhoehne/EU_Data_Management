"""Operator hand-over (owner decision 2026-12-11): stale-master guard, handover export/import."""
import os
import shutil
import sqlite3

import pytest
from ops_support import Env, file_sha, tree_digest
from test_ops_publish import current, cycle, touch_master
from typer.testing import CliRunner

from portal_sync.cli import app
from portal_sync.config import AppConfig
from portal_sync.errors import HandedOverError, HandoverError, LockError, StaleMasterError
from portal_sync.ops.handover import (
    export_handover,
    import_handover,
    read_master_state,
)
from portal_sync.ops.layout import SharedLayout
from portal_sync.ops.lock import FileLock
from portal_sync.persistence import database


def machine_b(env: Env, name="machine-b") -> Env:
    """A second machine: own database path and lock, same shared folder and the same key."""
    base = env.tmp / name
    (base / "master").mkdir(parents=True)
    key = env.tmp / "keys" / "minisign.key"
    cfg = AppConfig.model_validate({
        "portal": {"organisation_id": "SYNTH_ORG"},
        "database": {"path": str(base / "master" / "portal.sqlite3")},
        "shared": {"root": env.cfg.shared.root, "signing_key": str(key), "size_tolerance": 0.5},
    })
    return Env(cfg, SharedLayout(cfg.shared.root_path(), cfg.shared.subfolder),
               base / "master" / "portal.sqlite3", env.pair, base, env.builder)


def export(env, name="handover.sqlite3"):
    path = env.tmp / "usb" / name
    return path, export_handover(env.cfg, path, lock_path=env.tmp / "cycle.lock")


def do_import(env, path, **kw):
    return import_handover(env.cfg, path, lock_path=env.tmp / "cycle.lock", **kw)


# ------------------------------------------------------------------ stale-master guard -------
def stale_pair(env, tmp_path):
    """Master B is a copy of A's master taken at seq 1; A then publishes seq 2."""
    assert cycle(env).exit_code == 0
    b = machine_b(env)
    shutil.copy(env.master, b.master)
    touch_master(env, "A moved on")
    assert cycle(env).exit_code == 0
    assert current(env).manifest["seq"] == 2
    return b


def test_stale_master_refused_before_ingest_and_master_untouched(env, tmp_path):
    b = stale_pair(env, tmp_path)
    b.write_changeset(500, [], author="carol")
    shared_before, master_before = tree_digest(env.cfg.shared.root_path()), file_sha(b.master)
    with pytest.raises(StaleMasterError) as info:
        cycle(b)
    msg = str(info.value)
    assert "shared folder has seq 2" in msg and "last published 1" in msg
    assert "handover import" in msg and info.value.exit_code == 35
    assert tree_digest(env.cfg.shared.root_path()) == shared_before  # inbox untouched
    assert file_sha(b.master) == master_before  # not even migrated
    with pytest.raises(StaleMasterError):
        cycle(b, only_publish=True)
    with pytest.raises(StaleMasterError):
        cycle(b, dry_run=True)


def test_equal_seq_runs_and_first_run_runs(env):
    assert read_master_state(env.master).last_seq is None
    assert cycle(env).exit_code == 0  # empty publish_log, no manifest
    assert read_master_state(env.master).last_seq == 1
    report = cycle(env)  # equal
    assert report.exit_code == 0 and "nothing changed" in report.render()


def test_master_ahead_of_shared_folder_is_still_refused_by_preflight(env):
    assert cycle(env).exit_code == 0
    os.unlink(env.layout.manifest)  # shared folder lost its manifest
    report = cycle(env)
    assert report.exit_code == 30 and "manifest.json is missing" in report.render()


# ------------------------------------------------------------------ export ------------------
def test_export_marks_handed_over_and_later_writes_refuse(env):
    assert cycle(env).exit_code == 0
    path, result = export(env)
    assert path.is_file() and result.last_seq == 1
    state = read_master_state(env.master)
    assert state.handed_over and state.handed_over_host
    with pytest.raises(HandedOverError) as info:
        cycle(env)
    assert info.value.exit_code == 36 and "handover import" in str(info.value)
    with pytest.raises(HandedOverError):
        cycle(env, only_publish=True)
    with pytest.raises(HandedOverError):  # a second export is refused as well
        export(env, "again.sqlite3")
    config = env.tmp / "config.toml"
    config.write_text(
        f'[portal]\norganisation_id = "SYNTH_ORG"\n[database]\npath = "{env.master.as_posix()}"\n',
        encoding="utf-8")
    runner = CliRunner()
    for args in (["import-json", "--entity", "proposals", "--file", "x.json"],
                 ["fetch"], ["matches", "generate"]):
        res = runner.invoke(app, [*args, "--config", str(config)])
        assert res.exit_code == 36, (args, res.output)


def test_export_refuses_held_lock_existing_file_and_shared_folder(env):
    assert cycle(env).exit_code == 0
    lock = FileLock(env.tmp / "cycle.lock")
    lock.acquire()
    try:
        with pytest.raises(LockError):
            export(env)
    finally:
        lock.release()
    assert not read_master_state(env.master).handed_over
    dest = env.tmp / "exists.sqlite3"
    dest.write_bytes(b"x")
    with pytest.raises(HandoverError):
        export_handover(env.cfg, dest, lock_path=env.tmp / "cycle.lock")
    with pytest.raises(HandoverError, match="shared folder"):
        export_handover(env.cfg, env.cfg.shared.root_path() / "x.sqlite3",
                        lock_path=env.tmp / "cycle.lock")
    assert not read_master_state(env.master).handed_over


def test_export_of_stale_master_is_refused(env, tmp_path):
    b = stale_pair(env, tmp_path)
    with pytest.raises(StaleMasterError):
        export_handover(b.cfg, b.tmp / "f.sqlite3", lock_path=b.tmp / "cycle.lock")
    assert not read_master_state(b.master).handed_over


# ------------------------------------------------------------------ import ------------------
def test_import_into_empty_machine_and_comparison(env):
    assert cycle(env).exit_code == 0
    path, _ = export(env)
    b = machine_b(env)
    result = do_import(b, path)
    assert result.kept_old is None and result.comparison.kind == "equal"
    state = read_master_state(b.master)
    assert not state.handed_over and state.last_seq == 1
    rows = b.db().execute("SELECT event, host FROM handover_log ORDER BY id").fetchall()
    assert [r[0] for r in rows] == ["export", "import"]
    assert b.db().execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert b.db().execute("PRAGMA user_version").fetchone() == (1,)


def test_import_reports_stale_file_against_shared_folder(env, tmp_path):
    b = stale_pair(env, tmp_path)  # A is at seq 2; make an old file from a copy
    old = env.tmp / "old.sqlite3"
    shutil.copy(b.master, old)
    c = machine_b(env, "machine-c")
    result = do_import(c, old)
    assert result.comparison.kind == "shared_ahead"
    assert any("behind" in line for line in result.lines)
    with pytest.raises(StaleMasterError):
        cycle(c)


def test_import_refuses_over_active_master_unless_replace_local(env):
    assert cycle(env).exit_code == 0
    path, _ = export(env)
    b = machine_b(env)
    shutil.copy(path, b.master)  # an active local master (no handed-over mark ... clear it)
    con = b.db()
    with con:
        con.execute("INSERT INTO handover_log (event, at, host, operator) "
                    "VALUES ('import','t','h','o')")
    con.close()
    before = file_sha(b.master)
    with pytest.raises(HandoverError, match="--replace-local"):
        do_import(b, path)
    assert file_sha(b.master) == before
    result = do_import(b, path, replace_local=True)
    assert result.kept_old is not None
    assert result.kept_old.is_file()
    old = sqlite3.connect(result.kept_old)
    assert old.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] > 0
    assert old.execute("SELECT event FROM handover_log ORDER BY id DESC").fetchone() == ("import",)
    assert [r[0] for r in b.db().execute("SELECT event FROM handover_log ORDER BY id")][-1] == "import"


def test_import_over_handed_over_master_keeps_old_file(env):
    assert cycle(env).exit_code == 0
    path, _ = export(env)
    result = do_import(env, path)  # same machine comes back
    assert result.kept_old is not None and result.kept_old.is_file()
    assert not read_master_state(env.master).handed_over


def test_import_rejects_garbage_and_newer_schema(env, tmp_path):
    bad = env.tmp / "bad.sqlite3"
    bad.write_bytes(b"not a database at all" * 50)
    b = machine_b(env)
    with pytest.raises(HandoverError):
        do_import(b, bad)
    assert not b.master.exists()
    assert not [p for p in b.master.parent.iterdir()]  # no staging leftovers
    empty = env.tmp / "empty.sqlite3"
    sqlite3.connect(empty).close()
    with pytest.raises(HandoverError, match="alembic_version"):
        do_import(b, empty)
    newer = env.tmp / "newer.sqlite3"
    shutil.copy(env.master, newer)
    con = sqlite3.connect(newer)
    with con:
        con.execute("UPDATE alembic_version SET version_num='9999'")
    con.close()
    with pytest.raises(HandoverError, match="unknown to this version"):
        do_import(b, newer)


def test_import_old_schema_is_upgraded(env):
    assert cycle(env).exit_code == 0
    old = env.tmp / "old-schema.sqlite3"
    shutil.copy(env.master, old)
    engine = database.make_engine(old)
    from alembic import command

    command.downgrade(database._alembic_config(engine), "0007")
    engine.dispose()
    b = machine_b(env)
    result = do_import(b, old)
    assert result.comparison.kind == "equal"
    assert b.db().execute("SELECT version_num FROM alembic_version").fetchone() == ("0013",)


def test_import_without_shared_config_warns(env):
    assert cycle(env).exit_code == 0
    path, _ = export(env)
    b = machine_b(env)
    b.cfg.shared = None
    result = do_import(b, path)
    assert result.comparison is None
    assert any("first cycle" in line for line in result.lines)


def test_import_with_unreachable_shared_root_warns(env):
    assert cycle(env).exit_code == 0
    path, _ = export(env)
    b = machine_b(env)
    b.cfg.shared.root = str(env.tmp / "no-such-drive")
    result = do_import(b, path)
    assert result.comparison.kind == "unreachable"
    assert any("first cycle" in line for line in result.lines)


# ------------------------------------------------------------------ round trip --------------
def test_round_trip_windows_mac_windows(env):
    a, b = env, machine_b(env)  # a = Windows, b = Mac
    touch_master(a, "on A")
    assert cycle(a).exit_code == 0 and current(a).manifest["seq"] == 1
    path, _ = export(a, "a-to-b.sqlite3")
    assert do_import(b, path).comparison.kind == "equal"
    touch_master(b, "on B")
    assert cycle(b).exit_code == 0 and current(b).manifest["seq"] == 2
    # A forgot it handed over: refused (hand-over mark), and even without the mark it is stale
    with pytest.raises(HandedOverError):
        cycle(a)
    con = a.db()
    with con:
        con.execute("DELETE FROM handover_log")  # test-only: simulate a master copied back by hand
    con.close()
    with pytest.raises(StaleMasterError):
        cycle(a)
    # hand back: B exports, A imports (keeping its old file)
    back, _ = export(b, "b-to-a.sqlite3")
    with pytest.raises(HandedOverError):
        cycle(b)
    result = do_import(a, back, replace_local=True)
    assert result.comparison.kind == "equal" and result.kept_old is not None
    touch_master(a, "on A again")
    assert cycle(a).exit_code == 0 and current(a).manifest["seq"] == 3
    assert [r[0] for r in a.db().execute("SELECT event FROM handover_log ORDER BY id")] == [
        "export", "import", "export", "import"]


# ------------------------------------------------------------------ status / report -----------
def test_status_shows_role_and_seq_comparison(env):
    from portal_sync.ops.status import collect_handover, format_status

    def render():
        base = {"last_fetch": None, "last_publish": None, "pending_publish": 0, "inbox": None,
                "changeset_problems": {}, "open_suggestions": [], "pi_coverage": (0, 0),
                "app_versions": [], "handover": collect_handover(env.cfg)}
        return format_status(base)

    assert cycle(env).exit_code == 0
    text = render()
    assert "operator role: active" in text and "1 (this master)  |  1 (shared manifest)" in text
    export(env)
    text = render()
    assert "HANDED OVER at" in text and "refuse" in text


def test_report_puts_guard_details_under_phase_6(env):
    cycle(env)
    touch_master(env, "x")
    text = cycle(env).render().splitlines()
    i = next(n for n, ln in enumerate(text) if ln.startswith("  phase 6"))
    assert text[i + 1].startswith("      guard ") and text[-1] == "exit code: 0"
    assert next(n for n, ln in enumerate(text) if ln.startswith("  phase 7")) > i + 1
