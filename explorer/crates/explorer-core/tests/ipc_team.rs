//! B14-ui: the JSON of `record_team_info` and `assign_team` has the keys `ui/src/lib/types.ts` and
//! `ui/src/lib/record-team.ts` expect (`ui/src/lib/ipc-shapes.json`; the mock backend is checked
//! against the same lists in Vitest).

use explorer_core::changeset::EntityType;
use explorer_core::edit::Editor;
use explorer_core::editing_view::record_team_infos;
use explorer_core::pending::PendingQueue;
use rusqlite::Connection;
use serde_json::Value;

const P1: &str = "11111111-1111-4111-8111-111111111111";
const P2: &str = "22222222-2222-4222-8222-222222222222";

fn shapes() -> Value {
    let path =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../ui/src/lib/ipc-shapes.json");
    serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap()
}

fn same(shapes: &Value, name: &str, value: &Value) {
    let mut want: Vec<String> = shapes[name]
        .as_array()
        .unwrap_or_else(|| panic!("shape {name}"))
        .iter()
        .map(|v| v.as_str().unwrap().to_string())
        .collect();
    want.sort();
    let mut got: Vec<String> = value.as_object().expect("object").keys().cloned().collect();
    got.sort();
    assert_eq!(got, want, "shape {name}");
}

fn snapshot() -> Connection {
    let c = Connection::open_in_memory().unwrap();
    c.execute_batch(
        "CREATE TABLE proposals(id TEXT PRIMARY KEY, merged_into TEXT, submission_date TEXT);
         CREATE TABLE projects(id TEXT PRIMARY KEY, merged_into TEXT);
         CREATE TABLE proposal_project_links(proposal_id TEXT, project_id TEXT);
         CREATE TABLE field_definitions(id TEXT PRIMARY KEY, entity_type TEXT, key TEXT,
            label TEXT, type TEXT, is_match_key INTEGER, choices_json TEXT, owner TEXT,
            archived_at TEXT, team_key TEXT, owner_user TEXT);
         CREATE TABLE entity_field_values(entity_type TEXT, entity_id TEXT, field_id TEXT,
            value TEXT, value_version INTEGER, updated_by TEXT, updated_at TEXT,
            PRIMARY KEY(entity_type, entity_id, field_id));
         CREATE TABLE teams(key TEXT PRIMARY KEY, label TEXT);
         CREATE TABLE team_members(team_key TEXT, \"user\" TEXT);
         CREATE TABLE record_teams(entity_type TEXT, entity_id TEXT, team_key TEXT,
            version INTEGER, updated_by TEXT, updated_at TEXT, changeset_id TEXT,
            PRIMARY KEY(entity_type, entity_id));
         INSERT INTO proposals VALUES ('11111111-1111-4111-8111-111111111111', NULL, NULL), ('22222222-2222-4222-8222-222222222222', NULL, NULL);
         INSERT INTO teams VALUES ('team_a', 'Team A'), ('team_b', 'Team B');
         INSERT INTO team_members VALUES ('team_a', 'alice');
         INSERT INTO record_teams VALUES ('proposal', '22222222-2222-4222-8222-222222222222', 'team_b', 1, 'x', '2026-01-01T00:00:00Z', 'x');",
    )
    .unwrap();
    c
}

#[test]
fn the_team_json_has_the_keys_the_ui_expects() {
    let shapes = shapes();
    let conn = snapshot();
    let tmp = tempfile::tempdir().unwrap();
    let mut queue = PendingQueue::open(tmp.path(), "alice").unwrap();
    let outcome = Editor::new(&conn, &mut queue, 1)
        .assign_teams(
            EntityType::Proposal,
            &[P1.to_string(), P2.to_string()],
            Some("team_a"),
        )
        .unwrap();
    // B14a: p1 is unassigned (claimed); p2 belongs to team B and is taken over
    assert_eq!((outcome.queued, outcome.refused.len()), (2, 0));
    // dave is in no team: refused
    let mut dave = PendingQueue::open(tmp.path(), "dave").unwrap();
    let outcome = Editor::new(&conn, &mut dave, 1)
        .assign_teams(EntityType::Proposal, &[P1.to_string()], Some("team_a"))
        .unwrap();
    assert_eq!((outcome.queued, outcome.refused.len()), (0, 1));
    let outcome = serde_json::to_value(&outcome).unwrap();
    same(&shapes, "AssignOutcome", &outcome);
    same(&shapes, "TeamRefusal", &outcome["refused"][0]);

    let ids = [P1.to_string(), P2.to_string()];
    let infos = serde_json::to_value(
        record_team_infos(&conn, &queue, None, EntityType::Proposal, &ids).unwrap(),
    )
    .unwrap();
    same(&shapes, "RecordTeamInfo", &infos[0]);
    same(&shapes, "RecordTeamInfo", &infos[1]);
    same(&shapes, "PendingTeamMark", &infos[0]["pending"]);
}
