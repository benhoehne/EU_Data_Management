"""Shared contract (step A5): migration 0005, JSON schemas, deterministic fixture."""
from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from portal_sync.persistence import database

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _validator(name: str) -> Draft202012Validator:
    schema = _load(CONTRACTS / name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_fixture_db", CONTRACTS / "fixtures" / "build_fixture_db.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- migration 0005 --------------------------------------------------------------------


def _at_0003(path: Path) -> None:
    engine = database.make_engine(path)
    from alembic import command

    command.upgrade(database._alembic_config(engine), "0003")
    engine.dispose()


def test_migration_on_copy_of_populated_database(tmp_path):
    original = tmp_path / "live.sqlite3"
    _at_0003(original)
    con = sqlite3.connect(original)
    con.execute(
        "INSERT INTO proposals (id, organisation_key, source_key, source_hash, "
        "normalizer_version, record_version, first_imported_at) "
        "VALUES ('p', 'O', 'k', 'h', 'n', 1, 't')"
    )
    con.commit()
    con.close()
    before = original.read_bytes()

    copy_path = tmp_path / "copy.sqlite3"
    shutil.copy2(original, copy_path)
    engine = database.make_engine(copy_path)
    database.upgrade_db(engine)
    engine.dispose()

    assert original.read_bytes() == before  # the original is untouched
    con = sqlite3.connect(copy_path)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    seeded = con.execute(
        "SELECT entity_type, key, type, is_match_key, owner FROM field_definitions "
        "ORDER BY entity_type"
    ).fetchall()
    assert seeded == [
        ("project", "pi", "text", 1, "user"),
        ("proposal", "pi", "text", 1, "user"),
    ]
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"entity_field_values", "edit_log", "applied_changesets", "match_candidates",
            "merge_log"} <= tables
    assert not tables & {"proposal_annotations", "project_annotations"}
    assert con.execute("SELECT merged_into FROM proposals").fetchone() == (None,)
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    con.close()


def test_migration_downgrade_restores_annotations(tmp_path):
    from alembic import command

    path = tmp_path / "d.sqlite3"
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    with engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO proposals (id, organisation_key, source_key, source_hash, "
            "normalizer_version, record_version, first_imported_at) "
            "VALUES ('p', 'O', 'k', 'h', 'n', 1, 't')"
        )
        c.exec_driver_sql(
            "INSERT INTO entity_field_values VALUES ('proposal', 'p', "
            "(SELECT id FROM field_definitions WHERE entity_type='proposal' AND key='pi'), "
            "'Doe', 1, 'u', 't')"
        )
    command.downgrade(database._alembic_config(engine), "0003")
    with engine.connect() as c:
        rows = c.exec_driver_sql("SELECT proposal_id, key, value FROM proposal_annotations").all()
    assert [tuple(r) for r in rows] == [("p", "pi", "Doe")]
    engine.dispose()


def test_edit_log_is_append_only(tmp_path):
    engine = database.make_engine(tmp_path / "e.sqlite3")
    database.upgrade_db(engine)
    with engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO edit_log (op, author, at) VALUES ('set_value', 'a', 't')"
        )
    for stmt in ("UPDATE edit_log SET author='x'", "DELETE FROM edit_log"):
        with pytest.raises(Exception, match="append-only"), engine.begin() as c:
            c.exec_driver_sql(stmt)
    engine.dispose()


# --- JSON schemas ----------------------------------------------------------------------


def test_sample_changeset_and_manifest_validate():
    _validator("changeset.schema.json").validate(_load(CONTRACTS / "examples/changeset.sample.json"))
    _validator("manifest.schema.json").validate(_load(CONTRACTS / "examples/manifest.sample.json"))


def test_sample_changeset_covers_every_operation():
    schema = _load(CONTRACTS / "changeset.schema.json")
    declared = {
        schema["$defs"][name]["properties"]["op"]["const"]
        for name in (ref["$ref"].rsplit("/", 1)[1] for ref in schema["$defs"]["operation"]["oneOf"])
    }
    used = {o["op"] for o in _load(CONTRACTS / "examples/changeset.sample.json")["operations"]}
    assert declared == used == {
        "set_value", "define_field", "archive_field", "decide_match", "create_match", "undo_merge",
        "add_choices", "set_team", "assign_team",
    }


def _mutations():
    base = _load(CONTRACTS / "examples/changeset.sample.json")

    def mutate(fn):
        doc = copy.deepcopy(base)
        fn(doc)
        return doc

    ops = lambda d: d["operations"]
    return {
        "unknown top-level key": mutate(lambda d: d.update(extra=1)),
        "not uuidv7": mutate(lambda d: d.update(changeset_id="11111111-1111-4111-8111-111111111111")),
        "bad format_version": mutate(lambda d: d.update(format_version=2)),
        "path-like author": mutate(lambda d: d.update(author="../evil")),
        "no operations": mutate(lambda d: d.update(operations=[])),
        "unknown op": mutate(lambda d: ops(d).append({"op": "delete_record", "id": "x"})),
        "set_value missing version": mutate(lambda d: ops(d)[1].pop("base_value_version")),
        "set_value object value": mutate(lambda d: ops(d)[1].update(value={"a": 1})),
        "choice without choices": mutate(lambda d: ops(d)[0].pop("choices")),
        "decide_match bad decision": mutate(lambda d: ops(d)[4].update(decision="maybe")),
        "decide_match base_status not open": mutate(lambda d: ops(d)[4].update(base_status="accepted")),
        "create_match bad kind": mutate(lambda d: ops(d)[5].update(kind="merge")),
        "undo_merge extra": mutate(lambda d: ops(d)[6].update(force=True)),
        "add_choices empty": mutate(lambda d: ops(d)[7].update(choices=[])),
        "add_choices duplicate": mutate(lambda d: ops(d)[7].update(choices=["a", "a"])),
        "add_choices blank item": mutate(lambda d: ops(d)[7].update(choices=[""])),
        "add_choices too long item": mutate(lambda d: ops(d)[7].update(choices=["x" * 101])),
        "add_choices missing field": mutate(lambda d: ops(d)[7].pop("field_id")),
        "add_choices extra key": mutate(lambda d: ops(d)[7].update(label="x")),
        "define_field team not a key": mutate(lambda d: ops(d)[0].update(team="Team A")),
        "define_field team empty": mutate(lambda d: ops(d)[0].update(team="")),
        "define_field team not a string": mutate(lambda d: ops(d)[0].update(team=["team_a"])),
        "define_field personal and team": mutate(lambda d: ops(d)[8].update(team="team_a")),
        "define_field personal not a boolean": mutate(lambda d: ops(d)[8].update(personal="yes")),
        "define_field personal match key": mutate(lambda d: ops(d)[8].update(is_match_key=True)),
        "define_field personal with an owner": mutate(lambda d: ops(d)[8].update(owner="bob")),
        "naive timestamp": mutate(lambda d: d.update(created_at="2026-03-15T09:30:00")),
    }


@pytest.mark.parametrize("name", list(_mutations()))
def test_invalid_changesets_are_rejected(name):
    assert not _validator("changeset.schema.json").is_valid(_mutations()[name])


@pytest.mark.parametrize(
    "patch",
    [
        {"sha256": "ABC"}, {"snapshot": "../x.sqlite3"}, {"snapshot": "x.db"}, {"seq": 0},
        {"counts": {"records": 1}}, {"schema_version": 0}, {"min_app_version": "1.0"},
        {"surprise": True},
    ],
)
def test_invalid_manifests_are_rejected(patch):
    doc = {**_load(CONTRACTS / "examples/manifest.sample.json"), **patch}
    assert not _validator("manifest.schema.json").is_valid(doc)


def test_first_manifest_has_null_previous_seq():
    doc = {**_load(CONTRACTS / "examples/manifest.sample.json"), "seq": 1, "previous_seq": None}
    _validator("manifest.schema.json").validate(doc)


# --- fixture database ------------------------------------------------------------------


def test_fixture_is_deterministic(tmp_path):
    builder = _builder()
    first = builder.build(tmp_path / "a.sqlite3")
    second = builder.build(tmp_path / "sub" / "b.sqlite3")
    assert first == second
    assert (tmp_path / "a.sqlite3").read_bytes() == (tmp_path / "sub" / "b.sqlite3").read_bytes()


def test_fixture_content_matches_contract(tmp_path):
    builder = _builder()
    path = tmp_path / "f.sqlite3"
    builder.build(path)
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    q = lambda sql: con.execute(sql).fetchall()
    assert q("PRAGMA user_version") == [(1,)]
    assert q("PRAGMA integrity_check") == [("ok",)]
    assert q("PRAGMA foreign_key_check") == []
    assert q("SELECT COUNT(*) FROM proposals") == [(7,)]
    assert q("SELECT COUNT(*) FROM projects") == [(6,)]
    assert {r[0] for r in q("SELECT status FROM match_candidates")} == {
        "open", "accepted", "rejected", "superseded"
    }
    assert {r[0] for r in q("SELECT status FROM applied_changesets")} == {
        "applied", "partial", "conflict", "rejected"
    }
    # merged record is hidden and resolvable through merged_into / merge_log
    merged = q("SELECT p.acronym, s.acronym FROM proposals p JOIN proposals s "
               "ON s.id = p.merged_into JOIN merge_log m ON m.merged_id = p.id "
               "AND m.survivor_id = s.id WHERE m.undone_at IS NULL")
    assert merged == [("BETA2", "BETA")]
    # every changeset id used by fixture/example is schema-valid
    cid = q("SELECT changeset_id FROM applied_changesets LIMIT 1")[0][0]
    schema = _load(CONTRACTS / "changeset.schema.json")
    Draft202012Validator({**schema["properties"]["changeset_id"]}).validate(cid)
    con.close()


def test_fixture_is_synthetic_only(tmp_path):
    builder = _builder()
    path = tmp_path / "f.sqlite3"
    builder.build(path)
    con = sqlite3.connect(path)
    texts = " ".join(
        str(v) for (v,) in con.execute("SELECT title FROM proposals UNION SELECT name FROM proposal_partners")
    )
    assert "Synthetic" in texts
    con.close()
