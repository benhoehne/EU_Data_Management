//! Teams (contract v1.3, plan D18/B9) in the app core, against the contract fixture and the REAL
//! Python ingest: what the editor refuses locally the ingest would answer with a conflict, what it
//! accepts is applied. Synthetic data only. Skipped (with a message) when the fixture cannot be
//! built; CI sets `REQUIRE_PYTHON_PUBLISHER=1`, which turns a skip into a failure.

mod edit_support;
mod fixture_db;

use std::io::Write;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::Duration;

use explorer_core::changeset::{EntityType, FieldType, Operation};
use explorer_core::db::open_readonly;
use explorer_core::edit::{Editor, NewField};
use explorer_core::editing_view::edit_record;
use explorer_core::fields::{load_field_defs, stored_value, FieldDef};
use explorer_core::pending::PendingQueue;
use explorer_core::query::detail::{record_detail, record_detail_as};
use explorer_core::query::{Context, Entity};
use explorer_core::reconcile::{conflict_views, reconcile, resolve_conflict, ConflictAction};
use explorer_core::teams::{members_of, teams_of};
use rusqlite::Connection;
use serde_json::{json, Value};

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
    fn ingest(&self) -> Value {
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
            "python helper failed: {}",
            String::from_utf8_lossy(&out.stderr)
        );
        serde_json::from_slice(&out.stdout).expect("helper json")
    }
    /// `results_json` of the changeset of `author`, as the app would read it after the next
    /// snapshot.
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

const USERS: [&str; 4] = ["alice", "bob", "carol", "dave"];
const REASON: &str = "only members of Team A can change this field";

#[test]
fn the_snapshot_lists_teams_members_and_the_team_of_a_field() {
    let Some(fx) = setup() else { return };
    assert_eq!(members_of(&fx.conn, "team_a").unwrap(), ["alice", "bob"]);
    assert_eq!(members_of(&fx.conn, "team_b").unwrap(), ["carol"]);
    let keys = |user: &str| -> Vec<String> {
        teams_of(&fx.conn, user)
            .unwrap()
            .into_iter()
            .map(|t| t.key)
            .collect()
    };
    assert_eq!(keys("alice"), ["team_a"]);
    assert_eq!(keys("carol"), ["team_b"]);
    assert!(keys("dave").is_empty());
    // names compare the way the app writes them (sanitised, case-insensitive)
    assert_eq!(keys("Alice"), ["team_a"]);
    assert_eq!(
        field(&fx.conn, "review_state").team_key.as_deref(),
        Some("team_a")
    );
    assert_eq!(field(&fx.conn, "notes").team_key, None);
}

#[test]
fn the_editor_and_the_ingest_agree_on_who_may_change_a_team_field() {
    let Some(fx) = setup() else { return };
    let review = field(&fx.conn, "review_state");
    let notes = field(&fx.conn, "notes");
    // visible, unmerged records (the fixture merges p3 into p1)
    let records = ["p1", "p2", "p4", "p5"];

    // 1. the editor: members queue the edit, the others are refused with the reason
    for (user, record) in USERS.iter().zip(records) {
        let mut queue = fx.queue(user);
        let id = id_of(&fx.conn, record);
        let result = Editor::new(&fx.conn, &mut queue, 1).set_value_from_input(
            EntityType::Proposal,
            &id,
            &review.id,
            "done",
        );
        match *user {
            "alice" | "bob" => assert!(result.is_ok(), "{user}: {result:?}"),
            _ => assert_eq!(result.unwrap_err().to_string(), REASON, "{user}"),
        }
        assert_eq!(queue.entries().len(), usize::from(result_ok(user)));
        // a global field is open to everybody
        let global = Editor::new(&fx.conn, &mut queue, 1).set_value_from_input(
            EntityType::Proposal,
            &id,
            &notes.id,
            "n",
        );
        assert!(global.is_ok(), "{user}: {global:?}");
    }

    // 2. an app that does not know teams queues the same edits for everybody, plus an edit of
    // a global field; the ingest decides
    let mut old_queues = Vec::new();
    for (user, record) in USERS.iter().zip(records) {
        let mut old = PendingQueue::open(&fx.dir.join("appdata-old"), user).unwrap();
        let id = id_of(&fx.conn, record);
        for field in [&review, &notes] {
            let base = stored_value(&fx.conn, EntityType::Proposal, &id, &field.id)
                .unwrap()
                .version;
            old.add(
                Operation::SetValue {
                    entity_type: EntityType::Proposal,
                    entity_id: id.clone(),
                    field_id: field.id.clone(),
                    base_value_version: base,
                    value: json!("done"),
                },
                1,
                None,
            )
            .unwrap();
        }
        old.flush(&fx.shared, "0.0.3").unwrap();
        old_queues.push(old);
        std::thread::sleep(Duration::from_millis(1100)); // created_at has 1 s resolution
    }
    fx.ingest();
    for user in USERS {
        let results = fx.results_of(user);
        assert_eq!(
            results[1]["status"], "applied",
            "{user}: a global field is open to all"
        );
        match user {
            "alice" | "bob" => assert_eq!(results[0]["status"], "applied", "{user}"),
            _ => {
                assert_eq!(results[0]["status"], "conflict", "{user}");
                assert_eq!(results[0]["reason"], REASON, "{user}");
            }
        }
    }

    // 3. what the non-member sees after the next snapshot: the conflict with the reason, and no
    // way to re-apply it (the same edit would only conflict again); the member has none
    let snap_path = fx.dir.join("after.sqlite3");
    std::fs::copy(&fx.master, &snap_path).unwrap();
    let snap = open_readonly(&snap_path).unwrap();
    for (user, mut queue) in USERS.iter().zip(old_queues) {
        let report = reconcile(&snap, &mut queue).unwrap();
        if result_ok(user) {
            assert_eq!((report.conflicts, queue.is_empty()), (0, true), "{user}");
            continue;
        }
        assert_eq!(report.conflicts, 1, "{user}");
        let views = conflict_views(&snap, &queue).unwrap();
        assert_eq!(views.len(), 1);
        assert_eq!(views[0].reason, REASON, "{user}");
        assert_eq!(views[0].actions, vec![ConflictAction::Discard], "{user}");
        let refused = resolve_conflict(
            &snap,
            &mut queue,
            &views[0].entry_id,
            ConflictAction::ReapplyOnCurrent,
            2,
        );
        assert_eq!(refused.unwrap_err().to_string(), REASON, "{user}");
        assert_eq!(queue.entries().len(), 1, "nothing was re-queued");
        resolve_conflict(
            &snap,
            &mut queue,
            &views[0].entry_id,
            ConflictAction::Discard,
            2,
        )
        .unwrap();
        assert!(queue.is_empty());
    }
}

fn result_ok(user: &str) -> bool {
    matches!(user, "alice" | "bob")
}

#[test]
fn add_choices_and_define_field_follow_the_same_rule() {
    let Some(fx) = setup() else { return };
    let review = field(&fx.conn, "review_state");
    for user in USERS {
        let mut queue = fx.queue(user);
        let mut ed = Editor::new(&fx.conn, &mut queue, 1);
        let added = ed.add_choices(&review.id, &["blocked".into()]);
        let defined = ed.define_field(NewField {
            entity_type: EntityType::Proposal,
            key: format!("note_{user}"),
            label: "Note".into(),
            field_type: FieldType::Text,
            is_match_key: false,
            choices: None,
            team: Some("team_a".into()),
        });
        let member = matches!(user, "alice" | "bob");
        assert_eq!(added.is_ok(), member, "{user}: {added:?}");
        assert_eq!(defined.is_ok(), member, "{user}: {defined:?}");
        if !member {
            assert_eq!(added.unwrap_err().to_string(), REASON);
            assert_eq!(
                defined.unwrap_err().to_string(),
                "only members of Team A can define fields for it"
            );
        }
    }
    // unknown team, and a global definition stays open to everybody
    let mut queue = fx.queue("dave");
    let mut ed = Editor::new(&fx.conn, &mut queue, 1);
    let new = |team: Option<&str>, key: &str| NewField {
        entity_type: EntityType::Proposal,
        key: key.into(),
        label: "X".into(),
        field_type: FieldType::Text,
        is_match_key: false,
        choices: None,
        team: team.map(str::to_string),
    };
    assert_eq!(
        ed.define_field(new(Some("nope"), "x1"))
            .unwrap_err()
            .to_string(),
        "unknown team 'nope'"
    );
    assert!(ed.define_field(new(None, "x2")).is_ok());
}

#[test]
fn a_team_field_defined_by_a_member_is_ingested_and_guarded_the_same_way() {
    let Some(fx) = setup() else { return };
    let mut alice = fx.queue("alice");
    let field_id = Editor::new(&fx.conn, &mut alice, 1)
        .define_field(NewField {
            entity_type: EntityType::Proposal,
            key: "team_memo".into(),
            label: "Team memo".into(),
            field_type: FieldType::Text,
            is_match_key: false,
            choices: None,
            team: Some("team_a".into()),
        })
        .unwrap();
    // the pending definition is usable by its author and carries the team
    let p1 = id_of(&fx.conn, "p1");
    Editor::new(&fx.conn, &mut alice, 1)
        .set_value_from_input(EntityType::Proposal, &p1, &field_id, "x")
        .unwrap();
    let written = alice.flush(&fx.shared, "0.0.4").unwrap();
    edit_support::assert_valid_file(&written.written[0].path);
    let report = fx.ingest();
    assert_eq!(report[0]["status"], "applied");
    let master = Connection::open(&fx.master).unwrap();
    let team: Option<String> = master
        .query_row(
            "SELECT team_key FROM field_definitions WHERE id = ?1",
            [&field_id],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(team.as_deref(), Some("team_a"));
}

#[test]
fn views_expose_the_team_of_a_field_and_whether_the_user_may_change_it() {
    let Some(fx) = setup() else { return };
    let ctx = Context::load(&fx.conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let p1 = id_of(&fx.conn, "p1");

    let anonymous = record_detail(&fx.conn, &ctx, &p1).unwrap();
    let review = anonymous
        .user_fields
        .iter()
        .find(|f| f.key == "review_state")
        .unwrap();
    assert_eq!(review.team_key.as_deref(), Some("team_a"));
    assert_eq!(review.team_label.as_deref(), Some("Team A"));
    assert_eq!(review.editable_by_me, None); // user unknown
    let notes = anonymous
        .user_fields
        .iter()
        .find(|f| f.key == "notes")
        .unwrap();
    assert_eq!(
        (&notes.team_key, &notes.team_label, notes.editable_by_me),
        (&None, &None, None)
    );

    for (user, expected) in [("alice", true), ("carol", false)] {
        let detail = record_detail_as(&fx.conn, &ctx, &p1, Some(user)).unwrap();
        let f = detail
            .user_fields
            .iter()
            .find(|f| f.key == "review_state")
            .unwrap();
        assert_eq!(f.editable_by_me, Some(expected), "{user}");
        let g = detail
            .user_fields
            .iter()
            .find(|f| f.key == "notes")
            .unwrap();
        assert_eq!(g.editable_by_me, None, "global fields carry no flag");
    }

    // the editing state of the inspector
    for (user, expected) in [("bob", true), ("dave", false)] {
        let queue = fx.queue(user);
        let state = edit_record(&fx.conn, EntityType::Proposal, &p1, &queue)
            .unwrap()
            .unwrap();
        let f = state
            .fields
            .iter()
            .find(|f| f.value.field.key == "review_state")
            .unwrap();
        assert_eq!(f.value.field.team_key.as_deref(), Some("team_a"));
        assert_eq!(f.team_label.as_deref(), Some("Team A"));
        assert_eq!(f.editable_by_me, Some(expected), "{user}");
        let g = state
            .fields
            .iter()
            .find(|f| f.value.field.key == "notes")
            .unwrap();
        assert_eq!((&g.team_label, g.editable_by_me), (&None, None));
        // global fields keep the JSON shape of older versions
        let json = serde_json::to_value(g).unwrap();
        assert!(json.get("team_key").is_none() && json.get("editable_by_me").is_none());
    }
}

#[test]
fn a_snapshot_from_before_v1_3_is_read_as_all_global() {
    let Some(fx) = setup() else { return };
    let old = fx.dir.join("old.sqlite3");
    std::fs::copy(&fx.master, &old).unwrap();
    {
        let con = Connection::open(&old).unwrap();
        con.execute_batch(
            "DROP TABLE team_members; DROP TABLE teams; \
             ALTER TABLE field_definitions DROP COLUMN team_key;",
        )
        .unwrap();
    }
    let conn = open_readonly(&old).unwrap();
    assert!(field(&conn, "review_state").team_key.is_none());
    assert!(teams_of(&conn, "alice").unwrap().is_empty());
    // everybody may edit it, exactly like with the app version that wrote the snapshot
    let mut queue = fx.queue("dave");
    let p1 = id_of(&conn, "p1");
    let review = field(&conn, "review_state");
    Editor::new(&conn, &mut queue, 1)
        .set_value_from_input(EntityType::Proposal, &p1, &review.id, "done")
        .unwrap();
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    assert!(ctx.columns().iter().all(|c| c.team_key.is_none()));
    assert!(record_detail_as(&conn, &ctx, &p1, Some("dave")).is_ok());
}
