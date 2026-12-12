//! Contract v1.8 parity: the app's predictor against the shared `assign_team` cases
//! (`contracts/fixtures/assign_team_cases.json`), the same file the Python ingest runs.

mod edit_support;
mod fixture_db;

use std::collections::{BTreeMap, HashSet};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::Duration;

use edit_support::{assert_valid_file, files_below};
use explorer_core::db::open_readonly;
use explorer_core::edit::{check_discard, Editor};
use explorer_core::editing_view::record_team_infos;
use explorer_core::pending::PendingQueue;
use explorer_core::reconcile::{conflict_views, held_status, reconcile};

use explorer_core::changeset::{Changeset, EntityType};
use explorer_core::peer::{predict_traced, OpTrace};
use explorer_core::record_team::TeamWorld;
use rusqlite::Connection;
use serde_json::Value;

fn s(v: &Value) -> &str {
    v.as_str().expect("string")
}

fn entity(name: &str) -> EntityType {
    match name {
        "proposal" => EntityType::Proposal,
        "project" => EntityType::Project,
        other => panic!("entity {other}"),
    }
}

type Row = (String, String, Option<String>, u64);

fn db(fixture: &Value, initial: &[Row]) -> Connection {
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
            PRIMARY KEY(entity_type, entity_id));",
    )
    .unwrap();
    for p in fixture["proposals"].as_array().unwrap() {
        c.execute(
            "INSERT INTO proposals VALUES (?1, ?2, ?3)",
            rusqlite::params![
                s(&p["id"]),
                p.get("merged_into").and_then(Value::as_str),
                p.get("submission_date").and_then(Value::as_str)
            ],
        )
        .unwrap();
    }
    for p in fixture["projects"].as_array().unwrap() {
        c.execute("INSERT INTO projects VALUES (?1, NULL)", [s(&p["id"])])
            .unwrap();
    }
    for l in fixture["links"].as_array().unwrap() {
        c.execute(
            "INSERT INTO proposal_project_links VALUES (?1, ?2)",
            [s(&l[0]), s(&l[1])],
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
    for (et, id, team, version) in initial {
        c.execute(
            "INSERT INTO record_teams VALUES (?1,?2,?3,?4,'x','2026-01-01T00:00:00Z','x')",
            rusqlite::params![et, id, team, *version as i64],
        )
        .unwrap();
    }
    c
}

fn changeset(raw: &Value) -> Changeset {
    let mut full = raw.clone();
    let o = full.as_object_mut().unwrap();
    o.insert("format_version".into(), 1.into());
    o.insert("app_version".into(), "0.0.9".into());
    o.insert("base_snapshot_seq".into(), 1.into());
    Changeset::parse(full.to_string().as_bytes()).expect("fixture changeset is valid")
}

fn rows_of(v: &Value) -> BTreeMap<(String, String), (Option<String>, u64)> {
    v.as_array()
        .unwrap()
        .iter()
        .map(|r| {
            (
                (
                    s(&r["entity_type"]).to_string(),
                    s(&r["entity_id"]).to_string(),
                ),
                (
                    r["team_key"].as_str().map(String::from),
                    r["version"].as_u64().unwrap(),
                ),
            )
        })
        .collect()
}

#[test]
fn the_predictor_reproduces_every_shared_assign_team_case() {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../../contracts/fixtures/assign_team_cases.json"
    );
    let fixture: Value = serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert!(cases.len() >= 30, "the fixture shrank");
    for case in cases {
        let name = s(&case["name"]);
        let initial_rows = rows_of(case.get("initial").unwrap_or(&Value::Array(vec![])));
        let initial: Vec<Row> = initial_rows
            .iter()
            .map(|((e, i), (t, v))| (e.clone(), i.clone(), t.clone(), *v))
            .collect();
        let conn = db(&fixture, &initial);
        let changesets: Vec<Changeset> = case["changesets"]
            .as_array()
            .unwrap()
            .iter()
            .map(changeset)
            .collect();
        let mut trace: Vec<OpTrace> = Vec::new();
        let overlay = predict_traced(&conn, changesets, &HashSet::new(), "nobody", &mut trace)
            .unwrap_or_else(|e| panic!("{name}: {e}"));

        // the trace lists value and team assignments; `set_team` has its own cases
        let assign_ops: HashSet<(String, usize)> = case["changesets"]
            .as_array()
            .unwrap()
            .iter()
            .flat_map(|c| {
                c["operations"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .enumerate()
                    .filter(|(_, o)| o["op"] == "assign_team")
                    .map(|(i, _)| (s(&c["changeset_id"]).to_string(), i))
            })
            .collect();
        let expected: Vec<(String, usize, String)> = case["expect"]["ops"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|o| {
                assign_ops.contains(&(
                    s(&o["changeset_id"]).to_string(),
                    o["op_index"].as_u64().unwrap() as usize,
                ))
            })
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

        // rows afterwards: the initial ones, replaced by what the overlay applied
        let mut rows = initial_rows.clone();
        for cell in overlay.team_cells() {
            if let Some(a) = &cell.applied {
                let et = explorer_core::record_team::entity_name(cell.entity_type);
                rows.insert(
                    (et.to_string(), cell.entity_id.clone()),
                    (a.team_key.clone(), cell.version),
                );
            }
        }
        assert_eq!(rows, rows_of(&case["expect"]["rows"]), "case {name}: rows");

        // the effective team, computed on a snapshot that holds those rows
        if let Some(effective) = case["expect"].get("effective") {
            let after: Vec<Row> = rows
                .iter()
                .map(|((e, i), (t, v))| (e.clone(), i.clone(), t.clone(), *v))
                .collect();
            let conn = db(&fixture, &after);
            let world = TeamWorld::load(&conn).unwrap();
            for e in effective.as_array().unwrap() {
                let got = world
                    .effective(entity(s(&e["entity_type"])), s(&e["entity_id"]))
                    .unwrap();
                assert_eq!(
                    got.team_key.as_deref(),
                    e["team_key"].as_str(),
                    "case {name}: effective team"
                );
                assert_eq!(
                    got.inherited,
                    e["inherited"].as_bool().unwrap(),
                    "case {name}: inherited"
                );
            }
        }
    }
}

// ------------------------------------------------------------------ against the real ingest ---
struct Fx {
    _tmp: tempfile::TempDir,
    dir: PathBuf,
    master: PathBuf,
    shared: PathBuf,
}

fn setup() -> Option<Fx> {
    let tmp = tempfile::tempdir().unwrap();
    let dir = tmp.path().to_path_buf();
    let fixture = fixture_db::build(&dir)?;
    let master = dir.join("master.sqlite3");
    std::fs::copy(fixture, &master).unwrap();
    let shared = dir.join("shared");
    std::fs::create_dir_all(&shared).unwrap();
    Some(Fx {
        _tmp: tmp,
        dir,
        master,
        shared,
    })
}

fn py(args: &[&str]) -> Value {
    let root = fixture_db::repo_root();
    let out = Command::new(fixture_db::python())
        .env("PYTHONPATH", root.join("sync/src"))
        .arg(root.join("explorer/crates/explorer-core/tests/support/editing_helper.py"))
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output()
        .expect("start python");
    assert!(
        out.status.success(),
        "python helper failed: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    serde_json::from_slice(&out.stdout).expect("helper json")
}

impl Fx {
    fn ingest(&self) -> Value {
        py(&[
            "ingest",
            self.master.to_str().unwrap(),
            self.shared.to_str().unwrap(),
        ])
    }
    fn snapshot(&self, name: &str) -> Connection {
        let path = self.dir.join(name);
        std::fs::copy(&self.master, &path).unwrap();
        open_readonly(&path).unwrap()
    }
    fn queue(&self, user: &str) -> PendingQueue {
        PendingQueue::open(&self.dir.join("appdata"), user).unwrap()
    }
}

fn id_of(conn: &Connection, table: &str, key: &str) -> String {
    conn.query_row(
        &format!("SELECT id FROM {table} WHERE source_key = ?1"),
        [format!("synthetic:{key}")],
        |r| r.get(0),
    )
    .unwrap()
}

fn statuses(report: &Value) -> Vec<String> {
    report
        .as_array()
        .unwrap()
        .iter()
        .map(|f| f["status"].as_str().unwrap().to_string())
        .filter(|s| s != "duplicate")
        .collect()
}

fn own_row(conn: &Connection, table: &str, id: &str) -> Option<(Option<String>, i64)> {
    conn.query_row(
        "SELECT team_key, version FROM record_teams WHERE entity_type = ?1 AND entity_id = ?2",
        [table, id],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )
    .ok()
}

#[test]
fn a_bulk_claim_is_applied_by_the_ingest_and_the_queue_clears_on_the_next_snapshot() {
    let Some(fx) = setup() else { return };
    let snap1 = fx.snapshot("snap1.sqlite3");
    let (p2, p4, p5) = (
        id_of(&snap1, "proposals", "p2"),
        id_of(&snap1, "proposals", "p4"),
        id_of(&snap1, "proposals", "p5"),
    );
    let mut alice = fx.queue("alice"); // team A
    let outcome = Editor::new(&snap1, &mut alice, 1)
        .assign_teams(
            EntityType::Proposal,
            &[p4.clone(), p2.clone(), p5.clone()],
            Some("team_a"),
        )
        .unwrap();
    // B14a: p4 is unassigned: claimed; p2 is team A already; p5 belongs to team B and may be
    // taken over by any team member
    assert_eq!((outcome.queued, outcome.unchanged), (2, 1));
    assert!(outcome.refused.is_empty());
    assert_eq!(alice.entries().len(), 2);
    // dave is in no team: refused with the one remaining permission reason
    let mut dave = fx.queue("dave");
    let outcome = Editor::new(&snap1, &mut dave, 1)
        .assign_teams(
            EntityType::Proposal,
            std::slice::from_ref(&p4),
            Some("team_a"),
        )
        .unwrap();
    assert_eq!((outcome.queued, outcome.refused.len()), (0, 1));
    assert_eq!(
        outcome.refused[0].reason,
        explorer_core::record_team::NO_TEAM_REASON
    );

    // what the UI shows before sending
    let infos = record_team_infos(
        &snap1,
        &alice,
        None,
        EntityType::Proposal,
        std::slice::from_ref(&p4),
    )
    .unwrap();
    assert_eq!(infos[0].team_key.as_deref(), Some("team_a"));
    assert!(infos[0].pending.is_some());
    let infos = record_team_infos(
        &snap1,
        &alice,
        None,
        EntityType::Proposal,
        std::slice::from_ref(&p5),
    )
    .unwrap();
    assert!(infos[0].may_change);
    assert_eq!(infos[0].team_key.as_deref(), Some("team_a")); // pending takeover shown
    let infos = record_team_infos(
        &snap1,
        &dave,
        None,
        EntityType::Proposal,
        std::slice::from_ref(&p5),
    )
    .unwrap();
    assert!(!infos[0].may_change && infos[0].allowed_teams.is_empty());
    assert!(check_discard(&snap1, &alice, &[alice.entries()[0].id.clone()]).is_ok());

    let written = alice.flush(&fx.shared, "0.0.9").unwrap();
    assert_eq!(written.written.len(), 1);
    assert_valid_file(&written.written[0].path);
    assert_eq!(statuses(&fx.ingest()), vec!["applied"]);

    let snap2 = fx.snapshot("snap2.sqlite3");
    assert_eq!(
        own_row(&snap2, "proposal", &p4),
        Some((Some("team_a".into()), 1))
    );
    let r = reconcile(&snap2, &mut alice).unwrap();
    assert_eq!((r.cleared, r.conflicts, r.held), (2, 0, 0));
    assert!(alice.is_empty());
    let infos = record_team_infos(&snap2, &alice, None, EntityType::Proposal, &[p4]).unwrap();
    assert_eq!(infos[0].team_key.as_deref(), Some("team_a"));
    assert!(infos[0].pending.is_none());
}

#[test]
fn value_edits_and_team_assignments_travel_in_separate_files_in_queue_order() {
    let Some(fx) = setup() else { return };
    let snap1 = fx.snapshot("snap1.sqlite3");
    let p4 = id_of(&snap1, "proposals", "p4");
    let p1 = id_of(&snap1, "proposals", "p1");
    let notes: String = snap1
        .query_row(
            "SELECT id FROM field_definitions WHERE entity_type = 'proposal' AND key = 'notes'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    let mut alice = fx.queue("alice");
    {
        let mut e = Editor::new(&snap1, &mut alice, 1);
        e.set_value_from_input(EntityType::Proposal, &p1, &notes, "first")
            .unwrap();
        e.assign_teams(
            EntityType::Proposal,
            std::slice::from_ref(&p4),
            Some("team_a"),
        )
        .unwrap();
        e.set_value_from_input(EntityType::Proposal, &p4, &notes, "third")
            .unwrap();
    }
    let written = alice.flush(&fx.shared, "0.0.9").unwrap();
    // a value run, an assignment run, a value run; an old app can still read the value files
    assert_eq!(
        written
            .written
            .iter()
            .map(|w| w.operations)
            .collect::<Vec<_>>(),
        vec![1, 1, 1]
    );
    let ids: Vec<&str> = written
        .written
        .iter()
        .map(|w| w.changeset_id.as_str())
        .collect();
    let mut sorted = ids.clone();
    sorted.sort();
    assert_eq!(ids, sorted, "ids must sort in queue order (ingest order)");
    for w in &written.written {
        assert_valid_file(&w.path);
    }
    let kinds: Vec<bool> = written
        .written
        .iter()
        .map(|w| {
            std::fs::read_to_string(&w.path)
                .unwrap()
                .contains("assign_team")
        })
        .collect();
    assert_eq!(kinds, vec![false, true, false]);
    assert_eq!(
        statuses(&fx.ingest()),
        vec!["applied", "applied", "applied"]
    );
    for file in files_below(&fx.shared) {
        assert!(file.starts_with("EU-Data-Explorer/inbox"), "{file:?}");
    }
}

#[test]
fn a_stale_assignment_is_held_and_the_operator_decision_reaches_the_app() {
    let Some(fx) = setup() else { return };
    let seen_by_both = fx.snapshot("snap1.sqlite3");
    let p4 = id_of(&seen_by_both, "proposals", "p4");
    let mut alice = fx.queue("alice"); // team A
    let mut carol = fx.queue("carol"); // team B
    Editor::new(&seen_by_both, &mut alice, 1)
        .assign_teams(
            EntityType::Proposal,
            std::slice::from_ref(&p4),
            Some("team_a"),
        )
        .unwrap();
    Editor::new(&seen_by_both, &mut carol, 1)
        .assign_teams(
            EntityType::Proposal,
            std::slice::from_ref(&p4),
            Some("team_b"),
        )
        .unwrap();
    alice.flush(&fx.shared, "0.0.9").unwrap();
    std::thread::sleep(Duration::from_millis(1100)); // created_at has 1 s resolution
    carol.flush(&fx.shared, "0.0.9").unwrap();
    assert_eq!(statuses(&fx.ingest()), vec!["applied", "partial"]);

    let snap2 = fx.snapshot("snap2.sqlite3");
    assert_eq!(reconcile(&snap2, &mut alice).unwrap().cleared, 1);
    let r = reconcile(&snap2, &mut carol).unwrap();
    assert_eq!((r.cleared, r.conflicts, r.held), (0, 0, 1));
    assert!(conflict_views(&snap2, &carol).unwrap().is_empty());
    let (cs, held_value, current_value): (String, String, String) = snap2
        .query_row(
            "SELECT changeset_id, held_value, current_value FROM held_operations \
             WHERE author = 'carol' AND status = 'open'",
            [],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .unwrap();
    assert_eq!(
        (held_value.as_str(), current_value.as_str()),
        ("team_b", "team_a")
    );
    assert_eq!(held_status(&snap2, &cs, 0).unwrap().unwrap().status, "open");

    py(&["resolve_held", fx.master.to_str().unwrap(), "held"]);
    let snap3 = fx.snapshot("snap3.sqlite3");
    assert_eq!(reconcile(&snap3, &mut carol).unwrap().cleared, 1);
    assert!(carol.is_empty());
    let h = held_status(&snap3, &cs, 0).unwrap().unwrap();
    assert_eq!(h.decision.as_deref(), Some("keep_held"));
    assert_eq!(
        own_row(&snap3, "proposal", &p4),
        Some((Some("team_b".into()), 2))
    );
}

#[test]
fn a_refused_assignment_comes_back_as_a_conflict_to_the_author() {
    let Some(fx) = setup() else { return };
    let snap1 = fx.snapshot("snap1.sqlite3");
    let p5 = id_of(&snap1, "proposals", "p5"); // team B
    let mut alice = fx.queue("dave"); // in no team: may not assign anything
                                      // forged past the editor's check, as a peer of an older snapshot could send it
    alice
        .add(
            explorer_core::changeset::Operation::AssignTeam {
                entity_type: EntityType::Proposal,
                entity_id: p5.clone(),
                team_key: Some("team_a".into()),
                base_version: 1,
            },
            1,
            None,
        )
        .unwrap();
    alice.flush(&fx.shared, "0.0.9").unwrap();
    assert_eq!(statuses(&fx.ingest()), vec!["conflict"]);
    let snap2 = fx.snapshot("snap2.sqlite3");
    let r = reconcile(&snap2, &mut alice).unwrap();
    assert_eq!((r.cleared, r.conflicts), (0, 1));
    let views = conflict_views(&snap2, &alice).unwrap();
    assert_eq!(views.len(), 1);
    assert_eq!(
        own_row(&snap2, "proposal", &p5),
        Some((Some("team_b".into()), 1))
    );
}

/// Version skew: the new core on a snapshot published before v1.8 (no `record_teams`, maybe no
/// `teams`): nothing is assigned, an assignment from a peer is refused as an unknown team, and
/// nothing errors.
#[test]
fn an_older_snapshot_without_the_tables_shows_everything_unassigned() {
    let conn = Connection::open_in_memory().unwrap();
    conn.execute_batch(
        "CREATE TABLE proposals(id TEXT PRIMARY KEY, merged_into TEXT);
         CREATE TABLE projects(id TEXT PRIMARY KEY, merged_into TEXT);
         INSERT INTO proposals VALUES ('00000000-0000-4000-8000-000000000101', NULL);
         CREATE TABLE field_definitions(id TEXT PRIMARY KEY, entity_type TEXT, key TEXT,
            label TEXT, type TEXT, is_match_key INTEGER, choices_json TEXT, owner TEXT,
            archived_at TEXT, team_key TEXT, owner_user TEXT);
         CREATE TABLE entity_field_values(entity_type TEXT, entity_id TEXT, field_id TEXT,
            value TEXT, value_version INTEGER, updated_by TEXT, updated_at TEXT);",
    )
    .unwrap();
    let world = TeamWorld::load(&conn).unwrap();
    let eff = world
        .effective(EntityType::Proposal, "00000000-0000-4000-8000-000000000101")
        .unwrap();
    assert_eq!((eff.team_key, eff.inherited), (None, false));
    let cs = changeset(&serde_json::json!({
        "changeset_id": "01900000-0000-7000-8000-000000000099", "author": "alice",
        "created_at": "2026-05-01T10:00:00Z",
        "operations": [{"op": "assign_team", "entity_type": "proposal", "entity_id": "00000000-0000-4000-8000-000000000101",
                        "team_key": "team_a", "base_version": 0}]
    }));
    let mut trace = Vec::new();
    let overlay = predict_traced(&conn, vec![cs], &HashSet::new(), "bob", &mut trace).unwrap();
    assert_eq!(trace.len(), 1);
    assert_eq!(trace[0].status, "conflict");
    assert_eq!(overlay.team_cells().count(), 0);
}
