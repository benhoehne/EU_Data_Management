//! Contract v1.5 parity: the app's predictor against the shared `set_value` cases
//! (`contracts/fixtures/set_value_cases.json`), the same file the Python ingest runs.

use std::collections::{HashMap, HashSet};

use explorer_core::changeset::{Changeset, EntityType};
use explorer_core::peer::{predict_traced, OpTrace};
use rusqlite::Connection;
use serde_json::Value;

fn s(v: &Value) -> &str {
    v.as_str().expect("string")
}

fn db(fixture: &Value, values: &Value) -> Connection {
    let c = Connection::open_in_memory().unwrap();
    c.execute_batch(
        "CREATE TABLE proposals(id TEXT PRIMARY KEY, merged_into TEXT);
         CREATE TABLE projects(id TEXT PRIMARY KEY, merged_into TEXT);
         CREATE TABLE field_definitions(id TEXT PRIMARY KEY, entity_type TEXT, key TEXT,
            label TEXT, type TEXT, is_match_key INTEGER, choices_json TEXT, owner TEXT,
            archived_at TEXT, team_key TEXT, owner_user TEXT);
         CREATE TABLE entity_field_values(entity_type TEXT, entity_id TEXT, field_id TEXT,
            value TEXT, value_version INTEGER, updated_by TEXT, updated_at TEXT,
            PRIMARY KEY(entity_type, entity_id, field_id));
         CREATE TABLE teams(key TEXT PRIMARY KEY, label TEXT);
         CREATE TABLE team_members(team_key TEXT, \"user\" TEXT);",
    )
    .unwrap();
    for e in fixture["entities"].as_array().unwrap() {
        c.execute("INSERT INTO proposals VALUES (?1, NULL)", [s(e)])
            .unwrap();
    }
    for f in fixture["fields"].as_array().unwrap() {
        let choices = f.get("choices").map(|v| v.to_string());
        let archived = f
            .get("archived")
            .and_then(Value::as_bool)
            .unwrap_or(false)
            .then_some("2026-01-01T00:00:00Z");
        c.execute(
            "INSERT INTO field_definitions VALUES (?1,?2,?3,?3,?4,0,?5,'user',?6,?7,?8)",
            rusqlite::params![
                s(&f["id"]),
                s(&f["entity_type"]),
                s(&f["key"]),
                s(&f["type"]),
                choices,
                archived,
                f.get("team").and_then(Value::as_str),
                f.get("owner_user").and_then(Value::as_str),
            ],
        )
        .unwrap();
    }
    for (team, members) in fixture["teams"].as_object().unwrap() {
        c.execute("INSERT INTO teams VALUES (?1, ?1)", [team])
            .unwrap();
        for m in members.as_array().unwrap() {
            c.execute("INSERT INTO team_members VALUES (?1, ?2)", [team, s(m)])
                .unwrap();
        }
    }
    for v in values.as_array().unwrap() {
        c.execute(
            "INSERT INTO entity_field_values VALUES ('proposal',?1,?2,?3,?4,'x','2026-01-01T00:00:00Z')",
            rusqlite::params![
                s(&v["entity_id"]),
                s(&v["field_id"]),
                v["value"].as_str(),
                v["version"].as_i64()
            ],
        )
        .unwrap();
    }
    c
}

fn changeset(raw: &Value) -> Changeset {
    let mut full = raw.clone();
    let o = full.as_object_mut().unwrap();
    o.insert("format_version".into(), 1.into());
    o.insert("app_version".into(), "0.0.7".into());
    o.insert("base_snapshot_seq".into(), 1.into());
    Changeset::parse(full.to_string().as_bytes()).expect("fixture changeset is valid")
}

#[test]
fn the_predictor_reproduces_every_shared_set_value_case() {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../../contracts/fixtures/set_value_cases.json"
    );
    let fixture: Value = serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert!(cases.len() >= 27, "the fixture shrank");
    for case in cases {
        let name = s(&case["name"]);
        let conn = db(&fixture, &case["values"]);
        // changesets arrive in arbitrary file order; predict sorts them
        let changesets: Vec<Changeset> = case["changesets"]
            .as_array()
            .unwrap()
            .iter()
            .map(changeset)
            .collect();
        let mut trace: Vec<OpTrace> = Vec::new();
        let overlay = predict_traced(&conn, changesets, &HashSet::new(), "nobody", &mut trace)
            .unwrap_or_else(|e| panic!("{name}: {e}"));
        let expected: Vec<(String, usize, String)> = case["expect"]["ops"]
            .as_array()
            .unwrap()
            .iter()
            .map(|o| {
                (
                    s(&o["changeset_id"]).to_string(),
                    o["op_index"].as_u64().unwrap() as usize,
                    s(&o["status"]).to_string(),
                )
            })
            .collect();
        let got: Vec<(String, usize, String)> = trace
            .iter()
            .map(|t| (t.changeset_id.clone(), t.op_index, t.status.to_string()))
            .collect();
        assert_eq!(got, expected, "case {name}: statuses");

        // cell values afterwards: the newest applied value, else the initial one
        let initial: HashMap<(String, String), Option<String>> = case["values"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| {
                (
                    (s(&v["entity_id"]).into(), s(&v["field_id"]).into()),
                    v["value"].as_str().map(String::from),
                )
            })
            .collect();
        for cell in case["expect"]["values"].as_array().unwrap() {
            let (entity, field) = (s(&cell["entity_id"]), s(&cell["field_id"]));
            let after = match overlay.get(EntityType::Proposal, entity, field) {
                Some(c) if c.applied.is_some() => c.applied.as_ref().unwrap().value.clone(),
                _ => initial
                    .get(&(entity.to_string(), field.to_string()))
                    .cloned()
                    .flatten(),
            };
            assert_eq!(
                after.as_deref(),
                cell["value"].as_str(),
                "case {name}: value of {field}"
            );
        }
        // a held op marks the cell as a clash, nothing else does
        let held = got.iter().filter(|g| g.2 == "held").count();
        let clashes: usize = overlay.cells().map(|c| c.held.len()).sum();
        assert_eq!(clashes, held, "case {name}: held values");
    }
}
