"""Operator guards on every command that writes the master (order 36 -> 2 -> 35, no silent
migration), read-only commands, `db restore`, `doctor`, `ui` exit code, `cycle --fetch --auto`."""
import shutil
import sqlite3
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from ops_support import file_sha
from test_ops_handover import machine_b, stale_pair
from typer.testing import CliRunner

from portal_sync import cli
from portal_sync.ops.handover import export_handover, read_master_state
from portal_sync.ops.schema import current_revision, head_revision
from portal_sync.persistence import database

WRITE_COMMANDS = {
    "import-json": ["import-json", "--entity", "proposals", "--file", "x.json"],
    "fetch": ["fetch"],
    "fetch-auto": ["fetch", "--auto"],
    "rebuild-partners": ["db", "rebuild-partners"],
    "matches-accept": ["matches", "accept", "cand-1"],
    "matches-reject": ["matches", "reject", "cand-1"],
    "matches-undo": ["matches", "undo", "merge-1"],
    "matches-generate": ["matches", "generate"],
    "export-excel": ["export", "excel", "OUT.xlsx"],
    "handover-export": ["handover", "export", "OUT.sqlite3"],
    "conflicts-resolve": ["conflicts", "resolve", "1", "--keep", "current"],
    "teams-assign": ["teams", "assign", "proposal", "x", "team_a"],
}
READ_COMMANDS = {
    "matches-list": ["matches", "list"],
    "matches-show": ["matches", "show", "cand-1"],
    "matches-merges": ["matches", "merges"],
    "conflicts-list": ["conflicts", "list"],
    "ui": ["ui", "--no-open"],
}


@pytest.fixture(autouse=True)
def local_runtime(env, monkeypatch):
    """Keep the cycle lock and every runtime/ path inside tmp."""
    monkeypatch.setattr(cli, "resolve_local_path", lambda p: env.tmp / str(p).replace("/", "_"))
    monkeypatch.setattr("portal_sync.ops.fields_apply.resolve_local_path",
                        lambda p: env.tmp / str(p).replace("/", "_"))
    monkeypatch.setattr("portal_sync.ops.handover.resolve_local_path",
                        lambda p: env.tmp / str(p).replace("/", "_"))


def write_config(env, *, shared=True, path=None) -> str:
    env.tmp.mkdir(parents=True, exist_ok=True)
    cfg = env.tmp / ("config-shared.toml" if shared else "config-local.toml")
    text = (f'[portal]\norganisation_id = "SYNTH_ORG"\n'
            f'[database]\npath = "{Path(path or env.master).as_posix()}"\n')
    if shared:
        key = Path(env.cfg.shared.signing_key)
        text += (f'[shared]\nroot = "{Path(env.cfg.shared.root).as_posix()}"\n'
                 f'signing_key = "{key.as_posix()}"\n')
    cfg.write_text(text, encoding="utf-8")
    return str(cfg)


def run(env, args, **kw):
    args = [str(env.tmp / a) if a.startswith("OUT.") else a for a in args]
    return CliRunner().invoke(cli.app, [*args, "--config", write_config(env, **kw)])


def set_behind(master: Path) -> str:
    """Pretend the master was last migrated one revision ago (marker only)."""
    script = ScriptDirectory(str(database.MIGRATIONS_DIR))
    older = next(r.revision for r in script.walk_revisions() if r.revision != head_revision())
    con = sqlite3.connect(master)
    con.execute("UPDATE alembic_version SET version_num = ?", (older,))
    con.commit()
    con.close()
    return older


def make_old_master(path: Path, revision: str = "0009") -> str:
    """A genuinely older database (migrated only up to ``revision``) with the contract user_version."""
    from alembic import command

    from portal_sync.ops.contract import CONTRACT_SCHEMA_VERSION

    engine = database.make_engine(path)
    command.upgrade(database._alembic_config(engine), revision)
    engine.dispose()
    con = sqlite3.connect(path)
    con.execute(f"PRAGMA user_version = {CONTRACT_SCHEMA_VERSION}")
    con.close()
    return revision


def hand_over(env):
    export_handover(env.cfg, env.tmp / "usb" / "h.sqlite3", lock_path=env.tmp / "cycle.lock")
    assert read_master_state(env.master).handed_over


ALL = {**WRITE_COMMANDS, **READ_COMMANDS}


@pytest.mark.parametrize("name", sorted(ALL))
def test_handed_over_master_is_refused_with_36(env, name):
    hand_over(env)
    sha = file_sha(env.master)
    res = run(env, ALL[name])
    assert res.exit_code == 36, res.output
    assert "HANDED_OVER" in res.output and "Traceback" not in res.output
    assert file_sha(env.master) == sha


@pytest.mark.parametrize("name", sorted(ALL))
def test_schema_behind_is_refused_with_2_and_never_migrated(env, name):
    older = set_behind(env.master)
    sha = file_sha(env.master)
    res = run(env, ALL[name])
    assert res.exit_code == 2, res.output
    assert "portal-sync db upgrade" in res.output and "Traceback" not in res.output
    assert file_sha(env.master) == sha and current_revision(env.master) == older


@pytest.mark.parametrize("name", sorted(WRITE_COMMANDS))
def test_stale_master_is_refused_with_35(env, tmp_path, name):
    b = stale_pair(env, tmp_path)
    sha = file_sha(b.master)
    res = run(b, WRITE_COMMANDS[name], path=b.master)
    assert res.exit_code == 35, res.output
    assert "STALE_MASTER" in res.output and file_sha(b.master) == sha


def test_order_is_handed_over_then_schema_then_stale(env, tmp_path):
    b = stale_pair(env, tmp_path)
    set_behind(b.master)
    res = run(b, ["matches", "generate"], path=b.master)
    assert res.exit_code == 2  # schema before stale
    shutil.copy(b.master, env.tmp / "b-behind.sqlite3")
    con = sqlite3.connect(b.master)
    con.execute("UPDATE alembic_version SET version_num = ?", (head_revision(),))
    con.commit()
    con.close()
    # handed over wins over both: mark b handed over (export refuses while stale, so write the row)
    con = sqlite3.connect(b.master)
    con.execute("INSERT INTO handover_log(event, at, host, operator, last_seq, note) "
                "VALUES ('export', '2026-01-01T00:00:00Z', 'h', 'o', 1, '')")
    con.commit()
    con.close()
    set_behind(b.master)
    res = run(b, ["matches", "generate"], path=b.master)
    assert res.exit_code == 36


def test_without_shared_section_the_stale_check_is_one_note_line(env):
    res = run(env, ["matches", "generate"], shared=False)
    assert res.exit_code == 0, res.output
    notes = [line for line in res.output.splitlines() if "stale-master check skipped" in line]
    assert notes == ["note: stale-master check skipped ([shared] is not configured)"]


@pytest.mark.parametrize("name", ["matches-list", "matches-merges"])
def test_read_only_commands_run_on_a_current_master_without_writing(env, name):
    sha = file_sha(env.master)
    res = run(env, READ_COMMANDS[name], shared=False)
    assert res.exit_code == 0, res.output
    assert file_sha(env.master) == sha


def test_missing_master_is_refused_with_a_hint(env):
    env.master.unlink()
    res = run(env, ["matches", "generate"])
    assert res.exit_code == 2 and "db upgrade" in res.output
    assert not env.master.exists()


# ------------------------------------------------------------------ db upgrade / restore ------
def test_db_upgrade_says_what_it_did(env):
    env.master.unlink()
    older = make_old_master(env.master)
    res = run(env, ["db", "upgrade"], shared=False)
    assert res.exit_code == 0, res.output
    assert f"upgraded schema from {older} to {head_revision()}" in res.output
    res = run(env, ["db", "upgrade"], shared=False)
    assert f"schema already current ({head_revision()})" in res.output


def test_restore_replaces_the_master_and_keeps_a_backup(env):
    backup = env.tmp / "b.sqlite3"
    database.backup_database(env.master, backup)
    con = sqlite3.connect(env.master)
    con.execute("CREATE TABLE marker(x)")
    con.commit()
    con.close()
    before = file_sha(env.master)
    res = run(env, ["db", "restore", str(backup)], shared=False)
    assert res.exit_code == 0, res.output
    kept = list(env.master.parent.glob("portal.sqlite3.before-restore-*"))
    assert len(kept) == 1 and file_sha(kept[0]) == before
    assert file_sha(env.master) == file_sha(backup)


def test_restore_refuses_a_handed_over_master(env):
    backup = env.tmp / "b.sqlite3"
    database.backup_database(env.master, backup)
    hand_over(env)
    sha = file_sha(env.master)
    res = run(env, ["db", "restore", str(backup)], shared=False)
    assert res.exit_code == 36 and file_sha(env.master) == sha


def test_restore_refuses_a_damaged_file_before_touching_the_master(env):
    bad = env.tmp / "bad.sqlite3"
    bad.write_bytes(b"this is not a database" * 50)
    sha = file_sha(env.master)
    res = run(env, ["db", "restore", str(bad)], shared=False)
    assert res.exit_code != 0 and "Traceback" not in res.output
    assert "master untouched" in res.output and file_sha(env.master) == sha
    assert not list(env.master.parent.glob("*.before-restore-*"))
    res = run(env, ["db", "restore", str(env.tmp / "nope.sqlite3")], shared=False)
    assert res.exit_code != 0 and "Traceback" not in res.output


# ------------------------------------------------------------------ handover import -----------
def test_handover_import_reports_the_schema_upgrade(env):
    from test_ops_handover import do_import, export

    path, _ = export(env)
    b = machine_b(env)
    result = do_import(b, path)
    assert any(line.startswith(("schema already current", "upgraded schema from"))
               for line in result.lines)
    # an older file is brought to head and says so
    old = env.tmp / "older.sqlite3"
    older = make_old_master(old)
    c = machine_b(env, "machine-c")
    result = do_import(c, old)
    assert any(f"upgraded schema from {older} to {head_revision()}" in line for line in result.lines)


# ------------------------------------------------------------------ doctor / ui / cycle --------
def test_doctor_ok_exits_zero(env):
    res = run(env, ["doctor"], shared=False)
    assert res.exit_code == 0 and "database: ok" in res.output


def test_doctor_fails_on_schema_behind_missing_and_unreadable_database(env):
    set_behind(env.master)
    res = run(env, ["doctor"], shared=False)
    assert res.exit_code == 2 and "db upgrade" in res.output
    env.master.unlink()
    res = run(env, ["doctor"], shared=False)
    assert res.exit_code == 2 and "database: error" in res.output and not env.master.exists()
    env.master.write_bytes(b"garbage" * 100)
    res = run(env, ["doctor"], shared=False)
    assert res.exit_code == 2 and "database: error" in res.output


def test_ui_without_its_extra_is_not_a_portal_error(env, monkeypatch):
    import importlib.util

    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a: None if name in ("fastapi", "uvicorn") else real(name, *a))
    res = run(env, ["ui", "--no-open"], shared=False)
    assert res.exit_code == 2 and ".[ui]" in res.output


def test_cycle_fetch_auto_is_passed_to_the_browser(env, monkeypatch):
    seen = []

    class FakeAcquirer:
        def __init__(self, cfg, notify=None):
            pass

        def acquire(self, entities, auto=False):
            seen.append(auto)
            return type("R", (), {"errors": {}, "exports": {}})()

    monkeypatch.setattr(cli, "BrowserAcquirer", FakeAcquirer)
    assert cli._browser_fetcher(env.cfg, auto=True)(None) == ""
    assert cli._browser_fetcher(env.cfg)(None) == ""
    assert seen == [True, False]
    captured = {}
    monkeypatch.setattr("portal_sync.ops.cycle.run_cycle",
                        lambda cfg, **kw: captured.update(kw) or (_ for _ in ()).throw(
                            cli.PortalSyncError("stop")))
    res = run(env, ["cycle", "--fetch", "--auto", "--dry-run"])
    assert res.exit_code == 1 and callable(captured["fetcher"])
    res = run(env, ["cycle", "--auto"])
    assert res.exit_code == 2 and "--auto only makes sense together with --fetch" in res.output
