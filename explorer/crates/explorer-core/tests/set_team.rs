//! Self-service team membership (contract v1.6, plan D18 / step B11) in the app core: the
//! `set_team` operation, the guard prediction with a pending join (own edits and the peer
//! overlay), against the shared parity cases and the REAL Python ingest. Synthetic data only.
//! Skipped (with a message) when the Python fixture cannot be built; CI sets
//! `REQUIRE_PYTHON_PUBLISHER=1`, which turns a skip into a failure.

mod fixture_db;

use std::collections::{HashMap, HashSet};
use std::io::Write;
use std::path::PathBuf;
use std::process::{Command, Stdio};

use explorer_core::changeset::{Changeset, EntityType, Operation};
use explorer_core::db::open_readonly;
use explorer_core::edit::{check_discard, EditOutcome, Editor};
use explorer_core::editing_view::{edit_record, field_catalogue, pending_summary};
use explorer_core::fields::{load_field_defs, stored_value, FieldDef};
use explorer_core::peer::predict;
use explorer_core::pending::PendingQueue;
use explorer_core::reconcile::{conflict_views, reconcile, ConflictAction, ConflictKind};
use explorer_core::teams::{known_names, team_state, teams_of, FieldScope};
use rusqlite::Connection;
use serde_json::{json, Value};

const REVIEW_REASON: &str = "only members of Team A can change this field";

// ------------------------------------------------------------------ the shared parity cases ---
fn cases() -> Value {
    let path = fixture_db::repo_root().join("contracts/fixtures/set_team_cases.json");
    serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap()
}

fn case_db(doc: &Value) -> Connection {
    let c = Connection::open_in_memory().unwrap();
    c.execute_batch(
        "CREATE TABLE proposals(id TEXT PRIMARY KEY, merged_into TEXT);
         CREATE TABLE projects(id TEXT PRIMARY KEY, merged_into TEXT);
         CREATE TABLE field_definitions(id TEXT PRIMARY KEY, entity_type TEXT, key TEXT,
            label TEXT, type TEXT, is_match_key INTEGER, choices_json TEXT, owner TEXT,
            archived_at TEXT, team_key TEXT, owner_user TEXT);
         CREATE TABLE entity_field_values(entity_type TEXT, entity_id TEXT, field_id TEXT,
            value TEXT, value_version INTEGER, updated_by TEXT, updated_at TEXT);
         CREATE TABLE teams(key TEXT PRIMARY KEY, label TEXT);
         CREATE TABLE team_members(team_key TEXT, \"user\" TEXT);",
    )
    .unwrap();
    for e in doc["entities"].as_array().unwrap() {
        c.execute("INSERT INTO proposals VALUES (?1, NULL)", [e.as_str()])
            .unwrap();
    }
    for (team, names) in doc["teams"].as_object().unwrap() {
        let label = team.to_uppercase();
        c.execute("INSERT INTO teams VALUES (?1, ?2)", [team, &label])
            .unwrap();
        for name in names.as_array().unwrap() {
            c.execute(
                "INSERT INTO team_members VALUES (?1, ?2)",
                [team.as_str(), name.as_str().unwrap()],
            )
            .unwrap();
        }
    }
    for f in doc["fields"].as_array().unwrap() {
        c.execute(
            "INSERT INTO field_definitions VALUES (?1, ?2, ?3, ?3, ?4, 0, NULL, 'user', NULL, ?5, NULL)",
            rusqlite::params![
                f["id"].as_str(),
                f["entity_type"].as_str(),
                f["key"].as_str(),
                f["type"].as_str(),
                f["team"].as_str()
            ],
        )
        .unwrap();
    }
    c
}

/// The peer prediction (guard with the peers' own `set_team`) reproduces which cells the ingest
/// ends up with in every shared case.
#[test]
fn the_peer_prediction_follows_the_shared_set_team_cases() {
    let doc = cases();
    for case in doc["cases"].as_array().unwrap() {
        let name = case["name"].as_str().unwrap();
        let conn = case_db(&doc);
        let changesets: Vec<Changeset> = case["changesets"]
            .as_array()
            .unwrap()
            .iter()
            .map(|cs| {
                let mut full = json!({"format_version": 1, "app_version": "0.1.0",
                                      "base_snapshot_seq": 1});
                full.as_object_mut()
                    .unwrap()
                    .extend(cs.as_object().unwrap().clone());
                serde_json::from_value(full).unwrap_or_else(|e| panic!("{name}: {e}"))
            })
            .collect();
        // an observer who wrote none of them
        let overlay = predict(&conn, changesets, &HashSet::new(), "observer").unwrap();
        let got: HashMap<(String, String), Option<String>> = overlay
            .cells()
            .map(|c| {
                (
                    (c.entity_id.clone(), c.field_id.clone()),
                    c.applied.as_ref().and_then(|v| v.value.clone()),
                )
            })
            .collect();
        let want: HashMap<(String, String), Option<String>> = case["expect"]["values"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| {
                (
                    (
                        v["entity_id"].as_str().unwrap().to_string(),
                        v["field_id"].as_str().unwrap().to_string(),
                    ),
                    v["value"].as_str().map(str::to_string),
                )
            })
            .collect();
        assert_eq!(got, want, "{name}");
    }
}

// ------------------------------------------------------------------ against the real ingest ---
struct Fx {
    _tmp: tempfile::TempDir,
    dir: PathBuf,
    master: PathBuf,
    shared: PathBuf,
    conn: Connection,
}

fn setup() -> Option<Fx> {
    let tmp = tempfile::tempdir().unwrap();
    let dir = tmp.path().to_path_buf();
    let fixture = fixture_db::build(&dir)?;
    let master = dir.join("master.sqlite3");
    std::fs::copy(&fixture, &master).unwrap();
    let shared = dir.join("shared");
    std::fs::create_dir_all(&shared).unwrap();
    let conn = open_readonly(&fixture).unwrap();
    Some(Fx {
        _tmp: tmp,
        dir,
        master,
        shared,
        conn,
    })
}

impl Fx {
    fn queue(&self, user: &str) -> PendingQueue {
        PendingQueue::open(&self.dir.join("appdata"), user).unwrap()
    }
    fn ingest(&self) {
        let root = fixture_db::repo_root();
        let mut child = Command::new(fixture_db::python())
            .env("PYTHONPATH", root.join("sync/src"))
            .arg(root.join("explorer/crates/explorer-core/tests/support/editing_helper.py"))
            .args([
                "ingest",
                self.master.to_str().unwrap(),
                self.shared.to_str().unwrap(),
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .expect("start python");
        child.stdin.as_mut().unwrap().write_all(b"").unwrap();
        drop(child.stdin.take());
        let out = child.wait_with_output().unwrap();
        assert!(
            out.status.success(),
            "{}",
            String::from_utf8_lossy(&out.stderr)
        );
    }
    /// The master as the next published snapshot.
    fn next_snapshot(&self) -> Connection {
        let path = self.dir.join(format!("next-{}.sqlite3", rand_suffix()));
        std::fs::copy(&self.master, &path).unwrap();
        open_readonly(&path).unwrap()
    }
    fn results_of(&self, author: &str) -> Vec<Value> {
        let master = Connection::open(&self.master).unwrap();
        let json: String = master
            .query_row(
                "SELECT results_json FROM applied_changesets WHERE author = ?1 \
                 ORDER BY applied_at DESC, rowid DESC LIMIT 1",
                [author],
                |r| r.get(0),
            )
            .unwrap();
        serde_json::from_str(&json).unwrap()
    }
}

fn rand_suffix() -> u128 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos()
}

fn id_of(conn: &Connection, key: &str) -> String {
    conn.query_row(
        "SELECT id FROM proposals WHERE source_key = ?1",
        [format!("synthetic:{key}")],
        |r| r.get(0),
    )
    .unwrap()
}

fn field(conn: &Connection, key: &str) -> FieldDef {
    load_field_defs(conn)
        .unwrap()
        .into_iter()
        .find(|f| f.entity_type == EntityType::Proposal && f.key == key)
        .unwrap()
}

fn team_keys(conn: &Connection, user: &str) -> Vec<String> {
    teams_of(conn, user)
        .unwrap()
        .into_iter()
        .map(|t| t.key)
        .collect()
}

fn flush(queue: &mut PendingQueue, fx: &Fx) {
    queue.flush(&fx.shared, "0.1.0").unwrap();
}

#[test]
fn a_pending_join_opens_the_team_field_for_the_users_own_edits_and_the_ingest_agrees() {
    let Some(fx) = setup() else { return };
    let review = field(&fx.conn, "review_state");
    let record = id_of(&fx.conn, "p1");
    let mut queue = fx.queue("carol"); // team B only
    assert_eq!(team_keys(&fx.conn, "carol"), ["team_b"]);

    // before: refused with the reason, field shown read-only
    let refused = Editor::new(&fx.conn, &mut queue, 1).set_value_from_input(
        EntityType::Proposal,
        &record,
        &review.id,
        "done",
    );
    assert_eq!(refused.unwrap_err().to_string(), REVIEW_REASON);
    let editable = |queue: &PendingQueue| {
        let state = edit_record(&fx.conn, EntityType::Proposal, &record, queue)
            .unwrap()
            .unwrap();
        let f = state
            .fields
            .iter()
            .find(|f| f.value.field.key == "review_state")
            .unwrap();
        (f.editable_by_me, f.scope)
    };
    assert_eq!(editable(&queue), (Some(false), Some(FieldScope::OtherTeam)));

    // the join is queued; the team's field is editable at once, the other team's is not
    let outcome = Editor::new(&fx.conn, &mut queue, 1)
        .set_team(Some("team_a"))
        .unwrap();
    assert!(matches!(outcome, EditOutcome::Queued { .. }));
    let state = team_state(&fx.conn, &queue).unwrap();
    assert_eq!(
        (
            state.current.as_deref(),
            state.pending,
            state.effective.as_deref()
        ),
        (Some("team_b"), true, Some("team_a"))
    );
    assert_eq!(editable(&queue), (Some(true), Some(FieldScope::MyTeam)));
    let catalogue = field_catalogue(&fx.conn, &queue).unwrap();
    let scope_of = |key: &str| catalogue.iter().find(|f| f.key == key).unwrap().scope;
    assert_eq!(scope_of("review_state"), Some(FieldScope::MyTeam));
    Editor::new(&fx.conn, &mut queue, 1)
        .set_value_from_input(EntityType::Proposal, &record, &review.id, "done")
        .unwrap();
    assert_eq!(queue.entries().len(), 2);
    let summary = pending_summary(&fx.conn, &queue);
    assert!(summary
        .items
        .iter()
        .any(|i| i.op == "set_team" && i.text == "Join team Team A"));

    // the real ingest applies the join before the edit of the same changeset
    flush(&mut queue, &fx);
    fx.ingest();
    let results = fx.results_of("carol");
    assert_eq!(results[0]["status"], "applied");
    assert_eq!(results[1]["status"], "applied", "{results:?}");

    // the next snapshot: the queue is cleared, the user is in team A only, no pending state
    let snap = fx.next_snapshot();
    let report = reconcile(&snap, &mut queue).unwrap();
    assert_eq!((report.conflicts, queue.is_empty()), (0, true));
    assert_eq!(team_keys(&snap, "carol"), ["team_a"]);
    let state = team_state(&snap, &queue).unwrap();
    assert_eq!(
        (state.current.as_deref(), state.pending),
        (Some("team_a"), false)
    );
    // and now the team B field is the read-only one
    let stored = stored_value(&snap, EntityType::Proposal, &record, &review.id).unwrap();
    assert_eq!(stored.value.as_deref(), Some("done"));
}

#[test]
fn leaving_switching_replacing_and_reverting_a_queued_choice() {
    let Some(fx) = setup() else { return };
    let mut queue = fx.queue("alice"); // team A
    let editor = |queue: &mut PendingQueue, team: Option<&str>| {
        Editor::new(&fx.conn, queue, 1).set_team(team).unwrap()
    };
    // already there: nothing queued
    assert_eq!(editor(&mut queue, Some("team_a")), EditOutcome::Unchanged);
    assert!(queue.is_empty());
    // leave, then switch (replaces the unsent entry), then back to the snapshot state (dropped)
    assert!(matches!(
        editor(&mut queue, None),
        EditOutcome::Queued { .. }
    ));
    assert_eq!(team_state(&fx.conn, &queue).unwrap().effective, None);
    assert!(matches!(
        editor(&mut queue, Some("team_b")),
        EditOutcome::Replaced { .. }
    ));
    assert_eq!(queue.entries().len(), 1);
    assert_eq!(
        team_state(&fx.conn, &queue).unwrap().effective.as_deref(),
        Some("team_b")
    );
    assert_eq!(editor(&mut queue, Some("team_b")), EditOutcome::Unchanged);
    assert_eq!(editor(&mut queue, Some("team_a")), EditOutcome::Reverted);
    assert!(queue.is_empty());
    // unknown team: refused locally
    let err = Editor::new(&fx.conn, &mut queue, 1)
        .set_team(Some("team_z"))
        .unwrap_err();
    assert_eq!(err.to_string(), "unknown team 'team_z'");
    // a pending leave makes the team's fields read-only for the user's own edits
    let review = field(&fx.conn, "review_state");
    let record = id_of(&fx.conn, "p1");
    editor(&mut queue, None);
    let refused = Editor::new(&fx.conn, &mut queue, 1).set_value_from_input(
        EntityType::Proposal,
        &record,
        &review.id,
        "done",
    );
    assert_eq!(refused.unwrap_err().to_string(), REVIEW_REASON);
}

#[test]
fn an_edit_queued_before_a_switch_stays_valid_in_changeset_order() {
    let Some(fx) = setup() else { return };
    let review = field(&fx.conn, "review_state");
    let record = id_of(&fx.conn, "p1");
    let mut queue = fx.queue("alice"); // team A
    Editor::new(&fx.conn, &mut queue, 1)
        .set_value_from_input(EntityType::Proposal, &record, &review.id, "done")
        .unwrap();
    Editor::new(&fx.conn, &mut queue, 1)
        .set_team(Some("team_b"))
        .unwrap();
    // the join is after the edit in the queue and stays there: the ingest judges the edit with
    // the membership it had
    flush(&mut queue, &fx);
    fx.ingest();
    let results = fx.results_of("alice");
    assert_eq!(results[0]["status"], "applied", "{results:?}");
    assert_eq!(results[1]["status"], "applied");
    assert_eq!(team_keys(&fx.next_snapshot(), "alice"), ["team_b"]);
}

#[test]
fn an_unknown_team_from_an_older_or_hand_made_queue_is_a_conflict_with_only_discard() {
    let Some(fx) = setup() else { return };
    let mut queue = fx.queue("carol");
    queue
        .add(
            Operation::SetTeam {
                team_key: Some("team_z".into()),
            },
            1,
            None,
        )
        .unwrap();
    // pending, but unknown to the snapshot: still counts as pending until the ingest answers
    flush(&mut queue, &fx);
    fx.ingest();
    assert_eq!(fx.results_of("carol")[0]["reason"], "unknown team 'team_z'");
    let snap = fx.next_snapshot();
    let report = reconcile(&snap, &mut queue).unwrap();
    assert_eq!(report.conflicts, 1);
    let views = conflict_views(&snap, &queue).unwrap();
    assert_eq!(views[0].kind, ConflictKind::SetTeam);
    assert_eq!(views[0].reason, "unknown team 'team_z'");
    assert_eq!(views[0].actions, vec![ConflictAction::Discard]);
    // a conflicting join does not count as pending any more
    assert_eq!(
        team_state(&snap, &queue).unwrap().effective.as_deref(),
        Some("team_b")
    );
}

#[test]
fn known_names_are_members_and_authors_without_duplicates() {
    let Some(fx) = setup() else { return };
    assert_eq!(known_names(&fx.conn).unwrap(), ["alice", "bob", "carol"]);
    let mut queue = fx.queue("Newcomer 7");
    Editor::new(&fx.conn, &mut queue, 1)
        .set_team(Some("team_b"))
        .unwrap();
    flush(&mut queue, &fx);
    fx.ingest();
    let names = known_names(&fx.next_snapshot()).unwrap();
    // one entry, listed once (the author is compared the way members are)
    assert_eq!(names, ["alice", "bob", "carol", "Newcomer 7"]);
}

#[test]
fn a_queued_join_cannot_be_discarded_under_edits_that_need_it() {
    let Some(fx) = setup() else { return };
    let review = field(&fx.conn, "review_state");
    let notes = field(&fx.conn, "notes");
    let record = id_of(&fx.conn, "p1");
    let mut queue = fx.queue("carol"); // team B
    Editor::new(&fx.conn, &mut queue, 1)
        .set_team(Some("team_a"))
        .unwrap();
    let join = queue.entries()[0].id.clone();
    // alone, the join can go
    assert!(check_discard(&fx.conn, &queue, std::slice::from_ref(&join)).is_ok());
    // an edit of a global field does not depend on it
    Editor::new(&fx.conn, &mut queue, 1)
        .set_value_from_input(EntityType::Proposal, &record, &notes.id, "n")
        .unwrap();
    assert!(check_discard(&fx.conn, &queue, std::slice::from_ref(&join)).is_ok());
    // an edit of the team's field does
    Editor::new(&fx.conn, &mut queue, 1)
        .set_value_from_input(EntityType::Proposal, &record, &review.id, "done")
        .unwrap();
    let blocked = check_discard(&fx.conn, &queue, std::slice::from_ref(&join)).unwrap_err();
    assert!(blocked.to_string().contains(REVIEW_REASON), "{blocked}");
    // dropping both is fine; so is dropping the edit alone
    let edit_id = queue.entries()[2].id.clone();
    assert!(check_discard(&fx.conn, &queue, &[join.clone(), edit_id.clone()]).is_ok());
    assert!(check_discard(&fx.conn, &queue, &[edit_id]).is_ok());
}
