"""Cycle / publish (A6, A8): guards, crash injection, preflight, dry run, long paths."""
import json
import os
import sqlite3

import pytest
from ops_support import file_sha, make_env, tree_digest

from portal_sync.errors import SourceUnavailableError, StaleMasterError
from portal_sync.ops import cycle as cycle_mod
from portal_sync.ops.cycle import run_cycle
from portal_sync.ops.layout import read_current
from portal_sync.ops.matching_hooks import MatchingHooks
from portal_sync.publishing import fixture
from portal_sync.publishing.fixture import extended_path


def cycle(env, **kw):
    hooks = kw.pop("hooks", MatchingHooks())
    return run_cycle(env.cfg, hooks=hooks, **env.kwargs(**kw))


def current(env):
    return read_current(env.layout, env.public)


def touch_master(env, title="Changed title"):
    con = env.db()
    with con:
        con.execute("UPDATE proposals SET title=? WHERE id=?", (title, env.uid("p1")))
    con.close()


def phase(report, n):
    return next(p for p in report.phases if p.number == n)


def user_tables(path):
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        con.close()


# ---------------------------------------------------------------- happy path -------------------
def test_first_cycle_publishes_a_verified_whitelisted_snapshot(env):
    report = cycle(env)
    assert report.exit_code == 0, report.render()
    state = current(env)
    assert state.ok and state.manifest["seq"] == 1 and state.manifest["previous_seq"] is None
    assert state.manifest["counts"] == {"records": 12, "field_values": 24}
    snap = env.layout.snapshot_path(state.manifest["snapshot"])
    local = env.tmp / "snap.sqlite3"
    local.write_bytes(snap.read_bytes())
    db = sqlite3.connect(local)
    try:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "staging_records" not in tables and "alembic_version" not in tables
        assert "publish_log" not in tables and "sync_outbox" not in tables
        assert "acronym_history" in tables  # app search over earlier acronyms (contract v1.1)
        for table in ("proposals", "projects"):
            cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
            assert "source_payload_json" not in cols
            assert {"source_hash", "source_key"} <= cols  # kept on purpose (contract G3)
        for table in ("proposal_partners", "project_partners"):
            assert "data_json" not in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        # contract v1.7: the contact person columns are published (not stripped, guard 5)
        contact = {"contact_email", "contact_name", "contact_role"}
        assert contact <= {r[1] for r in db.execute("PRAGMA table_info(proposal_partners)")}
        assert db.execute(
            "SELECT contact_email FROM proposal_partners WHERE contact_email IS NOT NULL LIMIT 1"
        ).fetchone() == ("anna.example@example.org",)
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    finally:
        db.close()
    assert [p.status for p in report.phases if p.number in (0, 5, 6, 7)] == ["ok"] * 4


def test_unchanged_master_is_not_republished(env):
    cycle(env)
    manifest = (env.layout.manifest).read_bytes()
    report = cycle(env)
    assert report.exit_code == 0
    assert phase(report, 7).status == "skipped" and "nothing changed" in phase(report, 7).detail
    assert env.layout.manifest.read_bytes() == manifest


def test_changed_min_app_version_republishes_an_unchanged_master(env):
    cycle(env)
    assert current(env).manifest["min_app_version"] == "0.0.2"  # default
    env.cfg.shared.min_app_version = "0.0.1"
    report = cycle(env)
    assert report.exit_code == 0 and phase(report, 7).status == "ok", report.render()
    state = current(env)
    assert state.manifest["seq"] == 2 and state.manifest["min_app_version"] == "0.0.1"


def test_second_publication_links_previous_and_keeps_old_file(env):
    cycle(env)
    touch_master(env)
    report = cycle(env)
    assert report.exit_code == 0, report.render()
    state = current(env)
    assert state.manifest["seq"] == 2 and state.manifest["previous_seq"] == 1
    assert set(env.layout.list_snapshot_dir()) == {"explorer-1.sqlite3", "explorer-2.sqlite3"}


def test_pruning_keeps_the_configured_number_and_the_previous_one(tmp_path, fixture_db):
    env = make_env(tmp_path, fixture_db, keep_snapshots=2)
    for i in range(4):
        touch_master(env, f"title {i}")
        assert cycle(env).exit_code == 0
    assert set(env.layout.list_snapshot_dir()) == {"explorer-3.sqlite3", "explorer-4.sqlite3"}


def test_ingested_changeset_becomes_visible_and_inbox_is_tidied(env):
    pi = env.db().execute(
        "SELECT id FROM field_definitions WHERE entity_type='proposal' AND key='pi'"
    ).fetchone()[0]
    cycle(env)
    path = env.write_changeset(200, [{
        "op": "set_value", "entity_type": "proposal", "entity_id": env.uid("p5"),
        "field_id": pi, "base_value_version": 0, "value": "Neu, Person"}])
    report = cycle(env)
    assert report.exit_code == 0, report.render()
    assert not path.exists()
    assert (env.tmp / "changesets" / f"{path.stem}.json").is_file()
    snap = env.layout.snapshot_path(current(env).manifest["snapshot"])
    local = env.tmp / "s.sqlite3"
    local.write_bytes(snap.read_bytes())
    db = sqlite3.connect(local)
    assert db.execute("SELECT value FROM entity_field_values WHERE entity_id=? AND field_id=?",
                      (env.uid("p5"), pi)).fetchone() == ("Neu, Person",)
    assert db.execute("SELECT status FROM applied_changesets WHERE changeset_id=?",
                      (path.stem,)).fetchone() == ("applied",)
    db.close()


def test_publish_only_does_not_ingest(env):
    env.write_changeset(201, [{"op": "archive_field", "field_id": env.uid("f:notes")}])
    report = run_cycle(env.cfg, only_publish=True, hooks=MatchingHooks(), **env.kwargs())
    assert report.exit_code == 0
    assert phase(report, 1).status == "skipped"
    assert env.db().execute("SELECT COUNT(*) FROM applied_changesets WHERE changeset_id LIKE "
                            "'%201'").fetchone()[0] == 0


# ---------------------------------------------------------------- guards -----------------------
def _break_delete_value(con):
    con.execute("DELETE FROM entity_field_values WHERE field_id IN "
                "(SELECT id FROM field_definitions WHERE key='notes')")


def _break_change_value(con):
    con.execute("UPDATE entity_field_values SET value='tampered' WHERE value='kick-off done'")


def _break_drop_definition(con):
    con.execute("DELETE FROM entity_field_values WHERE field_id IN "
                "(SELECT id FROM field_definitions WHERE key='priority')")
    con.execute("DELETE FROM field_definitions WHERE key='priority'")


def _break_counts(con):
    con.execute("DELETE FROM proposals WHERE id NOT IN (SELECT id FROM proposals LIMIT 1)")


def _break_extra_table(con):
    con.execute("CREATE TABLE staging_records(x)")


def _break_raw_column(con):
    con.execute("ALTER TABLE proposals ADD COLUMN source_payload_json TEXT")


def _break_user_version(con):
    con.execute("PRAGMA user_version = 7")


def _break_size(con):
    con.execute("INSERT INTO edit_log (op, author, at, detail_json) VALUES ('x','a','t', ?)",
                ("z" * 3_000_000,))


@pytest.mark.parametrize("breaker, guard", [
    (_break_delete_value, "1 user values"),
    (_break_change_value, "1 user values"),
    (_break_drop_definition, "2 field definitions"),
    (_break_counts, "3 record counts"),
    (_break_extra_table, "5 whitelist"),
    (_break_raw_column, "5 whitelist"),
    (_break_user_version, "4 integrity"),
    (_break_size, "6 size"),
])
def test_every_guard_blocks_publication_and_leaves_the_old_manifest(env, monkeypatch, breaker, guard):
    cycle(env)
    before = tree_digest(env.layout.root)
    touch_master(env)
    real_build = cycle_mod.build_snapshot

    def broken(master, dest):
        result = real_build(master, dest)
        con = sqlite3.connect(dest, isolation_level=None)
        breaker(con)
        con.close()
        return result

    monkeypatch.setattr(cycle_mod, "build_snapshot", broken)
    report = cycle(env)
    assert report.exit_code == 31, report.render()
    assert guard in phase(report, 6).detail
    assert tree_digest(env.layout.root) == before  # shared folder byte-identical
    assert current(env).manifest["seq"] == 1


def test_changeset_edits_pass_guard_one_but_unlogged_edits_do_not(env, monkeypatch):
    """The legitimate path (changeset -> edit_log) is allowed, a silent change is not."""
    cycle(env)
    pi = env.db().execute(
        "SELECT id FROM field_definitions WHERE entity_type='proposal' AND key='pi'").fetchone()[0]
    env.write_changeset(202, [{
        "op": "set_value", "entity_type": "proposal", "entity_id": env.uid("p1"),
        "field_id": pi, "base_value_version": 2, "value": "Edited"}])
    assert cycle(env).exit_code == 0
    # silent edit of the master (no edit_log row): the guard refuses to publish it
    con = env.db()
    with con:
        con.execute("UPDATE entity_field_values SET value='silent' WHERE field_id=? AND "
                    "entity_id=?", (pi, env.uid("p2")))
    con.close()
    report = cycle(env)
    assert report.exit_code == 31 and "1 user values" in phase(report, 6).detail


# ---------------------------------------------------------------- crash injection --------------
class Crash(BaseException):
    pass


STEPS = ["logged_pending", "snapshot_tmp_written", "snapshot_renamed", "snapshot_verified",
         "manifest_tmp_written", "minisig_tmp_written", "manifest_renamed", "minisig_renamed",
         "logged_published"]


@pytest.mark.parametrize("prepublished", [False, True])
@pytest.mark.parametrize("step", STEPS)
def test_crash_at_every_write_leaves_a_resolvable_state_and_the_next_run_heals(
        env, step, prepublished):
    if prepublished:
        assert cycle(env).exit_code == 0
        touch_master(env)
    old_seq = 1 if prepublished else None

    def fault(name):
        if name == step:
            raise Crash(name)

    with pytest.raises(Crash):
        cycle(env, fault=fault)
    state = read_current(env.layout, env.public)
    # a reader either sees nothing, "retry" (new manifest, old signature) or a complete,
    # checksum-verified snapshot - never an unverified one
    assert state.status in ("absent", "bad_signature", "ok")
    if state.ok:
        assert state.manifest["seq"] in (1, 2)
        assert state.manifest["seq"] == old_seq or state.manifest["seq"] == (old_seq or 0) + 1
    healed = cycle(env)
    assert healed.exit_code == 0, healed.render()
    final = read_current(env.layout, env.public)
    assert final.ok and final.manifest["seq"] == (2 if prepublished else 1)
    snap = env.layout.snapshot_path(final.manifest["snapshot"])
    assert file_sha(snap) == final.manifest["sha256"]
    # and the cycle after that is quiet
    assert phase(cycle(env), 7).status == "skipped"


# ---------------------------------------------------------------- preflight --------------------
def stop(report, fragment):
    assert report.exit_code == 30, report.render()
    assert fragment in phase(report, 0).detail
    # nothing after preflight ran
    assert all(p.number == 0 for p in report.phases)


def test_manifest_without_its_snapshot_stops(env):
    cycle(env)
    name = current(env).manifest["snapshot"]
    os.unlink(env.layout.snapshot_path(name))
    stop(cycle(env), "snapshot_missing")


def test_snapshot_still_syncing_stops(env):
    cycle(env)
    name = current(env).manifest["snapshot"]
    path = env.layout.snapshot_path(name)
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])
    stop(cycle(env), "snapshot_mismatch")


def test_foreign_file_in_snapshots_stops(env):
    cycle(env)
    (env.layout.snapshots / "notes.txt").write_text("hi")
    stop(cycle(env), "foreign file")


def test_newer_unreferenced_snapshot_stops(env):
    cycle(env)
    (env.layout.snapshots / "explorer-9.sqlite3").write_bytes(b"x")
    stop(cycle(env), "newer than the current manifest")


def test_manually_edited_manifest_stops(env):
    cycle(env)
    data = json.loads(env.layout.manifest.read_text())
    data["seq"] = 99
    env.layout.manifest.write_text(json.dumps(data, indent=2, sort_keys=True))
    stop(cycle(env), "bad_signature")


def test_manifest_published_by_someone_else_stops(env):
    cycle(env)
    fixture.publish_snapshot(env.layout.root, env.pair, 1)  # same seq, other content
    stop(cycle(env), "differs from the one recorded")


def test_foreign_manifest_ahead_is_the_stale_master_guard(env):
    cycle(env)
    fixture.publish_snapshot(env.layout.root, env.pair, 2)  # valid signature, newer seq
    with pytest.raises(StaleMasterError, match="shared folder has seq 2"):
        cycle(env)


def test_foreign_first_manifest_stops_and_points_to_recover(env):
    fixture.publish_snapshot(env.layout.root, env.pair, 1)
    stop(cycle(env), "recover")


def test_missing_manifest_after_publication_stops(env):
    cycle(env)
    os.unlink(env.layout.manifest)
    os.unlink(env.layout.minisig)
    stop(cycle(env), "manifest.json is missing")


def test_unreachable_root_stops(tmp_path, fixture_db):
    env = make_env(tmp_path, fixture_db)
    os.rmdir(env.layout.root)
    stop(cycle(env), "not reachable")


def test_preflight_failure_runs_no_ingest(env):
    cycle(env)
    (env.layout.snapshots / "stray.bin").write_bytes(b"1")
    path = env.write_changeset(203, [{"op": "archive_field", "field_id": env.uid("f:notes")}])
    assert cycle(env).exit_code == 30
    assert path.exists()
    assert env.db().execute("SELECT COUNT(*) FROM applied_changesets").fetchone()[0] == 5


# ---------------------------------------------------------------- failure semantics -------------
def test_guard_failure_keeps_ingest_committed_and_inbox_untouched(env, monkeypatch):
    cycle(env)
    path = env.write_changeset(204, [{"op": "archive_field", "field_id": env.uid("f:notes")}])
    real_build = cycle_mod.build_snapshot

    def broken(master, dest):
        result = real_build(master, dest)
        con = sqlite3.connect(dest, isolation_level=None)
        _break_extra_table(con)
        con.close()
        return result

    monkeypatch.setattr(cycle_mod, "build_snapshot", broken)
    report = cycle(env)
    assert report.exit_code == 31
    assert env.db().execute("SELECT status FROM applied_changesets WHERE changeset_id LIKE '%204'"
                            ).fetchone() == ("applied",)  # phase 1 stays committed
    assert path.exists()  # phase 8 (tidy) was skipped
    assert 7 not in {p.number for p in report.phases}
    assert current(env).manifest["seq"] == 1


def test_fetch_failure_continues_with_ingest_only_publish(env):
    def fetcher(factory):
        raise SourceUnavailableError("portal down")

    touch_master(env)
    report = cycle(env, fetch=True, fetcher=fetcher)
    assert report.exit_code == SourceUnavailableError.exit_code
    assert phase(report, 2).status == "warning"
    assert phase(report, 7).status == "ok"
    assert current(env).ok


def test_fetch_imports_into_the_working_database(env):
    def fetcher(factory):
        with factory() as session:
            session.execute(__import__("sqlalchemy").text(
                "UPDATE proposals SET title='fetched' WHERE id=:i"), {"i": env.uid("p1")})
            session.commit()
        return "ok"

    report = cycle(env, fetch=True, fetcher=fetcher)
    assert report.exit_code == 0 and phase(report, 2).status == "ok"
    assert env.db().execute("SELECT title FROM proposals WHERE id=?",
                            (env.uid("p1"),)).fetchone() == ("fetched",)


def test_until_stops_after_the_given_phase(env):
    report = cycle(env, until=1)
    assert report.exit_code == 0
    assert phase(report, 7).status == "skipped" and not os.path.exists(env.layout.manifest)


def test_phase_three_calls_the_hook_when_present(env):
    seen = []
    hooks = MatchingHooks(generate_candidates=lambda session, at: seen.append(at) or {"new": 0})
    report = cycle(env, hooks=hooks)
    assert seen and "candidates: {'new': 0}" in phase(report, 3).detail
    assert "no-op" in phase(cycle(env), 3).detail


# ---------------------------------------------------------------- dry run ----------------------
def test_dry_run_writes_nothing_to_master_or_shared_folder(env):
    cycle(env)
    touch_master(env)
    env.write_changeset(205, [{"op": "archive_field", "field_id": env.uid("f:notes")}])
    (env.layout.inbox / "bad").mkdir()
    (env.layout.inbox / "bad" / "half.json").write_bytes(b"{")
    master_before, tree_before = file_sha(env.master), tree_digest(env.layout.root)
    backups_before = sorted(p.name for p in (env.tmp / "backup").iterdir())
    report = cycle(env, dry_run=True)
    assert report.exit_code == 0, report.render()
    assert [p.status for p in report.phases if p.number in (5, 6)] == ["ok", "ok"]
    assert phase(report, 7).status == "skipped" and phase(report, 8).status == "skipped"
    assert file_sha(env.master) == master_before
    assert tree_digest(env.layout.root) == tree_before
    assert sorted(p.name for p in (env.tmp / "backup").iterdir()) == backups_before
    assert not (env.tmp / "changesets").exists()
    assert list((env.tmp / "work").iterdir()) == []  # temp copy removed


def test_dry_run_still_runs_the_guards(env, monkeypatch):
    cycle(env)
    real_build = cycle_mod.build_snapshot

    def broken(master, dest):
        result = real_build(master, dest)
        con = sqlite3.connect(dest, isolation_level=None)
        _break_extra_table(con)
        con.close()
        return result

    monkeypatch.setattr(cycle_mod, "build_snapshot", broken)
    assert cycle(env, dry_run=True).exit_code == 31


# ---------------------------------------------------------------- long umlaut paths ------------
LONG = ("Universität Beispiel Team Library - General/02-External/6-2-Sharing Area/"
        "04-Advice/06-Funding/01-Coordination_Portal_Example/"
        + "Zusätzlicher Ordner mit langem Namen zur Prüfung der Pfadlänge Nummer 1/" * 2)


def test_everything_works_below_a_long_umlaut_root_and_sqlite_never_sees_it(
        tmp_path, fixture_db, monkeypatch):
    root = tmp_path / LONG
    env = make_env(tmp_path, fixture_db, root=root)
    assert len(str(env.layout.base / "snapshots" / "explorer-1.sqlite3")) > 260 or os.name != "nt"

    real_connect = sqlite3.connect
    seen = []

    def guarded(database, *a, **kw):
        seen.append(str(database))
        assert "Universität" not in str(database), "SQLite was handed a shared-folder path"
        return real_connect(database, *a, **kw)

    monkeypatch.setattr(sqlite3, "connect", guarded)
    env.write_changeset(210, [{"op": "archive_field", "field_id": env.uid("f:notes")}],
                        user="Müller Jürgen", author="Müller Jürgen")
    report = cycle(env)
    assert report.exit_code == 0, report.render()
    touch_master(env)
    assert cycle(env).exit_code == 0
    assert seen  # the guard was really in place
    state = read_current(env.layout, env.public)
    assert state.ok and state.manifest["seq"] == 2
    assert os.path.exists(extended_path(root) / "EU-Data-Explorer" / "manifest.json")
