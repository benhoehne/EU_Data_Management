//! Editing core (plan B6/B6a) on a miniature snapshot: queue, typed edits, overlay, flush,
//! reconcile/conflicts, match decisions, PI helpers. No Python needed; the Python ingest is
//! exercised in `editing_python.rs`.

mod edit_support;

use std::path::Path;

use edit_support::{assert_valid_file, files_below};
use explorer_core::changeset::{
    CandidateStatus, Decision, EntityType, FieldType, MatchKind, Operation,
};
use explorer_core::db::open_readonly;
use explorer_core::edit::{EditOutcome, Editor, NewField};
use explorer_core::error::Error;
use explorer_core::matches::{
    list_merges, list_open_candidates, open_candidate_count, record_brief, resolve_record,
};
use explorer_core::overlay::{overlay_page, record_detail, MarkState};
use explorer_core::pending::{ConflictOrigin, EntryState, PendingQueue};
use explorer_core::pi::{normalise_pi, pi_missing_ids, pi_suggestions};
use explorer_core::query::{Cell, Context, Entity, Page, Row};
use explorer_core::reconcile::{
    conflict_views, held_status, reconcile, resolve_conflict, ConflictAction, ConflictKind,
    Resolution,
};
use explorer_core::testkit::{ids::*, mini_snapshot};
use rusqlite::Connection;
use serde_json::{json, Value};

struct Env {
    tmp: tempfile::TempDir,
    conn: Connection,
}

impl Env {
    fn new() -> Env {
        let tmp = tempfile::tempdir().unwrap();
        drop(mini_snapshot(&tmp.path().join("snap.sqlite3")));
        let conn = open_readonly(&tmp.path().join("snap.sqlite3")).unwrap();
        Env { tmp, conn }
    }
    fn queue(&self) -> PendingQueue {
        PendingQueue::open(&self.tmp.path().join("appdata"), "alice").unwrap()
    }
    fn shared(&self) -> std::path::PathBuf {
        self.tmp.path().join("shared")
    }
    /// The shared folder, mounted (exists).
    fn shared_created(&self) -> std::path::PathBuf {
        std::fs::create_dir_all(self.shared()).unwrap();
        self.shared()
    }
    /// A newer snapshot: apply SQL to a writable copy and reopen read-only.
    fn next_snapshot(&mut self, sql: &str) {
        let path = self.tmp.path().join("snap2.sqlite3");
        std::fs::copy(self.tmp.path().join("snap.sqlite3"), &path).unwrap();
        {
            let c = Connection::open(&path).unwrap();
            c.execute_batch(sql).unwrap();
        }
        self.conn = open_readonly(&path).unwrap();
    }
}

fn editor<'a>(env: &'a Env, queue: &'a mut PendingQueue) -> Editor<'a> {
    Editor::new(&env.conn, queue, 1)
}

fn set_op(queue: &PendingQueue, index: usize) -> (u64, Value) {
    match &queue.entries()[index].operation {
        Operation::SetValue {
            base_value_version,
            value,
            ..
        } => (*base_value_version, value.clone()),
        other => panic!("not a set_value: {other:?}"),
    }
}

// ------------------------------------------------------------------------------- queue

#[test]
fn the_queue_survives_a_restart_and_leaves_no_temp_file() {
    let env = Env::new();
    let mut queue = env.queue();
    editor(&env, &mut queue)
        .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "hello")
        .unwrap();
    let before = queue.entries().to_vec();
    drop(queue);
    let again = env.queue();
    assert_eq!(again.entries(), before.as_slice());
    let names: Vec<_> = files_below(&env.tmp.path().join("appdata"));
    assert_eq!(names.len(), 1, "{names:?}");
    // a damaged file is an error, never silently replaced
    std::fs::write(again.path(), b"{ not json").unwrap();
    assert!(PendingQueue::open(&env.tmp.path().join("appdata"), "alice").is_err());
    // queues are per user
    assert!(PendingQueue::open(&env.tmp.path().join("appdata"), "bob")
        .unwrap()
        .is_empty());
}

// ------------------------------------------------------------------------------- edits

#[test]
fn set_value_is_typed_and_carries_the_snapshot_version() {
    let env = Env::new();
    let mut queue = env.queue();
    let mut ed = editor(&env, &mut queue);
    // existing value (version 1) and a cell without a row (version 0)
    ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "changed")
        .unwrap();
    ed.set_value_from_input(EntityType::Proposal, P2, F_NOTES, "fresh")
        .unwrap();
    ed.set_value_from_input(EntityType::Proposal, P1, F_AMOUNT, "12.5")
        .unwrap();
    ed.set_value_from_input(EntityType::Proposal, P2, F_AMOUNT, "7")
        .unwrap();
    ed.set_value_from_input(EntityType::Proposal, P1, F_PI, "Mustermann, Erika M.")
        .unwrap();
    assert_eq!(set_op(&queue, 0), (1, json!("changed")));
    assert_eq!(set_op(&queue, 1), (0, json!("fresh")));
    assert_eq!(set_op(&queue, 2), (1, json!(12.5)));
    assert_eq!(set_op(&queue, 3), (0, json!(7)));
    assert_eq!(set_op(&queue, 4), (2, json!("Mustermann, Erika M.")));
    // the base text (what the user saw) is kept for the conflict view
    assert_eq!(
        queue.entries()[0].base_value.as_deref(),
        Some("kick-off done")
    );
}

#[test]
fn invalid_edits_are_refused_before_queueing() {
    let env = Env::new();
    let mut queue = env.queue();
    let mut ed = editor(&env, &mut queue);
    let err = |r: explorer_core::Result<EditOutcome>| match r {
        Err(Error::Edit(m)) => m,
        other => panic!("expected an edit error, got {other:?}"),
    };
    assert!(
        err(ed.set_value_from_input(EntityType::Proposal, P1, F_AMOUNT, "12,5")).contains("number")
    );
    assert!(
        err(ed.set_value_from_input(EntityType::Proposal, P1, F_PRIO, "urgent"))
            .contains("choices")
    );
    assert!(
        err(ed.set_value_from_input(EntityType::Proposal, P1, F_PORTAL, "x")).contains("portal")
    );
    assert!(
        err(ed.set_value_from_input(EntityType::Proposal, P1, F_OLD, "x")).contains("archived")
    );
    assert!(
        err(ed.set_value_from_input(EntityType::Project, J1, F_NOTES, "x"))
            .contains("another record type")
    );
    assert!(
        err(ed.set_value_from_input(EntityType::Proposal, "nope", F_NOTES, "x"))
            .contains("unknown")
    );
    assert!(
        err(ed.set_value_from_input(EntityType::Proposal, P1, "no-field", "x"))
            .contains("unknown field")
    );
    assert!(err(ed.set_value(EntityType::Proposal, P1, F_AMOUNT, json!("9"))).contains("number"));
    assert!(queue.is_empty());
}

#[test]
fn editing_a_merged_record_edits_the_survivor() {
    let env = Env::new();
    let mut queue = env.queue();
    editor(&env, &mut queue)
        .set_value_from_input(EntityType::Proposal, P3, F_NOTES, "via old id")
        .unwrap();
    match &queue.entries()[0].operation {
        Operation::SetValue { entity_id, .. } => assert_eq!(entity_id, P2),
        _ => unreachable!(),
    }
}

#[test]
fn editing_a_cell_again_replaces_reverts_or_does_nothing() {
    let env = Env::new();
    let mut queue = env.queue();
    let mut ed = editor(&env, &mut queue);
    let first = ed
        .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "a")
        .unwrap();
    assert!(matches!(first, EditOutcome::Queued { .. }));
    let second = ed
        .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "b")
        .unwrap();
    assert!(matches!(second, EditOutcome::Replaced { .. }));
    assert_eq!(queue.len(), 1);
    assert_eq!(set_op(&queue, 0), (1, json!("b")));
    // back to the stored value: the pending change disappears
    let mut ed = editor(&env, &mut queue);
    assert_eq!(
        ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "kick-off done")
            .unwrap(),
        EditOutcome::Reverted
    );
    assert!(queue.is_empty());
    // entering the stored value again changes nothing
    let mut ed = editor(&env, &mut queue);
    assert_eq!(
        ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "kick-off done")
            .unwrap(),
        EditOutcome::Unchanged
    );
    // blank clears
    let mut ed = editor(&env, &mut queue);
    ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "  ")
        .unwrap();
    assert_eq!(set_op(&queue, 0), (1, Value::Null));
}

#[test]
fn bulk_pi_is_one_changeset_with_one_set_value_per_row() {
    let env = Env::new();
    let mut queue = env.queue();
    let ids: Vec<String> = [P1, P2, P4, P3].iter().map(|s| s.to_string()).collect();
    let outcome = editor(&env, &mut queue)
        .set_pi(EntityType::Proposal, &ids, "Prof. Dr. Erika Mustermann")
        .unwrap();
    // P3 resolves to P2 (already in the list): three distinct rows
    assert_eq!(outcome.queued, 3);
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    assert_eq!(report.written.len(), 1);
    let cs = assert_valid_file(&report.written[0].path);
    assert_eq!(cs.operations.len(), 3);
    let mut seen = Vec::new();
    for op in &cs.operations {
        match op {
            Operation::SetValue {
                entity_id,
                field_id,
                value,
                base_value_version,
                ..
            } => {
                assert_eq!(field_id, F_PI);
                assert_eq!(value, &json!("Prof. Dr. Erika Mustermann"));
                seen.push((entity_id.clone(), *base_value_version));
            }
            other => panic!("{other:?}"),
        }
    }
    seen.sort();
    assert_eq!(
        seen,
        vec![
            (P1.to_string(), 2),
            (P2.to_string(), 1),
            (P4.to_string(), 0)
        ]
    );
    // all or nothing: one unknown id queues nothing
    let mut queue2 = PendingQueue::open(&env.tmp.path().join("other"), "alice").unwrap();
    let bad = vec![P1.to_string(), "unknown".to_string()];
    assert!(editor(&env, &mut queue2)
        .set_pi(EntityType::Proposal, &bad, "X")
        .is_err());
    assert!(queue2.is_empty());
}

#[test]
fn define_field_is_validated_and_usable_in_the_same_queue() {
    let env = Env::new();
    let mut queue = env.queue();
    let new = |key: &str, ft: FieldType, choices: Option<Vec<&str>>| NewField {
        entity_type: EntityType::Proposal,
        key: key.into(),
        label: "Label".into(),
        field_type: ft,
        is_match_key: false,
        choices: choices.map(|c| c.into_iter().map(String::from).collect()),
        team: None,
        personal: false,
    };
    let mut ed = editor(&env, &mut queue);
    for bad in [
        new("Bad Key", FieldType::Text, None),
        new("notes", FieldType::Text, None),         // exists
        new("legacy", FieldType::Text, None),        // archived
        new("title", FieldType::Text, None),         // portal column
        new("c1", FieldType::Choice, None),          // choice needs choices
        new("c2", FieldType::Text, Some(vec!["a"])), // only choice has choices
        new("c3", FieldType::Choice, Some(vec!["a", "a"])),
    ] {
        assert!(ed.define_field(bad).is_err());
    }
    let field_id = ed
        .define_field(new("deadline_note", FieldType::Text, None))
        .unwrap();
    assert!(ed
        .define_field(new("deadline_note", FieldType::Number, None))
        .is_err());
    ed.set_value_from_input(EntityType::Proposal, P1, &field_id, "soon")
        .unwrap();
    assert_eq!(set_op(&queue, 1), (0, json!("soon")));
    // the pending field shows up in the record detail, with the pending value
    let detail = record_detail(&env.conn, EntityType::Proposal, P1, Some(&queue))
        .unwrap()
        .unwrap();
    let f = detail
        .fields
        .iter()
        .find(|f| f.field.id == field_id)
        .unwrap();
    assert!(f.field.pending);
    assert_eq!(f.effective.as_deref(), Some("soon"));
    // one changeset: define_field first, then the value; schema-valid
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    let cs = assert_valid_file(&report.written[0].path);
    assert!(matches!(cs.operations[0], Operation::DefineField { .. }));
    assert!(matches!(cs.operations[1], Operation::SetValue { .. }));
}

#[test]
fn add_choices_is_validated_deduplicated_and_usable_in_the_same_queue() {
    let env = Env::new();
    let mut queue = env.queue();
    let mut ed = editor(&env, &mut queue);
    let v = |list: &[&str]| list.iter().map(|s| s.to_string()).collect::<Vec<_>>();
    // refused: unknown, portal, archived, not a choice field, blank input, too long
    assert!(ed.add_choices("nope", &v(&["x"])).is_err());
    assert!(ed.add_choices(F_PORTAL, &v(&["x"])).is_err());
    assert!(ed.add_choices(F_OLD, &v(&["x"])).is_err());
    assert!(ed.add_choices(F_NOTES, &v(&["x"])).is_err());
    assert!(ed.add_choices(F_PRIO, &v(&["", "  "])).is_err());
    assert!(ed.add_choices(F_PRIO, &v(&[&"x".repeat(101)])).is_err());
    // existing values (also after trimming) and repeats are skipped; the rest is queued in order
    let added = ed
        .add_choices(F_PRIO, &v(&["high", " urgent ", "blocked", "urgent"]))
        .unwrap();
    assert_eq!(added, v(&["urgent", "blocked"]));
    // asking again for the same values queues nothing
    assert!(ed
        .add_choices(F_PRIO, &v(&["urgent", "low"]))
        .unwrap()
        .is_empty());
    // the pending value is accepted by a typed edit before the operator has ingested it ...
    ed.set_value_from_input(EntityType::Proposal, P1, F_PRIO, "urgent")
        .unwrap();
    // ... but a value nobody added is still refused
    assert!(ed
        .set_value_from_input(EntityType::Proposal, P1, F_PRIO, "nonsense")
        .is_err());
    assert_eq!(queue.entries().len(), 2);
    assert!(matches!(
        &queue.entries()[0].operation,
        Operation::AddChoices { choices, .. } if choices == &v(&["urgent", "blocked"])
    ));
    // one schema-valid changeset: add_choices first, then the value
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    let cs = assert_valid_file(&report.written[0].path);
    assert!(matches!(cs.operations[0], Operation::AddChoices { .. }));
    assert!(matches!(cs.operations[1], Operation::SetValue { .. }));
}

#[test]
fn add_choices_on_a_field_defined_in_the_same_queue_and_the_conflict_view() {
    let mut env = Env::new();
    let mut queue = env.queue();
    {
        let mut ed = editor(&env, &mut queue);
        let field_id = ed
            .define_field(NewField {
                entity_type: EntityType::Project,
                key: "stage".into(),
                label: "Stage".into(),
                field_type: FieldType::Choice,
                is_match_key: false,
                choices: Some(vec!["a".into()]),
                team: None,
                personal: false,
            })
            .unwrap();
        assert_eq!(
            ed.add_choices(&field_id, &["a".into(), "b".into()])
                .unwrap(),
            vec!["b".to_string()]
        );
    }
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    let id = report.written[0].changeset_id.clone();
    // the operator found the add_choices in conflict
    env.next_snapshot(&format!(
        "INSERT INTO applied_changesets VALUES ('{id}','partial','1 of 2 operations conflicted',\
'2026-04-01T10:00:00Z','operator','[{{\"op_index\":0,\"status\":\"applied\"}},\
{{\"op_index\":1,\"status\":\"conflict\",\"reason\":\"field is archived\"}}]','0.0.2',1);"
    ));
    let r = reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!((r.cleared, r.conflicts), (1, 1));
    let views = conflict_views(&env.conn, &queue).unwrap();
    assert_eq!(views.len(), 1);
    assert_eq!(views[0].kind, ConflictKind::AddChoices);
    assert_eq!(views[0].reason, "field is archived");
    assert_eq!(views[0].origin, ConflictOrigin::Ingest);
}

// ------------------------------------------------------------------------------- flush

#[test]
fn an_unreachable_folder_keeps_the_queue_and_the_retry_writes_the_same_changeset() {
    let env = Env::new();
    let mut queue = env.queue();
    editor(&env, &mut queue)
        .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "offline edit")
        .unwrap();
    let missing = env.tmp.path().join("not-mounted");
    let error = queue.flush(&missing, "0.0.2").unwrap_err();
    assert!(matches!(error, Error::FolderMissing(_)), "{error}");
    assert!(!missing.exists(), "the folder must not be created");
    assert_eq!(queue.len(), 1);
    let staged_id = match &queue.entries()[0].state {
        EntryState::Staged { changeset_id, .. } => changeset_id.clone(),
        other => panic!("{other:?}"),
    };
    // survives a restart while offline
    drop(queue);
    let mut queue = env.queue();
    assert_eq!(queue.len(), 1);
    // more edits while offline: they wait in their own batch
    editor(&env, &mut queue)
        .set_value_from_input(EntityType::Proposal, P2, F_NOTES, "second")
        .unwrap();
    // folder reachable again
    std::fs::create_dir_all(env.shared()).unwrap();
    let report = queue.flush(&env.shared(), "0.0.2").unwrap();
    assert_eq!(report.written.len(), 2);
    assert_eq!(report.written[0].changeset_id, staged_id);
    assert!(queue
        .entries()
        .iter()
        .all(|e| matches!(e.state, EntryState::Sent { .. })));
    // only inbox/<user>/<id>.json was written, nothing else in the shared folder
    let files = files_below(&env.shared());
    assert_eq!(files.len(), 2, "{files:?}");
    for file in &files {
        assert!(
            file.starts_with(Path::new("EU-Data-Explorer/inbox/alice")),
            "{file:?}"
        );
        assert_valid_file(&env.shared().join(file));
    }
    // a second flush has nothing to do
    assert!(queue
        .flush(&env.shared(), "0.0.2")
        .unwrap()
        .written
        .is_empty());
}

// ------------------------------------------------------------------------------- overlay

fn page(columns: &[&str], rows: Vec<(&str, Vec<Cell>)>) -> Page {
    Page {
        total: rows.len() as u64,
        rows: rows
            .into_iter()
            .map(|(id, cells)| Row {
                id: id.into(),
                cells,
            })
            .collect(),
        page: 1,
        page_size: 50,
        columns: columns.iter().map(|c| c.to_string()).collect(),
    }
}

#[test]
fn pending_values_are_overlaid_and_marked_without_touching_other_rows() {
    let env = Env::new();
    let mut queue = env.queue();
    {
        let mut ed = editor(&env, &mut queue);
        ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "pending note")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, P1, F_AMOUNT, "12.5")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, P2, F_NOTES, "  ")
            .unwrap();
    }
    queue.flush(&env.shared_created(), "0.0.2").unwrap(); // sent entries show as Sent
    let ctx = Context::load(&env.conn, Entity::Proposals, ORG, "Europe/Brussels").unwrap();
    let base = page(
        &["acronym", "field:notes", "field:amount"],
        vec![
            (
                P1,
                vec![
                    Cell::Text("ALPHA".into()),
                    Cell::Text("kick-off done".into()),
                    Cell::Float(9.0),
                ],
            ),
            (P4, vec![Cell::Text("GAMMA".into()), Cell::Null, Cell::Null]),
        ],
    );
    let out = overlay_page(&ctx, &base, &queue);
    assert_eq!(out.rows[0].cells[0], Cell::Text("ALPHA".into()));
    assert_eq!(out.rows[0].cells[1], Cell::Text("pending note".into()));
    assert_eq!(out.rows[0].cells[2], Cell::Float(12.5));
    assert_eq!(out.rows[0].pending.len(), 2);
    assert!(out.rows[0]
        .pending
        .iter()
        .all(|p| p.mark.state == MarkState::Sent));
    // untouched row identical, no marks
    assert_eq!(out.rows[1].cells, base.rows[1].cells);
    assert!(out.rows[1].pending.is_empty());
    // the input page is not modified (query semantics stay as they are)
    assert_eq!(base.rows[0].cells[1], Cell::Text("kick-off done".into()));

    // a pending clear shows as empty
    let mut queue2 = PendingQueue::open(&env.tmp.path().join("q2"), "alice").unwrap();
    editor(&env, &mut queue2)
        .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "")
        .unwrap();
    let out = overlay_page(&ctx, &base, &queue2);
    assert_eq!(out.rows[0].cells[1], Cell::Null);
    assert_eq!(out.rows[0].pending[0].mark.state, MarkState::Queued);
}

#[test]
fn record_detail_resolves_old_ids_and_shows_pending_values() {
    let env = Env::new();
    let mut queue = env.queue();
    editor(&env, &mut queue)
        .set_value_from_input(EntityType::Proposal, P2, F_NOTES, "n")
        .unwrap();
    // asking for the merged record gives the survivor
    let detail = record_detail(&env.conn, EntityType::Proposal, P3, Some(&queue))
        .unwrap()
        .unwrap();
    assert_eq!(detail.id, P2);
    assert_eq!(detail.redirected_from.as_deref(), Some(P3));
    let notes = detail
        .fields
        .iter()
        .find(|f| f.field.key == "notes")
        .unwrap();
    assert_eq!(notes.value, None);
    assert_eq!(notes.effective.as_deref(), Some("n"));
    assert!(notes.pending.is_some());
    // pi first; archived and portal-owned fields are not editable fields of the detail
    assert_eq!(detail.fields[0].field.key, "pi");
    assert!(detail
        .fields
        .iter()
        .all(|f| f.field.key != "legacy" && f.field.key != "portalish"));
    assert!(detail
        .portal
        .iter()
        .all(|(k, _)| k != "source_hash" && k != "merged_into"));
    assert!(record_detail(&env.conn, EntityType::Proposal, "nope", None)
        .unwrap()
        .is_none());
    assert_eq!(
        resolve_record(&env.conn, EntityType::Proposal, P3)
            .unwrap()
            .unwrap()
            .id,
        P2
    );
    assert_eq!(
        resolve_record(&env.conn, EntityType::Proposal, P1)
            .unwrap()
            .unwrap()
            .redirected_from,
        None
    );
}

// ------------------------------------------------------------------------------- reconcile

fn insert_applied(env: &mut Env, id: &str, status: &str, reason: Option<&str>, results: Value) {
    let sql = format!(
        "INSERT INTO applied_changesets VALUES ('{id}', '{status}', {}, '2026-04-01T10:00:00Z', \
         'operator', '{}', '0.0.2', 1);",
        reason.map_or("NULL".to_string(), |r| format!("'{r}'")),
        results.to_string().replace('\'', "''")
    );
    env.next_snapshot(&sql);
}

#[test]
fn held_entries_wait_for_the_operator_until_the_hold_is_resolved() {
    let mut env = Env::new();
    let mut queue = env.queue();
    {
        let mut ed = editor(&env, &mut queue);
        ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "mine")
            .unwrap();
    }
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    let id = report.written[0].changeset_id.clone();
    // contract v1.5: the ingest held the operation (changeset status stays `partial`)
    let held_row = format!(
        "CREATE TABLE held_operations (id INTEGER PRIMARY KEY, changeset_id TEXT, op_index INTEGER, \
         author TEXT, entity_type TEXT, entity_id TEXT, field_id TEXT, held_value TEXT, \
         base_value_version INTEGER, current_value TEXT, current_version INTEGER, created_at TEXT, \
         status TEXT, decision TEXT, resolved_value TEXT, decided_by TEXT, decided_at TEXT);
         INSERT INTO held_operations VALUES (1,'{id}',0,'alice','proposal','{P1}','{F_NOTES}','mine',\
         1,'theirs',2,'t','open',NULL,NULL,NULL,NULL);\
         UPDATE entity_field_values SET updated_by='bob', value='theirs', value_version=2 \
         WHERE field_id='{F_NOTES}' AND entity_id='{P1}';"
    );
    let applied = format!(
        "INSERT INTO applied_changesets VALUES ('{id}','partial','1 held for the operator',\
         '2026-04-01T10:00:00Z','alice','[{{\"op_index\":0,\"status\":\"held\",\"reason\":\"held\"}}]',\
         '0.0.2',1);"
    );
    env.next_snapshot(&format!("{applied}{held_row}"));
    let r = reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!((r.cleared, r.conflicts, r.held), (0, 0, 1));
    assert_eq!(queue.len(), 1);
    assert!(queue.conflicts().next().is_none());
    assert!(conflict_views(&env.conn, &queue).unwrap().is_empty());
    let h = held_status(&env.conn, &id, 0).unwrap().unwrap();
    assert_eq!(h.status, "open");
    // display: a separate "held" state, not sent, not a conflict; the other author is named
    let summary = explorer_core::editing_view::pending_summary(&env.conn, &queue);
    assert_eq!(
        (
            summary.unsent,
            summary.sent,
            summary.held,
            summary.conflicts
        ),
        (0, 0, 1, 0)
    );
    assert_eq!(
        summary.items[0].state,
        explorer_core::editing_view::ItemState::Held
    );
    assert!(!summary.items[0].can_discard);
    let other = summary.items[0].held_other.clone();
    assert_eq!(other.as_deref(), Some("bob"));
    let detail = record_detail(&env.conn, EntityType::Proposal, P1, Some(&queue))
        .unwrap()
        .unwrap();
    let notes = detail
        .fields
        .iter()
        .find(|f| f.field.id == F_NOTES)
        .unwrap();
    assert_eq!(notes.pending.as_ref().unwrap().state, MarkState::Held);
    assert_eq!(notes.pending.as_ref().unwrap().held_other, other);
    // the note survives a restart of the app
    let reopened = PendingQueue::open(&env.tmp.path().join("appdata"), "alice").unwrap();
    assert!(matches!(
        reopened.entries()[0].state,
        EntryState::Sent { held: Some(_), .. }
    ));
    // reconcile is idempotent while the hold is open
    assert_eq!(reconcile(&env.conn, &mut queue).unwrap().held, 1);
    // the operator resolved it: the entry is cleared, the outcome stays readable
    env.next_snapshot(&format!(
        "{applied}{held_row}UPDATE held_operations SET status='resolved', decision='keep_current', \
         resolved_value='theirs', decided_by='operator' WHERE id=1;"
    ));
    let r = reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!((r.cleared, r.conflicts, r.held), (1, 0, 0));
    assert!(queue.is_empty());
    // the decision is reported once, survives a restart and is gone after dismissing
    let summary = explorer_core::editing_view::pending_summary(&env.conn, &queue);
    assert_eq!(summary.held, 0);
    assert_eq!(summary.outcomes.len(), 1);
    assert_eq!(summary.outcomes[0].decision, "keep_current");
    assert_eq!(
        summary.outcomes[0].resolved_value.as_deref(),
        Some("theirs")
    );
    assert!(summary.outcomes[0].text.contains("mine"));
    // reconciling the same snapshot again does not report it twice
    reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!(queue.outcomes().len(), 1);
    let mut reopened = PendingQueue::open(&env.tmp.path().join("appdata"), "alice").unwrap();
    assert_eq!(reopened.outcomes().len(), 1);
    assert_eq!(reopened.dismiss_outcomes().unwrap(), 1);
    let again = PendingQueue::open(&env.tmp.path().join("appdata"), "alice").unwrap();
    assert!(again.outcomes().is_empty());
    let h = held_status(&env.conn, &id, 0).unwrap().unwrap();
    assert_eq!(h.decision.as_deref(), Some("keep_current"));
    assert_eq!(h.resolved_value.as_deref(), Some("theirs"));
}

#[test]
fn held_without_a_held_table_keeps_waiting_and_other_statuses_still_clear() {
    let mut env = Env::new();
    let mut queue = env.queue();
    {
        let mut ed = editor(&env, &mut queue);
        ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "mine")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, P2, F_NOTES, "other")
            .unwrap();
    }
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    let id = report.written[0].changeset_id.clone();
    insert_applied(
        &mut env,
        &id,
        "partial",
        Some("1 held for the operator"),
        json!([{"op_index": 0, "status": "held"}, {"op_index": 1, "status": "noop"}]),
    );
    let r = reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!((r.cleared, r.conflicts, r.held), (1, 0, 1));
    assert!(held_status(&env.conn, &id, 0).unwrap().is_none());
}

#[test]
fn applied_entries_are_cleared_and_conflicting_ones_become_conflicts() {
    let mut env = Env::new();
    let mut queue = env.queue();
    {
        let mut ed = editor(&env, &mut queue);
        ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "mine")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, P2, F_NOTES, "other")
            .unwrap();
    }
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    let id = report.written[0].changeset_id.clone();
    // not in the snapshot yet: nothing changes
    let r = reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!((r.cleared, r.conflicts, r.waiting), (0, 0, 2));
    // the operator applied op 1 and found op 0 in conflict; somebody else changed P1/notes
    env.next_snapshot(&format!(
        "UPDATE entity_field_values SET value='theirs', value_version=2, updated_by='bob' \
         WHERE entity_id='{P1}' AND field_id='{F_NOTES}';
         INSERT INTO entity_field_values VALUES ('proposal','{P2}','{F_NOTES}','other',1,'alice','t');
         INSERT INTO applied_changesets VALUES ('{id}','partial','1 of 2 operations conflicted',\
         '2026-04-01T10:00:00Z','alice','[{{\"op_index\":0,\"status\":\"conflict\",\"reason\":\
         \"base_value_version 1 != current 2\"}},{{\"op_index\":1,\"status\":\"applied\"}}]','0.0.2',1);"
    ));
    let r = reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!((r.cleared, r.conflicts), (1, 1));
    assert_eq!(queue.len(), 1);
    let views = conflict_views(&env.conn, &queue).unwrap();
    assert_eq!(views.len(), 1);
    let v = &views[0];
    assert_eq!(v.kind, ConflictKind::SetValue);
    assert_eq!(v.origin, ConflictOrigin::Ingest);
    assert!(v.reason.contains("base_value_version"));
    assert_eq!(v.base.as_deref(), Some("kick-off done"));
    assert_eq!(v.yours.as_deref(), Some("mine"));
    let current = v.current.as_ref().unwrap();
    assert_eq!(current.value.as_deref(), Some("theirs"));
    assert_eq!(current.version, 2);
    assert_eq!(current.updated_by.as_deref(), Some("bob"));
    assert_eq!(v.record.as_ref().unwrap().acronym.as_deref(), Some("ALPHA"));
    assert_eq!(
        v.actions,
        vec![ConflictAction::ReapplyOnCurrent, ConflictAction::Discard]
    );
    // reconcile is idempotent
    let again = reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!((again.cleared, again.conflicts, again.stale), (0, 0, 0));

    // re-apply on current: same value, base = current version, back in the queue
    let entry_id = v.entry_id.clone();
    let res = resolve_conflict(
        &env.conn,
        &mut queue,
        &entry_id,
        ConflictAction::ReapplyOnCurrent,
        5,
    )
    .unwrap();
    assert_eq!(res, Resolution::Requeued);
    assert_eq!(set_op(&queue, 0), (2, json!("mine")));
    assert_eq!(queue.entries()[0].base_value.as_deref(), Some("theirs"));
    assert_eq!(queue.entries()[0].base_snapshot_seq, 5);
    assert!(conflict_views(&env.conn, &queue).unwrap().is_empty());
    // ... and it goes out as a NEW changeset
    let second = queue.flush(&env.shared(), "0.0.2").unwrap();
    assert_eq!(second.written.len(), 1);
    assert_ne!(second.written[0].changeset_id, id);
}

#[test]
fn a_rejected_changeset_turns_all_its_entries_into_conflicts_that_can_be_discarded() {
    let mut env = Env::new();
    let mut queue = env.queue();
    editor(&env, &mut queue)
        .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "x")
        .unwrap();
    let id = queue.flush(&env.shared_created(), "0.0.2").unwrap().written[0]
        .changeset_id
        .clone();
    insert_applied(
        &mut env,
        &id,
        "rejected",
        Some("unsupported format_version"),
        Value::Null,
    );
    reconcile(&env.conn, &mut queue).unwrap();
    let views = conflict_views(&env.conn, &queue).unwrap();
    assert_eq!(views[0].origin, ConflictOrigin::Rejected);
    assert_eq!(views[0].reason, "unsupported format_version");
    assert_eq!(
        resolve_conflict(
            &env.conn,
            &mut queue,
            &views[0].entry_id,
            ConflictAction::Discard,
            2
        )
        .unwrap(),
        Resolution::Discarded
    );
    assert!(queue.is_empty());
    // C6: the discard can be undone: the same conflict entry is back, nothing was sent anywhere
    let id = views[0].entry_id.clone();
    assert_eq!(queue.undo_remove().unwrap(), vec![id.clone()]);
    let restored = conflict_views(&env.conn, &queue).unwrap();
    assert_eq!(restored.len(), 1);
    assert_eq!(restored[0].entry_id, id);
    assert_eq!(restored[0].reason, "unsupported format_version");
}

#[test]
fn an_unsent_edit_on_a_value_that_changed_meanwhile_is_a_stale_conflict() {
    let mut env = Env::new();
    let mut queue = env.queue();
    {
        let mut ed = editor(&env, &mut queue);
        ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "mine")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, P1, F_AMOUNT, "20")
            .unwrap();
    }
    env.next_snapshot(&format!(
        "UPDATE entity_field_values SET value='theirs', value_version=2, updated_by='bob' \
         WHERE entity_id='{P1}' AND field_id='{F_NOTES}';
         UPDATE entity_field_values SET value='20', value_version=2, updated_by='bob' \
         WHERE entity_id='{P1}' AND field_id='{F_AMOUNT}';"
    ));
    let r = reconcile(&env.conn, &mut queue).unwrap();
    // the amount already is 20: nothing left to send; the notes edit would conflict for sure
    assert_eq!((r.stale, r.cleared), (1, 1));
    let views = conflict_views(&env.conn, &queue).unwrap();
    assert_eq!(views.len(), 1);
    assert_eq!(views[0].origin, ConflictOrigin::Stale);
    assert!(views[0].reason.contains("bob"));
    // a conflict entry is never flushed
    assert!(queue
        .flush(&env.shared_created(), "0.0.2")
        .unwrap()
        .written
        .is_empty());
    // editing the same cell again supersedes the conflict
    let mut ed = Editor::new(&env.conn, &mut queue, 2);
    ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "mine again")
        .unwrap();
    assert_eq!(queue.len(), 1);
    assert_eq!(set_op(&queue, 0), (2, json!("mine again")));
}

#[test]
fn a_chained_edit_behind_a_sent_one_is_not_called_stale() {
    let env = Env::new();
    let mut queue = env.queue();
    editor(&env, &mut queue)
        .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "one")
        .unwrap();
    queue.flush(&env.shared_created(), "0.0.2").unwrap();
    editor(&env, &mut queue)
        .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "two")
        .unwrap();
    // predicted base = sent base + 1
    assert_eq!(set_op(&queue, 1), (2, json!("two")));
    let r = reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!((r.stale, r.conflicts, r.waiting), (0, 0, 1));
    assert_eq!(queue.len(), 2);
}

// ------------------------------------------------------------------------------- matches

#[test]
fn open_candidates_are_grouped_by_kind_sorted_and_carry_evidence() {
    let env = Env::new();
    let mut queue = env.queue();
    assert_eq!(open_candidate_count(&env.conn).unwrap(), 3);
    let groups = list_open_candidates(&env.conn, Some(&queue)).unwrap();
    let kinds: Vec<MatchKind> = groups.iter().map(|g| g.kind).collect();
    assert_eq!(
        kinds,
        vec![
            MatchKind::SameProposal,
            MatchKind::Duplicate,
            MatchKind::Resubmission,
            MatchKind::ProposalProject
        ]
    );
    assert_eq!(groups[0].candidates.len(), 1);
    assert!(
        groups[1].candidates.is_empty(),
        "accepted candidates are not listed"
    );
    let same = &groups[0].candidates[0];
    assert_eq!(same.id, C_SAME);
    assert_eq!(
        same.left.as_ref().unwrap().acronym.as_deref(),
        Some("ALPHA")
    );
    assert_eq!(same.right.as_ref().unwrap().pi, None);
    assert_eq!(
        same.left.as_ref().unwrap().pi.as_deref(),
        Some("Mustermann, Erika")
    );
    let names: Vec<&str> = same.signals.iter().map(|s| s.name.as_str()).collect();
    assert_eq!(names, vec!["call_equal", "title_similarity"]);
    assert_eq!(
        groups[3].candidates[0].right.as_ref().unwrap().entity_type,
        EntityType::Project
    );
    // a pending decision is marked, not applied
    editor(&env, &mut queue)
        .decide_match(C_SAME, Decision::Accept)
        .unwrap();
    let groups = list_open_candidates(&env.conn, Some(&queue)).unwrap();
    let pending = groups[0].candidates[0].pending.as_ref().unwrap();
    assert_eq!(pending.decision, Decision::Accept);
    assert!(!pending.sent);
    assert_eq!(open_candidate_count(&env.conn).unwrap(), 3);
}

#[test]
fn decide_match_uses_base_status_open_and_only_open_candidates() {
    let env = Env::new();
    let mut queue = env.queue();
    let mut ed = editor(&env, &mut queue);
    assert!(ed.decide_match(C_DONE, Decision::Accept).is_err());
    assert!(ed.decide_match("unknown", Decision::Accept).is_err());
    let first = ed.decide_match(C_SAME, Decision::Accept).unwrap();
    // deciding again before the flush replaces the decision (same entry)
    assert_eq!(ed.decide_match(C_SAME, Decision::Reject).unwrap(), first);
    ed.decide_match(C_RESUB, Decision::Accept).unwrap();
    assert_eq!(queue.len(), 2);
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    let cs = assert_valid_file(&report.written[0].path);
    assert_eq!(
        cs.operations[0],
        Operation::DecideMatch {
            candidate_id: C_SAME.into(),
            decision: Decision::Reject,
            base_status: CandidateStatus::Open,
        }
    );
    // after sending, deciding again is refused
    assert!(editor(&env, &mut queue)
        .decide_match(C_SAME, Decision::Accept)
        .is_err());
}

#[test]
fn a_decision_overtaken_by_another_user_becomes_a_conflict() {
    let mut env = Env::new();
    let mut queue = env.queue();
    {
        let mut ed = editor(&env, &mut queue);
        ed.decide_match(C_SAME, Decision::Accept).unwrap();
        ed.decide_match(C_RESUB, Decision::Accept).unwrap();
    }
    // before sending: bob decided C_SAME in the meantime
    env.next_snapshot(&format!(
        "UPDATE match_candidates SET status='rejected', decided_by='bob' WHERE id='{C_SAME}';"
    ));
    let r = reconcile(&env.conn, &mut queue).unwrap();
    assert_eq!(r.stale, 1);
    let views = conflict_views(&env.conn, &queue).unwrap();
    assert_eq!(views.len(), 1);
    assert_eq!(views[0].kind, ConflictKind::DecideMatch);
    assert!(
        views[0].reason.contains("rejected by bob"),
        "{}",
        views[0].reason
    );
    let c = views[0].candidate.as_ref().unwrap();
    assert_eq!(c.status, CandidateStatus::Rejected);
    assert_eq!(c.decided_by.as_deref(), Some("bob"));
    assert_eq!(views[0].decision, Some(Decision::Accept));
    assert_eq!(views[0].actions, vec![ConflictAction::Discard]);
    // the other decision is still sent normally
    assert_eq!(
        queue.flush(&env.shared_created(), "0.0.2").unwrap().written[0].operations,
        1
    );
}

#[test]
fn a_decision_the_ingest_found_in_conflict_is_shown_with_the_operators_reason() {
    let mut env = Env::new();
    let mut queue = env.queue();
    editor(&env, &mut queue)
        .decide_match(C_SAME, Decision::Accept)
        .unwrap();
    let id = queue.flush(&env.shared_created(), "0.0.2").unwrap().written[0]
        .changeset_id
        .clone();
    env.next_snapshot(&format!(
        "UPDATE match_candidates SET status='accepted', decided_by='carol' WHERE id='{C_SAME}';
         INSERT INTO applied_changesets VALUES ('{id}','conflict','1 of 1 operations conflicted',\
         't','alice','[{{\"op_index\":0,\"status\":\"conflict\",\"reason\":\
         \"candidate already accepted by carol\"}}]','0.0.2',1);"
    ));
    reconcile(&env.conn, &mut queue).unwrap();
    let views = conflict_views(&env.conn, &queue).unwrap();
    assert_eq!(views[0].origin, ConflictOrigin::Ingest);
    assert!(views[0].reason.contains("already accepted by carol"));
    assert_eq!(
        views[0].candidate.as_ref().unwrap().status,
        CandidateStatus::Accepted
    );
}

#[test]
fn create_match_and_undo_merge_are_validated() {
    let env = Env::new();
    let mut queue = env.queue();
    let mut ed = editor(&env, &mut queue);
    assert!(ed
        .create_match(MatchKind::SameProposal, P1, P1, None)
        .is_err());
    assert!(
        ed.create_match(MatchKind::SameProposal, P2, P3, None)
            .is_err(),
        "P3 is already P2"
    );
    assert!(ed
        .create_match(MatchKind::SameProposal, P1, "nope", None)
        .is_err());
    assert!(
        ed.create_match(MatchKind::ProposalProject, P1, P2, None)
            .is_err(),
        "right must be a project"
    );
    assert!(ed
        .create_match(MatchKind::SameProposal, P1, P4, Some(&"x".repeat(1001)))
        .is_err());
    let first = ed
        .create_match(MatchKind::SameProposal, P4, P1, Some(" same call "))
        .unwrap();
    // the same pair twice is one entry
    assert_eq!(
        ed.create_match(MatchKind::SameProposal, P1, P4, None)
            .unwrap(),
        first
    );
    ed.create_match(MatchKind::ProposalProject, P4, J1, None)
        .unwrap();
    assert!(ed.undo_merge(M_UNDONE).is_err());
    assert!(ed.undo_merge("nope").is_err());
    ed.undo_merge(M_ACTIVE).unwrap();
    assert_eq!(queue.len(), 3);
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    let cs = assert_valid_file(&report.written[0].path);
    assert_eq!(
        cs.operations[0],
        Operation::CreateMatch {
            kind: MatchKind::SameProposal,
            left_id: P4.into(),
            right_id: P1.into(),
            note: Some("same call".into()),
        }
    );
    assert!(matches!(cs.operations[2], Operation::UndoMerge { .. }));
}

#[test]
fn merges_are_listed_with_their_records() {
    let env = Env::new();
    let active = list_merges(&env.conn, false).unwrap();
    assert_eq!(active.len(), 1);
    assert_eq!(active[0].id, M_ACTIVE);
    assert_eq!(active[0].survivor.as_ref().unwrap().id, P2);
    assert_eq!(
        active[0].merged.as_ref().unwrap().merged_into.as_deref(),
        Some(P2)
    );
    assert_eq!(list_merges(&env.conn, true).unwrap().len(), 2);
    assert_eq!(
        record_brief(&env.conn, EntityType::Proposal, P3)
            .unwrap()
            .unwrap()
            .acronym
            .as_deref(),
        Some("BETA2")
    );
}

// ------------------------------------------------------------------------------- PI

#[test]
fn pi_autocomplete_uses_normalised_comparison_and_returns_the_original_spelling() {
    let env = Env::new();
    let mut queue = env.queue();
    // "Last, First" matches "First Last"; titles and umlaut spelling do not matter
    let hits = pi_suggestions(&env.conn, EntityType::Proposal, None, "erika must", 10).unwrap();
    assert_eq!(hits.len(), 1);
    assert_eq!(hits[0].value, "Mustermann, Erika");
    let hits = pi_suggestions(&env.conn, EntityType::Proposal, None, "dr beisp", 10).unwrap();
    assert_eq!(hits.len(), 1, "P2 and merged P3 are the same person");
    assert_eq!(hits[0].count, 2);
    // equal counts: alphabetical spelling first
    assert_eq!(hits[0].value, "Beispiel, Max");
    assert_eq!(hits[0].variants, vec!["Prof. Dr. Max Beispiel".to_string()]);
    // empty input: everybody, most frequent first
    let all = pi_suggestions(&env.conn, EntityType::Proposal, None, "", 10).unwrap();
    assert_eq!(all.len(), 2);
    assert_eq!(all[0].count, 2);
    assert!(
        pi_suggestions(&env.conn, EntityType::Proposal, None, "zzz", 10)
            .unwrap()
            .is_empty()
    );
    assert!(
        pi_suggestions(&env.conn, EntityType::Proposal, None, "Dr.", 10)
            .unwrap()
            .is_empty()
    );
    // a pending PI is a suggestion too
    editor(&env, &mut queue)
        .set_pi(EntityType::Proposal, &[P4.to_string()], "Zöller, Anna")
        .unwrap();
    let hits =
        pi_suggestions(&env.conn, EntityType::Proposal, Some(&queue), "zoeller", 10).unwrap();
    assert_eq!(hits[0].value, "Zöller, Anna");
    // limit
    assert_eq!(
        pi_suggestions(&env.conn, EntityType::Proposal, None, "", 1)
            .unwrap()
            .len(),
        1
    );
}

#[test]
fn pi_missing_follows_the_query_definition_of_blank_and_pending_edits() {
    let env = Env::new();
    let mut queue = env.queue();
    // P1, P2 have a PI; P3 is merged (hidden); P4 has none
    let missing = pi_missing_ids(&env.conn, EntityType::Proposal, ORG, Some(&queue)).unwrap();
    assert_eq!(missing, vec![P4.to_string()]);
    assert_eq!(
        pi_missing_ids(&env.conn, EntityType::Project, ORG, None).unwrap(),
        vec![J1.to_string()]
    );
    // entering a PI removes a record from the list, clearing one adds it
    {
        let mut ed = editor(&env, &mut queue);
        ed.set_pi(EntityType::Proposal, &[P4.to_string()], "Gamma, Paul")
            .unwrap();
        ed.set_pi(EntityType::Proposal, &[P1.to_string()], "")
            .unwrap();
    }
    let missing = pi_missing_ids(&env.conn, EntityType::Proposal, ORG, Some(&queue)).unwrap();
    assert_eq!(missing, vec![P1.to_string()]);
    // whitespace-only counts as missing (nullif(trim(..)) of the query layer)
    let mut env = env;
    env.next_snapshot(&format!(
        "UPDATE entity_field_values SET value='   ' WHERE entity_id='{P2}' AND field_id='{F_PI}';"
    ));
    let missing = pi_missing_ids(&env.conn, EntityType::Proposal, ORG, None).unwrap();
    assert_eq!(missing, vec![P2.to_string(), P4.to_string()]);
}

#[test]
fn normalise_pi_basics() {
    assert_eq!(
        normalise_pi("Prof. Dr. Max Beispiel"),
        Some("beispiel max".into())
    );
    assert_eq!(normalise_pi("Beispiel, Max"), Some("beispiel max".into()));
    assert_eq!(normalise_pi("Müller"), Some("mueller".into()));
    assert_eq!(normalise_pi("Mueller"), Some("mueller".into()));
    assert_eq!(normalise_pi("  "), None);
    assert_eq!(normalise_pi("Dr. Prof."), None);
    assert_eq!(normalise_pi("José Núñez"), Some("jose nunez".into()));
}

#[test]
fn field_type_checks_reach_the_overlay_kinds() {
    // FieldType is part of the public API of the edit layer
    assert_eq!(
        explorer_core::fields::column_kind(FieldType::Number),
        explorer_core::query::Kind::Number
    );
}

#[test]
fn the_schema_check_has_teeth() {
    // a valid changeset passes ...
    let env = Env::new();
    let mut queue = env.queue();
    editor(&env, &mut queue)
        .decide_match(C_SAME, Decision::Accept)
        .unwrap();
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    let good: Value =
        serde_json::from_slice(&std::fs::read(&report.written[0].path).unwrap()).unwrap();
    let validator = edit_support::schema_validator();
    assert!(validator.is_valid(&good));
    // ... and each of these must be rejected by the contract schema itself
    type Mutation = Box<dyn Fn(&mut Value)>;
    let mutations: Vec<Mutation> = vec![
        Box::new(|v| v["operations"][0]["base_status"] = json!("accepted")),
        Box::new(|v| v["operations"][0]["decision"] = json!("maybe")),
        Box::new(|v| v["operations"][0]["extra"] = json!(1)),
        Box::new(|v| v["changeset_id"] = json!("01900000-0000-4000-8000-000000000042")),
        Box::new(|v| v["operations"] = json!([])),
        Box::new(|v| v["author"] = json!("a".repeat(41))),
    ];
    for (index, mutate) in mutations.iter().enumerate() {
        let mut bad = good.clone();
        mutate(&mut bad);
        assert!(
            !validator.is_valid(&bad),
            "mutation {index} must be rejected"
        );
    }
}

#[test]
fn user_names_that_cannot_be_an_author_are_refused_when_the_queue_is_opened() {
    let tmp = tempfile::tempdir().unwrap();
    for bad in ["", &"x".repeat(41), "a/b", "a:b", "tab\there", "pipe|"] {
        assert!(PendingQueue::open(tmp.path(), bad).is_err(), "{bad:?}");
    }
    assert!(PendingQueue::open(tmp.path(), "J_rgen").is_ok());
}

#[test]
fn changing_a_staged_batch_regroups_it_and_an_already_written_file_is_not_rewritten() {
    let env = Env::new();
    let mut queue = env.queue();
    {
        let mut ed = editor(&env, &mut queue);
        ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "one")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, P2, F_NOTES, "two")
            .unwrap();
    }
    let missing = env.tmp.path().join("offline");
    assert!(queue.flush(&missing, "0.0.2").is_err());
    let staged = |q: &PendingQueue| -> Vec<String> {
        q.entries()
            .iter()
            .filter_map(|e| match &e.state {
                EntryState::Staged { changeset_id, .. } => Some(changeset_id.clone()),
                _ => None,
            })
            .collect()
    };
    let first_batch = staged(&queue);
    assert_eq!(first_batch.len(), 2);
    // offline edits to a staged cell and a later new edit: the changed batch is regrouped with
    // the new edit into ONE changeset with a fresh id
    {
        let mut ed = editor(&env, &mut queue);
        ed.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "one, edited")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, P4, F_NOTES, "three")
            .unwrap();
    }
    assert!(
        staged(&queue).is_empty(),
        "a changed batch must not keep its old id"
    );
    let report = queue.flush(&env.shared_created(), "0.0.2").unwrap();
    assert_eq!(report.written.len(), 1);
    assert_eq!(report.written[0].operations, 3);
    assert!(!first_batch.contains(&report.written[0].changeset_id));

    // crash window: the file of a staged batch exists already (its `Sent` mark was lost)
    let mut queue = PendingQueue::open(&env.tmp.path().join("q2"), "alice").unwrap();
    editor(&env, &mut queue)
        .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "x")
        .unwrap();
    assert!(queue.flush(&missing, "0.0.2").is_err());
    let id = staged(&queue).remove(0);
    let marker = env.tmp.path().join("marker");
    std::fs::create_dir_all(&marker).unwrap();
    let mut changeset = explorer_core::changeset::Changeset::new(
        "alice",
        "0.0.2",
        1,
        vec![queue.entries()[0].operation.clone()],
    );
    changeset.changeset_id = id.clone();
    changeset.created_at = "2020-01-01T00:00:00Z".into();
    let shared = env.shared_created();
    let path = explorer_core::changeset::write_to_inbox(&shared, "alice", &changeset).unwrap();
    let before = std::fs::read(&path).unwrap();
    let report = queue.flush(&shared, "0.0.2").unwrap();
    assert_eq!(report.written[0].changeset_id, id);
    assert_eq!(std::fs::read(&path).unwrap(), before, "not rewritten");
    assert!(matches!(queue.entries()[0].state, EntryState::Sent { .. }));
}

#[test]
fn integral_floats_are_stored_like_python_stores_them() {
    let seven: Value = serde_json::from_str("7.0").unwrap();
    assert_eq!(
        explorer_core::fields::encode_value(FieldType::Number, None, &seven).unwrap(),
        Some("7.0".into())
    );
    assert_eq!(
        explorer_core::fields::encode_value(FieldType::Number, None, &json!(7)).unwrap(),
        Some("7".into())
    );
}
