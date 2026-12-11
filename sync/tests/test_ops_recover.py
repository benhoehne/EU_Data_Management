"""Recovery, status, migration 0006 and the CLI surface (A6, A8)."""
import importlib
import json
import os
import shutil
import sqlite3

import pytest
from test_ops_publish import cycle, touch_master
from typer.testing import CliRunner

from portal_sync.cli import app
from portal_sync.errors import RecoveryError
from portal_sync.ops import contract
from portal_sync.ops.contract import PUBLISHED_TABLES
from portal_sync.ops.layout import read_current
from portal_sync.ops.matching_hooks import MatchingHooks
from portal_sync.ops.recover import recover_from_snapshot
from portal_sync.ops.status import collect_status, format_status
from portal_sync.persistence import database


def dump(path, snapshot_cols):
    con = sqlite3.connect(path)
    result = {}
    try:
        for table in PUBLISHED_TABLES:
            cols = [c for c in snapshot_cols[table]]
            rows = con.execute(f'SELECT {", ".join(cols)} FROM {table}').fetchall()
            result[table] = sorted(rows, key=repr)
    finally:
        con.close()
    return result


def snapshot_columns(path):
    con = sqlite3.connect(path)
    try:
        return {t: [r[1] for r in con.execute(f"PRAGMA table_info({t})")]
                for t in PUBLISHED_TABLES}
    finally:
        con.close()


def prepared(env):
    pi = env.db().execute(
        "SELECT id FROM field_definitions WHERE entity_type='proposal' AND key='pi'").fetchone()[0]
    env.write_changeset(300, [
        {"op": "define_field", "field_id": "7d4f0c1e-8a52-4b3a-9c61-2f0e5a7b9d10",
         "entity_type": "proposal", "key": "budget", "label": "Budget", "type": "number"},
        {"op": "set_value", "entity_type": "proposal", "entity_id": env.uid("p4"),
         "field_id": pi, "base_value_version": 1, "value": "Recovered, Pi"},
    ])
    assert cycle(env).exit_code == 0
    return env.layout.snapshot_path(read_current(env.layout, env.public).manifest["snapshot"])


def test_recover_restores_user_data_matches_merges_and_links(env):
    snapshot = prepared(env)
    columns = snapshot_columns(snapshot)
    before = dump(env.master, columns)
    assert before["merge_log"] and before["match_candidates"] and before["proposal_project_links"]
    os.unlink(env.master)

    result = recover_from_snapshot(env.cfg, snapshot)
    assert result.verified_manifest["seq"] == 1
    assert any(n.startswith("upgraded schema from a new database to ") for n in result.notes)
    assert dump(env.master, columns) == before
    # teams (contract v1.3) are published and restored too, with the field assignment
    con = env.db()
    assert con.execute("SELECT key FROM teams ORDER BY key").fetchall() == [("team_a",), ("team_b",)]
    assert con.execute("SELECT COUNT(*) FROM team_members").fetchone() == (3,)
    assert con.execute("SELECT key FROM field_definitions WHERE team_key='team_a'").fetchall() == [
        ("review_state",)]
    # personal fields (contract v1.4) come back with their owner
    assert con.execute("SELECT key, owner_user FROM field_definitions "
                       "WHERE owner_user IS NOT NULL").fetchall() == [("alice_todo", "alice")]
    con.close()
    # source_hash is published and restored (the raw payload column exists again, empty)
    con = env.db()
    assert con.execute("SELECT COUNT(*) FROM proposals WHERE source_hash=''").fetchone()[0] == 0
    # the new master continues the publication chain instead of tripping the preflight
    assert con.execute("SELECT seq, status FROM publish_log").fetchall() == [(1, "published")]
    con.close()
    touch_master(env)
    report = cycle(env)
    assert report.exit_code == 0, report.render()
    assert read_current(env.layout, env.public).manifest["seq"] == 2
    # inbox changesets that were already applied are no-ops after recovery
    path = env.write_changeset(300, [{"op": "archive_field", "field_id": env.uid("f:notes")}])
    assert cycle(env).exit_code == 0 and not path.exists()


def test_recover_refuses_to_overwrite_without_force_and_keeps_a_backup(env):
    snapshot = prepared(env)
    with pytest.raises(RecoveryError, match="--force"):
        recover_from_snapshot(env.cfg, snapshot)
    recover_from_snapshot(env.cfg, snapshot, force=True)
    assert [p.name for p in (env.master.parent / "backup").iterdir()] == [
        "portal-before-recover.sqlite3"]


def test_recover_rejects_a_snapshot_that_differs_from_the_signed_manifest(env):
    snapshot = prepared(env)
    data = bytearray(snapshot.read_bytes())
    data[-1] ^= 0xFF
    snapshot.write_bytes(bytes(data))
    os.unlink(env.master)
    with pytest.raises(RecoveryError, match="checksum"):
        recover_from_snapshot(env.cfg, snapshot)
    assert not env.master.exists()


def test_recover_from_a_loose_copy_warns_that_it_is_unverified(env, tmp_path):
    snapshot = prepared(env)
    loose = tmp_path / "loose" / "copy.sqlite3"
    loose.parent.mkdir()
    shutil.copy(snapshot, loose)
    os.unlink(env.master)
    result = recover_from_snapshot(env.cfg, loose)
    assert result.verified_manifest is None
    assert any("NOT verified" in n for n in result.notes)
    # without a recorded manifest the next cycle stops and points to recover
    assert cycle(env).exit_code == 30


def test_recover_rejects_corrupt_or_newer_snapshots(env, tmp_path):
    bad = tmp_path / "bad.sqlite3"
    bad.write_bytes(b"this is not a database" * 100)
    os.unlink(env.master)
    with pytest.raises(Exception):  # noqa: B017 - sqlite error or RecoveryError, never a master
        recover_from_snapshot(env.cfg, bad)
    assert not env.master.exists()
    newer = tmp_path / "newer.sqlite3"
    con = sqlite3.connect(newer)
    con.execute("CREATE TABLE t(x)")
    con.execute("PRAGMA user_version = 9")
    con.commit()
    con.close()
    with pytest.raises(RecoveryError, match="newer"):
        recover_from_snapshot(env.cfg, newer)


# ---------------------------------------------------------------- status -----------------------
def test_status_on_the_fixture(env):
    prepared(env)
    env.write_changeset(301, [{"op": "archive_field", "field_id": env.uid("f:notes")}],
                        author="zed")
    engine = database.make_readonly_engine(env.master)
    with database.make_session_factory(engine)() as session:
        data = collect_status(session, env.layout)
    engine.dispose()
    assert data["last_publish"][0] == 1
    assert data["inbox"] == {"files": 1, "already_ingested": 0}
    kinds = {s["kind"]: s for s in data["open_suggestions"]}
    assert kinds["same_proposal"]["with_pi"] == 1  # p2 and p3 both have a PI
    # prepared() gave p4 a PI, so the p1/p4 resubmission pair now has PI on both sides
    assert kinds["resubmission"] == {"kind": "resubmission", "open": 1, "with_pi": 1,
                                     "without_pi": 0}
    assert data["pi_coverage"] == (3, 6)  # PI on p1, p2, p4; six visible proposals (p3 is merged away, p7 other org)
    assert data["app_versions"] == [("0.1.0", 1)]
    assert data["changeset_problems"] == {"partial": 1, "conflict": 1, "rejected": 1}
    text = format_status(data)
    assert "last publish:  seq 1" in text and "PI coverage" in text


def test_cli_status_and_recover_guard(env, tmp_path):
    prepared(env)
    config = tmp_path / "config.toml"
    config.write_text(
        f'[portal]\norganisation_id = "SYNTH_ORG"\n[database]\npath = "{env.master.as_posix()}"\n'
        f'[shared]\nroot = "{env.layout.root.as_posix()}"\n'
        f'signing_key = "{(tmp_path / "keys" / "minisign.key").as_posix()}"\n',
        encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(app, ["status", "--config", str(config)])
    assert result.exit_code == 0 and "last publish:  seq 1" in result.output
    result = runner.invoke(app, ["recover", "--from-snapshot", "x.sqlite3", "--config", str(config)])
    assert result.exit_code == RecoveryError.exit_code
    result = runner.invoke(app, ["cycle", "--until", "99", "--config", str(config)])
    assert result.exit_code == 2


# ---------------------------------------------------------------- migration / contract ---------
def test_migration_0006_upgrades_and_downgrades_a_copy(env, tmp_path):
    copy = tmp_path / "copy.sqlite3"
    shutil.copy(env.master, copy)
    before = copy.read_bytes()
    from alembic import command

    engine = database.make_engine(copy)
    config = database._alembic_config(engine)
    command.downgrade(config, "0005")
    con = sqlite3.connect(copy)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    cols = {r[1] for r in con.execute("PRAGMA table_info(applied_changesets)")}
    con.close()
    assert "publish_log" not in tables and "app_version" not in cols
    database.upgrade_db(engine)
    engine.dispose()
    con = sqlite3.connect(copy)
    assert con.execute("SELECT COUNT(*) FROM applied_changesets").fetchone()[0] == 5
    con.close()
    assert env.master.read_bytes() == before  # the original was never touched


def test_contract_version_constant_matches_the_migration():
    module = importlib.import_module(
        "portal_sync.persistence.migrations.versions.0005_user_fields_contract")
    assert module.CONTRACT_SCHEMA_VERSION == contract.CONTRACT_SCHEMA_VERSION


def test_published_whitelist_covers_the_documented_contract_tables():
    schema = (contract.contracts_dir() / "schema.md").read_text(encoding="utf-8")
    for table in PUBLISHED_TABLES:
        assert f"`{table}`" in schema, table


def test_pipeline_hooks_default_is_noop(env):
    report = cycle(env, hooks=MatchingHooks())
    assert "no-op" in next(p for p in report.phases if p.number == 3).detail
    assert json.loads(env.layout.manifest.read_text())["seq"] == 1


def test_recover_then_reimport_of_the_same_portal_data_bumps_no_version(tmp_path, example_config):
    """build master -> publish snapshot -> recover -> same portal fixture: nothing changed."""
    from conftest import load_fixture
    from sqlalchemy import text

    from portal_sync.domain.entities import EntityType
    from portal_sync.ops.build import build_snapshot
    from portal_sync.services.ingest import ingest_payload

    master = tmp_path / "master.sqlite3"
    engine = database.make_engine(master)
    database.upgrade_db(engine)
    payloads = {EntityType.PROPOSALS: load_fixture("proposals.json")}
    with database.make_session_factory(engine)() as session:
        first = ingest_payload(session, EntityType.PROPOSALS, payloads[EntityType.PROPOSALS],
                               example_config)
        assert first.new > 0
        versions = session.execute(text(
            "SELECT id, record_version, source_hash FROM proposals ORDER BY id")).all()
    engine.dispose()
    assert all(row[2] for row in versions)

    built = build_snapshot(master, tmp_path / "snap" / "explorer-1.sqlite3")
    master.unlink()
    example_config.database.path = str(master)
    recover_from_snapshot(example_config, built.path)

    engine = database.make_engine(master)
    with database.make_session_factory(engine)() as session:
        again = ingest_payload(session, EntityType.PROPOSALS, payloads[EntityType.PROPOSALS],
                               example_config)
        assert (again.new, again.changed, again.unchanged) == (0, 0, first.new)
        assert session.execute(text(
            "SELECT id, record_version, source_hash FROM proposals ORDER BY id")).all() == versions
        assert session.execute(text("SELECT COUNT(*) FROM change_events WHERE change_type "
                                    "NOT IN ('new')")).scalar() == 0
    engine.dispose()
