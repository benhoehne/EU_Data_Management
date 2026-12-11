"""End-to-end test of the Python side of the G7 loop (synthetic data, real matching hooks).

import exports -> cycle (ingest PI changesets, generate candidates, publish) -> snapshot shows an
open candidate -> second user accepts -> next cycle merges -> portal import leaves user data alone
-> undo restores the state -> recovery from the snapshot rebuilds the user data.
"""
import copy
import json
import os
import sqlite3
import uuid

from ops_support import cs_id, make_env

from portal_sync.domain.entities import EntityType
from portal_sync.ops.cycle import run_cycle
from portal_sync.ops.layout import read_current
from portal_sync.ops.matching_hooks import load_hooks
from portal_sync.ops.recover import recover_from_snapshot
from portal_sync.persistence import database
from portal_sync.publishing.fixture import extended_path
from portal_sync.services.ingest import ingest_payload

LONG = ("Universität Beispiel Team Library - General/02-External/6-2-Sharing Area/"
        "04-Advice/06-Funding/01-Coordination_Portal_Example/"
        + "Zusätzlicher Ordner mit langem Namen zur Prüfung der Pfadlänge Nummer 1/" * 2)
USER_TABLES = ("field_definitions", "entity_field_values", "match_candidates", "merge_log")
F_NOTES, F_ONLY_A, F_ONLY_B = (str(uuid.UUID(int=n, version=4)) for n in (11, 12, 13))


def export(*records):
    return {"proposalList": {"odsOrganisationProposal": [copy.deepcopy(r) for r in records]}}


REC_A = {"internalId": "E2E-1", "businessIdentifier": "SEP-9000001", "acronym": "SOLARNET",
         "title": "Solar grid integration for rural networks", "status": "DRAFT",
         "call": "HORIZON-E2E-2026", "topic": "HORIZON-E2E-2026-01",
         "callClosureDate": "2026-09-15", "requestedEcContribution": 400000}
REC_B = {"internalId": "E2E-2", "businessIdentifier": "SEP-9000002", "acronym": "SOLARNET-II",
         "title": "Solar grid integration for rural networks", "status": "SUBMITTED",
         "call": "HORIZON-E2E-2026", "topic": "HORIZON-E2E-2026-01",
         "callClosureDate": "2026-09-15", "requestedEcContribution": 400000}


def run_import(env, *records):
    engine = database.make_engine(env.master)
    try:
        with database.make_session_factory(engine)() as session:
            return ingest_payload(session, EntityType.PROPOSALS, export(*records), env.cfg)
    finally:
        engine.dispose()


def cycle(env):
    report = run_cycle(env.cfg, hooks=load_hooks(), **env.kwargs())
    assert report.exit_code == 0, report.render()
    return report


def local_snapshot(env, name="snap.sqlite3"):
    """Copy the published snapshot from the (long) shared path to a local file and open it."""
    state = read_current(env.layout, env.public)
    assert state.ok
    local = env.tmp / name
    local.write_bytes(extended_path(env.layout.snapshot_path(state.manifest["snapshot"]))
                      .read_bytes())
    con = sqlite3.connect(local)
    con.row_factory = sqlite3.Row
    return con


def dump(con, table):
    return sorted(map(tuple, con.execute(f"SELECT * FROM {table}").fetchall()), key=repr)


def values(con):
    return {(r[0], r[1]): (r[2], r[3]) for r in con.execute(
        "SELECT entity_id, field_id, value, value_version FROM entity_field_values")}


def ids(env):
    con = env.db()
    try:
        return {r[0]: r[1] for r in con.execute("SELECT internal_id, id FROM proposals")}
    finally:
        con.close()


def aliases(env):
    con = env.db()
    try:
        return sorted(con.execute(
            "SELECT entity_type, entity_id, alias_kind, alias_value FROM entity_aliases"))
    finally:
        con.close()


def empty_master(tmp_path):
    path = tmp_path / "empty.sqlite3"
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    engine.dispose()
    return path


def build_to_candidate(tmp_path):
    env = make_env(tmp_path, empty_master(tmp_path), root=tmp_path / LONG)
    run_import(env, REC_A)
    run_import(env, REC_B)  # second export; A is no longer part of it (renamed acronym)
    con = env.db()
    pi = con.execute("SELECT id FROM field_definitions WHERE entity_type='proposal' "
                     "AND key='pi'").fetchone()[0]
    con.close()
    a, b = ids(env)["E2E-1"], ids(env)["E2E-2"]

    def define(field_id, key):
        return {"op": "define_field", "field_id": field_id, "entity_type": "proposal",
                "key": key, "label": key, "type": "text"}

    def setv(entity, field_id, value):
        return {"op": "set_value", "entity_type": "proposal", "entity_id": entity,
                "field_id": field_id, "base_value_version": 0, "value": value}

    env.write_changeset(1, [
        define(F_NOTES, "notes"), define(F_ONLY_A, "only_a"), define(F_ONLY_B, "only_b"),
        setv(a, pi, "Beispiel, Eva"), setv(b, pi, "Beispiel, Eva"),
        setv(a, F_NOTES, "notes of A"), setv(b, F_NOTES, "notes of B"),
        setv(a, F_ONLY_A, "only on A"), setv(b, F_ONLY_B, "only on B"),
    ], author="alice", created="2026-04-01T10:00:00Z")
    report = cycle(env)
    assert next(p for p in report.phases if p.number == 1).status == "ok", report.render()
    snap = local_snapshot(env)
    cands = snap.execute("SELECT * FROM match_candidates").fetchall()
    assert len(cands) == 1
    cand = cands[0]
    assert cand["kind"] == "same_proposal" and cand["status"] == "open"
    assert {cand["left_id"], cand["right_id"]} == {a, b}
    assert snap.execute("SELECT status FROM applied_changesets WHERE changeset_id=?",
                        (cs_id(1),)).fetchone()[0] == "applied"
    pre_merge = values(snap)
    snap.close()
    return env, {"a": a, "b": b, "pi": pi, "cand": cand["id"], "pre_merge": pre_merge,
                 "aliases": aliases(env)}


def decide(env, n, cand, *, user="bob", base="open", decision="accept"):
    env.write_changeset(n, [{"op": "decide_match", "candidate_id": cand, "decision": decision,
                             "base_status": base}],
                        author=user, created=f"2026-04-02T10:0{n % 10}:00Z")


def test_g7_loop_merge_import_undo(tmp_path):
    env, ctx = build_to_candidate(tmp_path)
    a, b, cand = ctx["a"], ctx["b"], ctx["cand"]
    decide(env, 2, cand)
    cycle(env)

    snap = local_snapshot(env)
    status = snap.execute("SELECT status, decided_by FROM match_candidates WHERE id=?",
                          (cand,)).fetchone()
    assert tuple(status) == ("accepted", "bob")
    log = snap.execute("SELECT * FROM merge_log").fetchall()
    assert len(log) == 1 and log[0]["undone_at"] is None and log[0]["candidate_id"] == cand
    survivor, absorbed = log[0]["survivor_id"], log[0]["merged_id"]
    assert {survivor, absorbed} == {a, b}
    assert snap.execute("SELECT merged_into FROM proposals WHERE id=?",
                        (absorbed,)).fetchone()[0] == survivor
    merged = values(snap)
    # every user value of both records is still there: moved to the survivor, the collision
    # (notes) keeps the survivor's value and is logged
    survivor_notes = "notes of A" if survivor == a else "notes of B"
    assert merged[(survivor, F_NOTES)][0] == survivor_notes
    assert merged[(survivor, F_ONLY_A)][0] == "only on A"
    assert merged[(survivor, F_ONLY_B)][0] == "only on B"
    assert merged[(survivor, ctx["pi"])][0] == "Beispiel, Eva"
    # only the colliding value stays behind on the absorbed record; the identical PI row is
    # removed (the survivor holds it; the merge log keeps the row for undo)
    assert {k[1] for k in merged if k[0] == absorbed} == {F_NOTES}
    conflict = snap.execute("SELECT * FROM edit_log WHERE op='merge_field_conflict'").fetchall()
    assert len(conflict) == 1 and conflict[0]["field_id"] == F_NOTES
    assert conflict[0]["old_value"] == survivor_notes
    assert conflict[0]["new_value"] == ("notes of B" if survivor == a else "notes of A")
    merge_id = log[0]["id"]
    snap.close()

    # a decision on the already decided candidate is a conflict visible to its author
    decide(env, 3, cand, user="carol")
    cycle(env)
    snap_c = local_snapshot(env, "snap-conflict.sqlite3")
    row = snap_c.execute("SELECT status, results_json FROM applied_changesets "
                         "WHERE changeset_id=?", (cs_id(3),)).fetchone()
    assert row["status"] == "conflict"
    result = json.loads(row["results_json"])
    assert result[0]["status"] == "conflict" and "already accepted" in result[0]["reason"]
    assert snap_c.execute("SELECT COUNT(*) FROM merge_log").fetchone()[0] == 1
    snap_c.close()

    # a later portal import with changed data leaves the user fields alone
    changed_a, changed_b = copy.deepcopy(REC_A), copy.deepcopy(REC_B)
    changed_a["title"] += " (retitled by the portal)"
    changed_b["status"] = "GRANTED"
    outcome = run_import(env, changed_a, changed_b)
    assert outcome.changed == 2
    con = env.db()
    assert {(r[0], r[1]): (r[2], r[3]) for r in con.execute(
        "SELECT entity_id, field_id, value, value_version FROM entity_field_values")} == merged
    assert con.execute("SELECT merged_into FROM proposals WHERE id=?",
                       (absorbed,)).fetchone()[0] == survivor
    con.close()
    cycle(env)  # publishes the portal change and regenerates candidates without re-opening it
    snap_i = local_snapshot(env, "snap-import.sqlite3")
    assert [r["status"] for r in snap_i.execute("SELECT status FROM match_candidates")] == [
        "accepted"]
    snap_i.close()

    # undo restores the user state exactly
    env.write_changeset(4, [{"op": "undo_merge", "merge_id": merge_id}], author="dave",
                        created="2026-04-03T10:00:00Z")
    cycle(env)
    snap_u = local_snapshot(env, "snap-undo.sqlite3")
    assert values(snap_u) == ctx["pre_merge"]
    assert snap_u.execute("SELECT COUNT(*) FROM proposals WHERE merged_into IS NOT NULL"
                          ).fetchone()[0] == 0
    undone = snap_u.execute("SELECT undone_by FROM merge_log").fetchone()
    assert undone[0] == "dave"
    assert aliases(env) == ctx["aliases"]
    # the pair is not suggested again right after the undo (decision: rejected, no new candidate)
    assert [r["status"] for r in snap_u.execute("SELECT status FROM match_candidates")] == [
        "rejected"]
    assert snap_u.execute("SELECT status FROM applied_changesets WHERE changeset_id=?",
                          (cs_id(4),)).fetchone()[0] == "applied"
    snap_u.close()


def test_recover_from_snapshot_rebuilds_user_data(tmp_path):
    env, ctx = build_to_candidate(tmp_path)
    decide(env, 2, ctx["cand"])
    cycle(env)
    state = read_current(env.layout, env.public)
    snapshot = env.layout.snapshot_path(state.manifest["snapshot"])

    rebuilt = tmp_path / "rebuilt" / "portal.sqlite3"
    cfg2 = env.cfg.model_copy(deep=True)
    cfg2.database.path = str(rebuilt)
    result = recover_from_snapshot(cfg2, snapshot, backup_dir=tmp_path / "rb")
    assert result.verified_manifest is not None
    assert os.path.isfile(rebuilt)

    old, new = env.db(), sqlite3.connect(rebuilt)
    try:
        for table in USER_TABLES:
            assert dump(new, table) == dump(old, table), table
        assert dump(new, "match_candidates")[0]  # not vacuous
        assert new.execute("SELECT COUNT(*) FROM merge_log").fetchone()[0] == 1
    finally:
        old.close()
        new.close()
