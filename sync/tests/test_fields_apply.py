"""``portal-sync fields apply`` (contract v1.2): define / extend / refuse, dry run, guards."""
import json
import sqlite3
import uuid

import pytest
from ops_support import file_sha
from typer.testing import CliRunner

from portal_sync.cli import app
from portal_sync.errors import ConfigurationError, HandedOverError, LockError
from portal_sync.ops import fields_apply
from portal_sync.ops.fields_apply import run_fields_apply
from portal_sync.ops.handover import export_handover
from portal_sync.ops.lock import FileLock
from portal_sync.services.user_fields import FIELD_NS, deterministic_field_id

BASE = """
[[field]]
key = "status"
label = "Status"
type = "choice"
entity_types = ["proposal", "project"]
choices = ["Status A", "Status B"]

[[field]]
key = "reviewer"
label = "Reviewer"
type = "user"
entity_types = ["proposal"]
"""


def apply(env, tmp_path, body, dry_run=False, name="fields.toml"):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return run_fields_apply(env.cfg, path, dry_run=dry_run, lock_path=env.tmp / "cycle.lock",
                            work_root=env.tmp / "work")


def rows(env):
    con = env.db()
    con.row_factory = sqlite3.Row
    return {(r["entity_type"], r["key"]): r for r in con.execute(
        "SELECT * FROM field_definitions")}


def test_define_is_deterministic_and_logged(env, tmp_path):
    lines = apply(env, tmp_path, BASE)
    assert lines == ["proposal/status: defined", "project/status: defined",
                     "proposal/reviewer: defined"]
    fields = rows(env)
    row = fields[("proposal", "status")]
    assert row["id"] == deterministic_field_id("proposal", "status")
    assert json.loads(row["choices_json"]) == ["Status A", "Status B"]
    assert (row["created_by"], row["owner"], row["is_match_key"]) == ("operator", "user", 0)
    assert fields[("project", "status")]["id"] != row["id"]
    log = env.db().execute(
        "SELECT op, author, changeset_id FROM edit_log WHERE author='operator' ORDER BY id"
    ).fetchall()
    assert log == [("define_field", "operator", None)] * 3


def test_id_scheme_matches_the_seeded_pi_field(env):
    pi_id = rows(env)[("proposal", "pi")]["id"]
    assert pi_id == str(uuid.uuid5(FIELD_NS, "proposal:pi"))


def test_rerun_is_unchanged_and_writes_nothing(env, tmp_path):
    apply(env, tmp_path, BASE)
    lines = apply(env, tmp_path, BASE)
    assert lines == ["proposal/status: unchanged", "project/status: unchanged",
                     "proposal/reviewer: unchanged"]
    assert env.db().execute("SELECT COUNT(*) FROM edit_log WHERE author='operator'").fetchone()[0] == 3


def test_adds_missing_choices_and_updates_the_label(env, tmp_path):
    apply(env, tmp_path, BASE)
    body = BASE.replace('["Status A", "Status B"]', '["Status B", "Status C", "Status D"]') \
               .replace('label = "Status"', 'label = "Status (new)"')
    lines = apply(env, tmp_path, body)
    assert lines[0] == "proposal/status: choices +2, label 'Status' -> 'Status (new)'"
    assert lines[2] == "proposal/reviewer: unchanged"
    row = rows(env)[("proposal", "status")]
    assert json.loads(row["choices_json"]) == ["Status A", "Status B", "Status C", "Status D"]
    assert row["label"] == "Status (new)"


def test_existing_user_defined_choice_field_is_extended(env, tmp_path):
    body = ('[[field]]\nkey = "priority"\nlabel = "Priority"\ntype = "choice"\n'
            'entity_types = ["proposal"]\nchoices = ["urgent", "low"]\n')
    assert apply(env, tmp_path, body) == ["proposal/priority: choices +1"]
    row = rows(env)[("proposal", "priority")]
    assert json.loads(row["choices_json"]) == ["low", "medium", "high", "urgent"]
    assert row["created_by"] == "alice"  # the definition itself is kept


def test_type_mismatch_and_archived_write_nothing(env, tmp_path):
    before = rows(env)
    good = '[[field]]\nkey = "fresh"\nlabel = "Fresh"\ntype = "text"\nentity_types = ["proposal"]\n'
    mismatch = good + ('[[field]]\nkey = "notes"\nlabel = "Notes"\ntype = "number"\n'
                       'entity_types = ["proposal"]\n')
    with pytest.raises(ConfigurationError, match="proposal/notes: exists with type text"):
        apply(env, tmp_path, mismatch)
    archived = good + ('[[field]]\nkey = "legacy_tag"\nlabel = "Legacy tag"\ntype = "text"\n'
                       'entity_types = ["proposal"]\n')
    with pytest.raises(ConfigurationError, match="proposal/legacy_tag: field is archived"):
        apply(env, tmp_path, archived)
    assert rows(env).keys() == before.keys()  # 'fresh' was rolled back
    assert env.db().execute("SELECT COUNT(*) FROM edit_log WHERE author='operator'").fetchone()[0] == 0


def test_portal_column_key_is_refused(env, tmp_path):
    body = '[[field]]\nkey = "acronym"\nlabel = "A"\ntype = "text"\nentity_types = ["proposal"]\n'
    with pytest.raises(ConfigurationError, match="collides with a portal column"):
        apply(env, tmp_path, body)


def test_dry_run_prints_the_plan_and_writes_nothing(env, tmp_path):
    sha = file_sha(env.master)
    lines = apply(env, tmp_path, BASE, dry_run=True)
    assert lines[0] == "proposal/status: defined"
    assert file_sha(env.master) == sha
    assert not list((env.tmp / "work").glob("fields-*"))
    # a dry run reports errors like a real run
    bad = '[[field]]\nkey = "notes"\nlabel = "N"\ntype = "date"\nentity_types = ["proposal"]\n'
    with pytest.raises(ConfigurationError):
        apply(env, tmp_path, bad, dry_run=True)
    assert file_sha(env.master) == sha


@pytest.mark.parametrize("body, message", [
    ("not toml [", "not valid TOML"),
    ("", r"at least one \[\[field\]\]"),
    ('[[field]]\nkey = "Bad"\nlabel = "x"\ntype = "text"\nentity_types = ["proposal"]\n', "key must match"),
    ('[[field]]\nkey = "a"\nlabel = "x"\ntype = "enum"\nentity_types = ["proposal"]\n', "type must be one of"),
    ('[[field]]\nkey = "a"\nlabel = "x"\ntype = "choice"\nentity_types = ["proposal"]\n', "choices is required"),
    ('[[field]]\nkey = "a"\nlabel = "x"\ntype = "text"\nentity_types = ["proposal"]\nchoices = ["q"]\n', "only allowed for type choice"),
    ('[[field]]\nkey = "a"\nlabel = "x"\ntype = "choice"\nentity_types = ["proposal"]\nchoices = ["q", "q"]\n', "must be unique"),
    ('[[field]]\nkey = "a"\nlabel = "x"\ntype = "text"\nentity_types = ["org"]\n', "entity_types"),
    ('[[field]]\nkey = "a"\nlabel = "x"\ntype = "text"\nentity_types = ["proposal"]\nextra = 1\n', "unknown key 'extra'"),
    (('[[field]]\nkey = "a"\nlabel = "x"\ntype = "text"\nentity_types = ["proposal"]\n'
     '[[field]]\nkey = "a"\nlabel = "y"\ntype = "text"\nentity_types = ["project"]\n'), "appears twice"),
    ('[[field]]\nkey = "a"\nlabel = ""\ntype = "text"\nentity_types = ["proposal"]\n', "label must have"),
    ('[other]\nx = 1\n[[field]]\nkey = "a"\nlabel = "x"\ntype = "text"\nentity_types = ["proposal"]\n', "unknown top-level"),
])
def test_invalid_file_writes_nothing(env, tmp_path, body, message):
    sha = file_sha(env.master)
    # a valid first field must not be applied when a later one is invalid
    valid = '[[field]]\nkey = "ok"\nlabel = "Ok"\ntype = "text"\nentity_types = ["proposal"]\n'
    with pytest.raises(ConfigurationError, match=message) as info:
        apply(env, tmp_path, (valid if body.startswith("[[field]]") else "") + body)
    assert "\n" not in str(info.value)  # one clean line
    assert file_sha(env.master) == sha


def test_missing_file_is_a_configuration_error(env, tmp_path):
    with pytest.raises(ConfigurationError, match="cannot read fields file"):
        run_fields_apply(env.cfg, tmp_path / "nope.toml", lock_path=env.tmp / "cycle.lock")


def test_refused_on_a_handed_over_master_and_under_the_lock(env, tmp_path):
    export_handover(env.cfg, env.tmp / "usb" / "h.sqlite3", lock_path=env.tmp / "cycle.lock")
    sha = file_sha(env.master)
    with pytest.raises(HandedOverError) as info:
        apply(env, tmp_path, BASE)
    assert info.value.exit_code == 36
    with pytest.raises(HandedOverError):
        apply(env, tmp_path, BASE, dry_run=True)
    assert file_sha(env.master) == sha


def test_refused_while_another_run_holds_the_lock(env, tmp_path):
    lock = FileLock(env.tmp / "cycle.lock")
    lock.acquire()
    try:
        with pytest.raises(LockError):
            apply(env, tmp_path, BASE)
    finally:
        lock.release()
    assert ("proposal", "status") not in rows(env)


def test_cli_end_to_end_and_exit_codes(env, tmp_path, monkeypatch):
    monkeypatch.setattr(fields_apply, "resolve_local_path",
                        lambda p: env.tmp / str(p).replace("/", "_"))
    config = env.tmp / "config.toml"
    config.write_text(
        f'[portal]\norganisation_id = "SYNTH_ORG"\n[database]\npath = "{env.master.as_posix()}"\n',
        encoding="utf-8")
    file = tmp_path / "f.toml"
    file.write_text(BASE, encoding="utf-8")
    runner = CliRunner()
    res = runner.invoke(app, ["fields", "apply", str(file), "--dry-run", "--config", str(config)])
    assert res.exit_code == 0, res.output
    assert "dry-run: proposal/status: defined" in res.output and "nothing was written" in res.output
    assert ("proposal", "status") not in rows(env)
    res = runner.invoke(app, ["fields", "apply", str(file), "--config", str(config)])
    assert res.exit_code == 0 and "proposal/status: defined" in res.output
    assert ("proposal", "status") in rows(env)
    file.write_text("[[field]]\nkey = 'BAD'\n", encoding="utf-8")
    res = runner.invoke(app, ["fields", "apply", str(file), "--config", str(config)])
    assert res.exit_code == 2 and "Traceback" not in res.output and "error [CONFIGURATION]" in res.output


def test_ingest_sees_the_operator_field(env, tmp_path):
    """A field predefined by the operator is a normal field for changesets (same service)."""
    from test_ops_changesets import run_ingest, status_of, value
    apply(env, tmp_path, BASE)
    fid = deterministic_field_id("proposal", "status")
    env.write_changeset(130, [
        {"op": "add_choices", "field_id": fid, "choices": ["Status C"]},
        {"op": "set_value", "entity_type": "proposal", "entity_id": env.uid("p1"),
         "field_id": fid, "base_value_version": 0, "value": "Status C"},
    ])
    run_ingest(env)
    assert status_of(env, 130)[0] == "applied"
    assert value(env, "p1", fid)[0] == "Status C"


def test_example_file_is_valid():
    from pathlib import Path

    specs = fields_apply.load_fields_file(Path(__file__).resolve().parents[1] / "fields.example.toml")
    assert [s.key for s in specs] == ["status", "reviewer", "budget_note", "comment"]
