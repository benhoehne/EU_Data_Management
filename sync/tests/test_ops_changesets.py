"""Changeset ingest (A6): edge cases for the user-field operations and match plumbing."""
import json
import os
import time

import pytest
from ops_support import cs_id
from sqlalchemy import text

from portal_sync.ops import changesets
from portal_sync.ops.matching_hooks import MatchConflict, MatchingHooks, load_hooks
from portal_sync.persistence import database

NEW_FIELD = "7d4f0c1e-8a52-4b3a-9c61-2f0e5a7b9d10"


def run_ingest(env, hooks=None, quarantine_hours=24):
    engine = database.make_engine(env.master)
    try:
        with database.make_session_factory(engine)() as session:
            return changesets.ingest_inbox(
                session, env.layout, quarantine_hours=quarantine_hours,
                hooks=hooks or MatchingHooks())
    finally:
        engine.dispose()


def pi(env, key="p1"):
    return env.db().execute(
        "SELECT id FROM field_definitions WHERE entity_type='proposal' AND key='pi'").fetchone()[0]


def value(env, entity, field_id):
    return env.db().execute(
        "SELECT value, value_version, updated_by FROM entity_field_values "
        "WHERE entity_id=? AND field_id=?", (env.uid(entity), field_id)).fetchone()


def status_of(env, n):
    row = env.db().execute(
        "SELECT status, results_json FROM applied_changesets WHERE changeset_id=?",
        (cs_id(n),)).fetchone()
    if row is None:
        return None, None
    return row[0], json.loads(row[1]) if row[1] else None


def set_op(env, entity, field_id, base, val):
    return {"op": "set_value", "entity_type": "proposal", "entity_id": env.uid(entity),
            "field_id": field_id, "base_value_version": base, "value": val}


def test_set_value_applies_and_bumps_version(env):
    env.write_changeset(100, [set_op(env, "p1", pi(env), 2, "Muster, Erika")])
    result = run_ingest(env)
    assert result.files[0].status == "applied" and result.files[0].disposition == "archive"
    assert value(env, "p1", pi(env)) == ("Muster, Erika", 3, "carol")
    log = env.db().execute(
        "SELECT op, old_value, new_value, author FROM edit_log WHERE changeset_id=?",
        (cs_id(100),)).fetchall()
    assert log == [("set_value", "Mustermann, Erika", "Muster, Erika", "carol")]


def test_first_value_has_version_zero_base(env):
    prio = env.uid("f:priority")
    env.write_changeset(101, [set_op(env, "p5", prio, 0, "low")])
    run_ingest(env)
    assert value(env, "p5", prio)[:2] == ("low", 1)


def test_duplicate_and_conflict_copy_are_noops(env):
    path = env.write_changeset(102, [set_op(env, "p1", pi(env), 2, "X")])
    copy = path.with_name(path.stem + " -PC-NAME.json")
    copy.write_bytes(path.read_bytes())
    first = run_ingest(env)
    assert sorted(f.status for f in first.files) == ["applied", "duplicate"]
    assert value(env, "p1", pi(env))[1] == 3  # applied exactly once
    # a later run with the same file again: still a no-op
    again = run_ingest(env)
    assert [f.status for f in again.files] == ["duplicate", "duplicate"]
    assert value(env, "p1", pi(env))[1] == 3


def test_stale_base_with_another_value_is_held_but_same_value_is_a_noop(env):
    env.write_changeset(103, [set_op(env, "p1", pi(env), 1, "Other")], author="dave")
    env.write_changeset(104, [set_op(env, "p1", pi(env), 1, "Mustermann, Erika")], author="erin",
                        created="2026-04-01T10:05:00Z")
    run_ingest(env)
    assert value(env, "p1", pi(env))[:2] == ("Mustermann, Erika", 2)  # untouched
    status, results = status_of(env, 103)
    assert status == "partial" and results[0]["status"] == "held"
    assert "base_value_version 1 != current 2" in results[0]["reason"]
    held = env.db().execute(
        "SELECT author, held_value, base_value_version, current_value, current_version, status "
        "FROM held_operations").fetchall()
    assert held == [("dave", "Other", 1, "Mustermann, Erika", 2, "open")]
    assert status_of(env, 104)[0] == "applied"
    assert status_of(env, 104)[1][0]["status"] == "noop"


def test_partial_status_when_only_some_operations_conflict(env):
    env.write_changeset(105, [set_op(env, "p1", env.uid("f:priority"), 1, "urgent"),
                              set_op(env, "p4", env.uid("f:notes"), 0, "fresh note")])
    run_ingest(env)
    assert status_of(env, 105)[0] == "partial"
    assert value(env, "p4", env.uid("f:notes"))[0] == "fresh note"


def test_merged_target_is_redirected_to_the_survivor(env):
    # p3 was merged into p2 in the fixture; p2's PI has version 1
    env.write_changeset(106, [set_op(env, "p3", pi(env), 1, "Beispiel, Max Prof.")])
    run_ingest(env)
    assert value(env, "p2", pi(env))[:2] == ("Beispiel, Max Prof.", 2)
    detail = env.db().execute(
        "SELECT detail_json FROM edit_log WHERE changeset_id=?", (cs_id(106),)).fetchone()[0]
    assert json.loads(detail) == {"redirected_from": env.uid("p3")}


def test_invalid_values_and_unknown_targets_are_conflicts(env):
    prio = env.uid("f:priority")
    ops = [
        set_op(env, "p1", prio, 1, "urgent"),                       # not a choice
        set_op(env, "p1", pi(env), 2, 42),                          # text needs string
        set_op(env, "nope", pi(env), 0, "x") | {"entity_id": env.uid("missing")},
        set_op(env, "p1", env.uid("f:legacy"), 0, "x"),             # archived
        set_op(env, "p1", env.uid("no-field"), 0, "x"),
    ]
    env.write_changeset(107, ops)
    run_ingest(env)
    status, results = status_of(env, 107)
    assert status == "conflict"
    assert [r["status"] for r in results] == ["conflict"] * 5
    assert "archived" in results[3]["reason"]


def test_define_field_then_use_it_in_the_same_changeset(env):
    ops = [
        {"op": "define_field", "field_id": NEW_FIELD, "entity_type": "proposal", "key": "budget",
         "label": "Budget", "type": "number"},
        set_op(env, "p1", NEW_FIELD, 0, 12.5),
    ]
    env.write_changeset(108, ops)
    run_ingest(env)
    assert status_of(env, 108)[0] == "applied"
    assert value(env, "p1", NEW_FIELD)[0] == "12.5"


def test_two_users_define_the_same_key_and_type_merged_into_one(env):
    define = {"op": "define_field", "entity_type": "proposal", "key": "budget",
              "label": "Budget", "type": "number"}
    env.write_changeset(109, [define | {"field_id": NEW_FIELD}], author="dave")
    other = "8e5a1d2f-9b63-4c4b-8d72-3a1f6b8c0e21"
    env.write_changeset(110, [define | {"field_id": other}, set_op(env, "p1", other, 0, 3)],
                        author="erin", created="2026-04-01T11:00:00Z")
    run_ingest(env)
    count = env.db().execute(
        "SELECT COUNT(*) FROM field_definitions WHERE key='budget' AND entity_type='proposal'"
    ).fetchone()[0]
    assert count == 1
    assert value(env, "p1", NEW_FIELD)[0] == "3"  # erin's id was an alias of dave's
    # a later changeset still using erin's id resolves through the logged alias
    env.write_changeset(111, [set_op(env, "p1", other, 1, 4)], author="erin",
                        created="2026-04-02T11:00:00Z")
    run_ingest(env)
    assert value(env, "p1", NEW_FIELD)[0] == "4"


def test_same_key_different_type_is_a_conflict(env):
    base = {"op": "define_field", "entity_type": "proposal", "key": "budget", "label": "Budget"}
    env.write_changeset(112, [base | {"field_id": NEW_FIELD, "type": "number"}], author="dave")
    env.write_changeset(113, [base | {"field_id": "8e5a1d2f-9b63-4c4b-8d72-3a1f6b8c0e21",
                                       "type": "text"}], author="erin",
                        created="2026-04-01T11:00:00Z")
    run_ingest(env)
    status, results = status_of(env, 113)
    assert status == "conflict" and "operator decides" in results[0]["reason"]


def test_define_field_key_may_not_shadow_a_portal_column(env):
    env.write_changeset(114, [{"op": "define_field", "field_id": NEW_FIELD,
                               "entity_type": "proposal", "key": "title", "label": "T",
                               "type": "text"}])
    run_ingest(env)
    assert status_of(env, 114)[0] == "conflict"


def test_archive_field_keeps_values_and_protects_pi(env):
    notes = env.uid("f:notes")
    env.write_changeset(115, [{"op": "archive_field", "field_id": notes}])
    env.write_changeset(116, [{"op": "archive_field", "field_id": pi(env)}],
                        created="2026-04-01T10:01:00Z")
    run_ingest(env)
    assert status_of(env, 115)[0] == "applied"
    assert env.db().execute("SELECT archived_at FROM field_definitions WHERE id=?",
                            (notes,)).fetchone()[0]
    assert value(env, "p1", notes)[0] == "kick-off done"  # values kept
    assert status_of(env, 116)[0] == "conflict"
    env.write_changeset(117, [{"op": "archive_field", "field_id": notes}],
                        created="2026-04-01T10:02:00Z")
    run_ingest(env)
    assert status_of(env, 117)[1][0]["status"] == "noop"


def test_unknown_format_version_is_rejected_with_hint(env):
    env.write_changeset(118, [set_op(env, "p1", pi(env), 2, "x")], format_version=2)
    result = run_ingest(env)
    assert result.files[0].status == "rejected"
    assert "update the app" in result.files[0].reason
    assert status_of(env, 118)[0] == "rejected"
    assert value(env, "p1", pi(env))[1] == 2


def test_schema_invalid_file_is_rejected(env):
    path = env.write_changeset(119, [{"op": "nonsense"}])
    result = run_ingest(env)
    assert result.files[0].status == "rejected"
    assert path.exists()  # nothing moved during ingest


def test_partial_file_waits_then_is_quarantined(env):
    folder = env.layout.inbox / "frank"
    os.makedirs(folder)
    path = folder / "half.json"
    path.write_bytes(b'{"changeset_id": "01900000-0000-7000-8000-0000000')
    first = run_ingest(env)
    assert (first.files[0].status, first.files[0].disposition) == ("pending", "leave")
    old = time.time() - 48 * 3600
    os.utime(path, (old, old))
    later = run_ingest(env)
    assert (later.files[0].status, later.files[0].disposition) == ("rejected", "reject")
    assert "not parseable after 24 h" in later.files[0].reason


def test_changesets_apply_in_created_order(env):
    env.write_changeset(121, [set_op(env, "p1", pi(env), 3, "second")], author="g",
                        created="2026-04-02T10:00:00Z")
    env.write_changeset(120, [set_op(env, "p1", pi(env), 2, "first")], author="g",
                        created="2026-04-01T10:00:00Z")
    run_ingest(env)
    assert value(env, "p1", pi(env))[:2] == ("second", 4)
    assert status_of(env, 121)[0] == "applied"


# ---------------------------------------------------------------- match operations -------------
def decide(env, key, base="open", decision="accept"):
    return {"op": "decide_match", "candidate_id": env.uid(key), "decision": decision,
            "base_status": base}


def test_match_changeset_waits_when_matching_module_is_missing(env):
    env.write_changeset(130, [decide(env, "c-open-same")])
    result = run_ingest(env, hooks=MatchingHooks())
    assert (result.files[0].status, result.files[0].disposition) == ("pending", "leave")
    assert status_of(env, 130)[0] is None  # not recorded: it will be applied once A3 lands


def test_match_operations_go_through_the_hook(env):
    calls = []

    def hook(name):
        def call(session, **kw):
            calls.append((name, kw))
            if name == "decide_match":
                session.execute(text("UPDATE match_candidates SET status='accepted' WHERE id=:i"),
                                {"i": kw["candidate_id"]})
        return call

    hooks = MatchingHooks(decide_match=hook("decide_match"), create_match=hook("create_match"),
                          undo_merge=hook("undo_merge"))
    env.write_changeset(131, [decide(env, "c-open-same"),
                              decide(env, "c-merged", base="open"),         # already accepted
                              {"op": "create_match", "kind": "duplicate",
                               "left_id": env.uid("p1"), "right_id": env.uid("p4")},
                              {"op": "undo_merge", "merge_id": env.uid("merge:1")},
                              {"op": "undo_merge", "merge_id": env.uid("merge:0")}])
    run_ingest(env, hooks=hooks)
    status, results = status_of(env, 131)
    assert [r["status"] for r in results] == [
        "applied", "conflict", "applied", "applied", "conflict"]
    assert "already accepted" in results[1]["reason"]
    assert "already undone" in results[4]["reason"]
    assert [c[0] for c in calls] == ["decide_match", "create_match", "undo_merge"]
    assert calls[0][1]["author"] == "carol" and calls[0][1]["changeset_id"] == cs_id(131)
    assert status == "partial"


def test_decide_match_with_a_base_status_other_than_open_is_schema_invalid(env):
    """Contract v1 (G3): base_status is const 'open'; the file is rejected as a whole."""
    path = env.write_changeset(133, [decide(env, "c-resub", base="accepted")])
    result = run_ingest(env, hooks=MatchingHooks())
    assert result.files[0].status == "rejected"
    assert path.exists()  # nothing moved during ingest


def test_hook_may_signal_a_conflict(env):
    def refuse(session, **kw):
        raise MatchConflict("nope")

    hooks = MatchingHooks(decide_match=refuse, create_match=refuse, undo_merge=refuse)
    env.write_changeset(132, [decide(env, "c-open-same")])
    run_ingest(env, hooks=hooks)
    assert status_of(env, 132) == ("conflict", [{"op_index": 0, "status": "conflict",
                                                 "reason": "nope"}])


def test_load_hooks_is_empty_until_a3_exists():
    hooks = load_hooks()
    assert hooks.generate_candidates is None or callable(hooks.generate_candidates)


@pytest.mark.parametrize("bad", ["not json at all", "[1, 2]"])
def test_garbage_files_never_crash_the_run(env, bad):
    folder = env.layout.inbox / "x"
    os.makedirs(folder)
    (folder / "bad.json").write_text(bad)
    result = run_ingest(env, quarantine_hours=0)
    assert result.files[0].status == "rejected"


# ---------------------------------------------------------------- add_choices (contract v1.2) ---
def prio(env):
    return env.builder.uid("f:priority")


def choices_of(env, field_id):
    return json.loads(env.db().execute(
        "SELECT choices_json FROM field_definitions WHERE id=?", (field_id,)).fetchone()[0])


def add_op(field_id, *values):
    return {"op": "add_choices", "field_id": field_id, "choices": list(values)}


def test_add_choices_appends_in_order_and_is_logged(env):
    env.write_changeset(120, [add_op(prio(env), "urgent", "low", "blocked")])
    run_ingest(env)
    status, results = status_of(env, 120)
    assert status == "applied" and results == [{"op_index": 0, "status": "applied"}]
    assert choices_of(env, prio(env)) == ["low", "medium", "high", "urgent", "blocked"]
    row = env.db().execute(
        "SELECT op, author, field_id, detail_json FROM edit_log WHERE changeset_id=?",
        (cs_id(120),)).fetchone()
    assert row[:3] == ("add_choices", "carol", prio(env))
    assert json.loads(row[3]) == {"added": ["urgent", "blocked"]}


def test_add_choices_is_idempotent_and_all_present_changes_nothing(env):
    env.write_changeset(121, [add_op(prio(env), "high", "extra")])
    env.write_changeset(122, [add_op(prio(env), "extra", "medium")], created="2026-04-01T11:00:00Z")
    run_ingest(env)
    assert status_of(env, 121)[0] == "applied" and status_of(env, 122)[0] == "applied"
    assert choices_of(env, prio(env)) == ["low", "medium", "high", "extra"]
    logged = env.db().execute(
        "SELECT COUNT(*) FROM edit_log WHERE op='add_choices'").fetchone()[0]
    assert logged == 1  # the second changeset changed nothing and logged nothing


def test_add_choices_conflicts_unknown_archived_and_not_choice(env):
    notes, legacy = env.builder.uid("f:notes"), env.builder.uid("f:legacy")
    env.write_changeset(123, [
        add_op("99999999-9999-4999-8999-999999999999", "x"),
        add_op(legacy, "x"),
        add_op(notes, "x"),
        add_op(pi(env), "x"),
    ])
    run_ingest(env)
    status, results = status_of(env, 123)
    assert status == "conflict"
    assert [r["reason"] for r in results] == [
        "unknown field", "field is archived", "field is not a choice field",
        "field is not a choice field"]
    assert choices_of(env, prio(env)) == ["low", "medium", "high"]


def test_add_choices_then_set_value_in_the_same_changeset(env):
    ops = [add_op(prio(env), "urgent"), set_op(env, "p1", prio(env), 1, "urgent")]
    env.write_changeset(124, ops)
    run_ingest(env)
    assert status_of(env, 124)[0] == "applied"
    assert value(env, "p1", prio(env))[0] == "urgent"


def test_set_value_on_a_choice_field_is_validated_against_the_choices(env):
    env.write_changeset(125, [set_op(env, "p1", prio(env), 1, "urgent")])
    run_ingest(env)
    status, results = status_of(env, 125)
    assert status == "conflict" and "not one of the field's choices" in results[0]["reason"]
    assert value(env, "p1", prio(env))[:2] == ("high", 1)


def test_add_choices_on_a_field_defined_earlier_in_the_same_changeset(env):
    ops = [
        {"op": "define_field", "field_id": NEW_FIELD, "entity_type": "project", "key": "stage",
         "label": "Stage", "type": "choice", "choices": ["a"]},
        add_op(NEW_FIELD, "b", "a"),
    ]
    env.write_changeset(126, ops)
    run_ingest(env)
    assert status_of(env, 126)[0] == "applied"
    assert choices_of(env, NEW_FIELD) == ["a", "b"]


def test_add_choices_schema_invalid_changeset_is_rejected(env):
    env.write_changeset(127, [add_op(prio(env), "a", "a")])
    assert run_ingest(env).files[0].status == "rejected"
