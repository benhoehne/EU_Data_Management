//! B6-ui: the JSON of the editing commands has the keys `ui/src/lib/types.ts` expects
//! (`ui/src/lib/ipc-shapes.json`; the mock backend is checked against the same list in Vitest).

use explorer_core::changeset::{Decision, EntityType};
use explorer_core::db::open_readonly;
use explorer_core::edit::Editor;
use explorer_core::editing_view::{candidate_list, edit_record, pending_summary};
use explorer_core::matches::list_merges;
use explorer_core::pending::PendingQueue;
use explorer_core::pi::pi_suggestions;
use explorer_core::reconcile::{conflict_views, reconcile};
use explorer_core::testkit::{ids::*, mini_snapshot};
use rusqlite::Connection;
use serde_json::Value;

fn shapes() -> Value {
    let path =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../ui/src/lib/ipc-shapes.json");
    serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap()
}

fn keys(value: &Value) -> Vec<String> {
    let mut keys: Vec<String> = value.as_object().expect("object").keys().cloned().collect();
    keys.sort();
    keys
}

fn same(shapes: &Value, name: &str, value: &Value) {
    let mut want: Vec<String> = shapes[name]
        .as_array()
        .unwrap_or_else(|| panic!("shape {name}"))
        .iter()
        .map(|v| v.as_str().unwrap().to_string())
        .collect();
    want.sort();
    // keys that exist only for some answers (B14: `team` of a record in a snapshot) and that the
    // UI mock may leave out
    let optional: Vec<&str> = shapes["_optional"][name]
        .as_array()
        .map(|a| a.iter().filter_map(Value::as_str).collect())
        .unwrap_or_default();
    let mut got = keys(value);
    got.retain(|k| !optional.contains(&k.as_str()) || want.contains(k));
    assert_eq!(got, want, "shape {name}");
}

#[test]
fn the_editing_json_has_the_keys_the_ui_expects() {
    let shapes = shapes();
    let tmp = tempfile::tempdir().unwrap();
    drop(mini_snapshot(&tmp.path().join("snap.sqlite3")));
    let conn = open_readonly(&tmp.path().join("snap.sqlite3")).unwrap();
    let mut queue = PendingQueue::open(&tmp.path().join("appdata"), "alice").unwrap();
    {
        let mut e = Editor::new(&conn, &mut queue, 1);
        e.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "call him")
            .unwrap();
        e.decide_match(C_PROJ, Decision::Accept).unwrap();
    }

    let summary = serde_json::to_value(pending_summary(&conn, &queue)).unwrap();
    same(&shapes, "PendingSummary", &summary);
    same(&shapes, "PendingItem", &summary["items"][0]);
    same(&shapes, "RecordBrief", &summary["items"][0]["record"]);

    let state = serde_json::to_value(
        edit_record(&conn, EntityType::Proposal, P1, &queue)
            .unwrap()
            .unwrap(),
    )
    .unwrap();
    same(&shapes, "EditState", &state);
    let notes = state["fields"]
        .as_array()
        .unwrap()
        .iter()
        .find(|f| f["field"]["id"] == F_NOTES)
        .unwrap();
    same(&shapes, "EditField", notes);
    same(&shapes, "FieldDef", &notes["field"]);
    same(&shapes, "PendingMark", &notes["pending"]);

    let groups = serde_json::to_value(candidate_list(&conn, Some(&queue)).unwrap()).unwrap();
    same(&shapes, "CandidateGroupEntry", &groups[0]);
    let same_prop = &groups[0]["candidates"][0];
    same(&shapes, "CandidateEntry", same_prop);
    same(&shapes, "Signal", &same_prop["signals"][0]);
    same(&shapes, "Overlap", &same_prop["overlaps"][0]);
    let proj = &groups[3]["candidates"][0];
    same(&shapes, "PendingDecision", &proj["pending"]);

    let merges = serde_json::to_value(list_merges(&conn, true).unwrap()).unwrap();
    same(&shapes, "MergeView", &merges[0]);
    let suggestions = serde_json::to_value(
        pi_suggestions(&conn, EntityType::Proposal, Some(&queue), "", 3).unwrap(),
    )
    .unwrap();
    same(&shapes, "PiSuggestion", &suggestions[0]);

    // a conflict: somebody else changed the cell in a newer snapshot
    let path = tmp.path().join("snap2.sqlite3");
    std::fs::copy(tmp.path().join("snap.sqlite3"), &path).unwrap();
    Connection::open(&path)
        .unwrap()
        .execute(
            "UPDATE entity_field_values SET value = 'other', value_version = 2 WHERE field_id = ?1 AND entity_id = ?2",
            [F_NOTES, P1],
        )
        .unwrap();
    Connection::open(&path)
        .unwrap()
        .execute(
            "UPDATE match_candidates SET status = 'accepted', decided_by = 'bob' WHERE id = ?1",
            [C_PROJ],
        )
        .unwrap();
    let newer = open_readonly(&path).unwrap();
    reconcile(&newer, &mut queue).unwrap();
    let conflicts = serde_json::to_value(conflict_views(&newer, &queue).unwrap()).unwrap();
    let value_conflict = conflicts
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["kind"] == "set_value")
        .unwrap();
    same(&shapes, "ConflictView", value_conflict);
    same(&shapes, "CurrentValue", &value_conflict["current"]);
    assert_eq!(
        value_conflict["actions"],
        serde_json::json!(["reapply_on_current", "discard"])
    );
    // a match decision: the candidate is the plain view (no merges / effect / overlaps)
    let decision = conflicts
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["kind"] == "decide_match")
        .unwrap();
    same(&shapes, "CandidateView", &decision["candidate"]);
    assert_eq!(decision["actions"], serde_json::json!(["discard"]));

    // a bool is stored and shown as the text "true" / "false" (the checkbox relies on it)
    {
        use explorer_core::changeset::FieldType;
        use explorer_core::edit::NewField;
        let mut e = Editor::new(&newer, &mut queue, 2);
        let id = e
            .define_field(NewField {
                entity_type: EntityType::Proposal,
                key: "ok_flag".into(),
                label: "OK flag".into(),
                field_type: FieldType::Bool,
                is_match_key: false,
                choices: None,
                team: None,
                personal: false,
            })
            .unwrap();
        e.set_value_from_input(EntityType::Proposal, P1, &id, "true")
            .unwrap();
        let state = serde_json::to_value(
            edit_record(&newer, EntityType::Proposal, P1, &queue)
                .unwrap()
                .unwrap(),
        )
        .unwrap();
        let f = state["fields"]
            .as_array()
            .unwrap()
            .iter()
            .find(|f| f["field"]["id"] == id.as_str())
            .unwrap();
        assert_eq!(f["pending"]["value"], "true");
    }
}
