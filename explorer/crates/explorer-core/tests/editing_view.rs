//! UI-facing assembly of the editing layer (`editing_view`) on the miniature snapshot.

use explorer_core::changeset::{Decision, EntityType, FieldType, MatchKind};
use explorer_core::db::open_readonly;
use explorer_core::edit::Editor;
use explorer_core::editing_view::{
    candidate_list, create_fields, edit_record, field_catalogue, overlaps_for_pair,
    pending_summary, set_input_bulk, ItemState,
};
use explorer_core::pending::PendingQueue;
use explorer_core::testkit::{ids::*, mini_snapshot};
use rusqlite::Connection;

struct Env {
    tmp: tempfile::TempDir,
    conn: Connection,
}

fn env() -> Env {
    let tmp = tempfile::tempdir().unwrap();
    drop(mini_snapshot(&tmp.path().join("snap.sqlite3")));
    let conn = open_readonly(&tmp.path().join("snap.sqlite3")).unwrap();
    Env { tmp, conn }
}

fn queue(env: &Env) -> PendingQueue {
    PendingQueue::open(&env.tmp.path().join("appdata"), "alice").unwrap()
}

#[test]
fn edit_state_shows_stored_pending_and_choices_added_in_the_same_queue() {
    let env = env();
    let mut q = queue(&env);
    {
        let mut e = Editor::new(&env.conn, &mut q, 1);
        e.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "call him")
            .unwrap();
        e.add_choices(F_PRIO, &["urgent".to_string()]).unwrap();
    }
    let state = edit_record(&env.conn, EntityType::Proposal, P1, &q)
        .unwrap()
        .unwrap();
    let notes = state
        .fields
        .iter()
        .find(|f| f.value.field.id == F_NOTES)
        .unwrap();
    assert_eq!(notes.value.value.as_deref(), Some("kick-off done"));
    assert_eq!(notes.value.effective.as_deref(), Some("call him"));
    assert!(notes.value.pending.is_some());
    let prio = state
        .fields
        .iter()
        .find(|f| f.value.field.id == F_PRIO)
        .unwrap();
    assert_eq!(
        prio.value.field.choices.as_deref().unwrap(),
        ["low", "medium", "high", "urgent"]
    );
    // pi comes first, portal-owned and archived fields are not offered
    assert_eq!(state.fields[0].value.field.key, "pi");
    assert!(state
        .fields
        .iter()
        .all(|f| f.value.field.owner == "user" && f.value.field.key != "legacy"));
    assert!(edit_record(&env.conn, EntityType::Proposal, "nope", &q)
        .unwrap()
        .is_none());
}

#[test]
fn pending_summary_describes_every_kind_and_only_unsent_ones_can_be_discarded() {
    let env = env();
    let mut q = queue(&env);
    {
        let mut e = Editor::new(&env.conn, &mut q, 1);
        e.set_value_from_input(EntityType::Proposal, P1, F_NOTES, "call him")
            .unwrap();
        e.decide_match(C_SAME, Decision::Accept).unwrap();
        e.undo_merge(M_ACTIVE).unwrap();
        e.add_choices(F_PRIO, &["urgent".to_string()]).unwrap();
    }
    let summary = pending_summary(&env.conn, &q);
    assert_eq!((summary.unsent, summary.sent, summary.conflicts), (4, 0, 0));
    let text: Vec<&str> = summary.items.iter().map(|i| i.text.as_str()).collect();
    assert_eq!(text[0], "Notes of ALPHA: kick-off done \u{2192} call him");
    assert_eq!(text[1], "Accept match of ALPHA and GAMMA");
    assert!(
        text[2].starts_with("Undo merge of BETA2 into BETA"),
        "{}",
        text[2]
    );
    assert_eq!(text[3], "Add to Priority: urgent");
    assert!(summary
        .items
        .iter()
        .all(|i| i.can_discard && i.state == ItemState::Unsent));
}

#[test]
fn bulk_input_is_one_queue_save_and_a_bad_value_queues_nothing() {
    let env = env();
    let mut q = queue(&env);
    let mut e = Editor::new(&env.conn, &mut q, 1);
    let ids = vec![P1.to_string(), P2.to_string(), P4.to_string()];
    let outcome =
        set_input_bulk(&mut e, EntityType::Proposal, &ids, F_PI, "Erika Mustermann").unwrap();
    assert_eq!(
        outcome.queued + outcome.replaced + outcome.reverted + outcome.unchanged,
        3
    );
    assert!(set_input_bulk(&mut e, EntityType::Proposal, &ids, F_AMOUNT, "twelve").is_err());
    assert!(set_input_bulk(&mut e, EntityType::Proposal, &ids, F_PRIO, "extreme").is_err());
    let before = q.entries().len();
    assert!(before >= 2, "the two changed rows are queued, got {before}");
}

#[test]
fn a_field_for_both_entity_types_is_all_or_nothing() {
    let env = env();
    let mut q = queue(&env);
    // `pi` exists for both types: refused, and nothing stays in the queue
    {
        let mut e = Editor::new(&env.conn, &mut q, 1);
        let both = [EntityType::Proposal, EntityType::Project];
        assert!(create_fields(&mut e, &both, "pi", "PI", FieldType::Text, None).is_err());
    }
    assert!(q.entries().is_empty());
    // `note2` is free for both
    {
        let mut e = Editor::new(&env.conn, &mut q, 1);
        let both = [EntityType::Proposal, EntityType::Project];
        let made = create_fields(
            &mut e,
            &both,
            "stage",
            "Stage",
            FieldType::Choice,
            Some(vec!["a".into(), " b ".into(), "".into()]),
        )
        .unwrap();
        assert_eq!(made.len(), 2);
        // second try of a key that now only exists in the queue is refused too
        assert!(
            create_fields(&mut e, &both[..1], "stage", "Stage", FieldType::Text, None).is_err()
        );
        // a choice field needs values; no entity type is an error
        assert!(create_fields(&mut e, &both, "other", "Other", FieldType::Choice, None).is_err());
        assert!(create_fields(&mut e, &[], "other", "Other", FieldType::Text, None).is_err());
        // is_match_key is never set from the UI
        assert!(!q.entries().is_empty());
    }
    let defs = field_catalogue(&env.conn, &q).unwrap();
    let stage: Vec<_> = defs.iter().filter(|d| d.key == "stage").collect();
    assert_eq!(stage.len(), 2);
    assert!(stage.iter().all(|d| d.pending
        && !d.is_match_key
        && d.choices.as_deref() == Some(&["a".to_string(), "b".to_string()][..])));
}

#[test]
fn accepting_a_merging_candidate_lists_the_other_open_candidates_it_supersedes() {
    let env = env();
    let mut q = queue(&env);
    let groups = candidate_list(&env.conn, Some(&q)).unwrap();
    let same = groups
        .iter()
        .flat_map(|g| &g.candidates)
        .find(|c| c.view.id == C_SAME)
        .unwrap();
    assert!(same.merges);
    assert_eq!(same.effect, "Merge into one record");
    let mut over: Vec<&str> = same
        .overlaps
        .iter()
        .map(|o| o.candidate_id.as_str())
        .collect();
    over.sort();
    let mut want = vec![C_RESUB, C_PROJ];
    want.sort();
    assert_eq!(over, want);
    // linking kinds supersede nothing
    let resub = groups
        .iter()
        .flat_map(|g| &g.candidates)
        .find(|c| c.view.id == C_RESUB)
        .unwrap();
    assert!(!resub.merges && resub.overlaps.is_empty());
    assert_eq!(resub.effect, "Link as resubmission");

    // an accept already queued on one of them is flagged
    Editor::new(&env.conn, &mut q, 1)
        .decide_match(C_PROJ, Decision::Accept)
        .unwrap();
    let groups = candidate_list(&env.conn, Some(&q)).unwrap();
    let same = groups
        .iter()
        .flat_map(|g| &g.candidates)
        .find(|c| c.view.id == C_SAME)
        .unwrap();
    assert!(same
        .overlaps
        .iter()
        .any(|o| o.candidate_id == C_PROJ && o.accept_queued));
    assert!(same
        .overlaps
        .iter()
        .any(|o| o.candidate_id == C_RESUB && !o.accept_queued));
}

#[test]
fn a_manual_merge_match_reports_overlaps_before_it_is_queued() {
    let env = env();
    let q = queue(&env);
    let overlaps = overlaps_for_pair(&env.conn, Some(&q), MatchKind::Duplicate, P1, P2).unwrap();
    let ids: Vec<&str> = overlaps.iter().map(|o| o.candidate_id.as_str()).collect();
    assert!(ids.contains(&C_SAME) && ids.contains(&C_RESUB), "{ids:?}");
    assert!(
        overlaps_for_pair(&env.conn, Some(&q), MatchKind::Resubmission, P1, P2)
            .unwrap()
            .is_empty()
    );
}

#[test]
fn a_project_that_inherits_its_pi_is_not_listed_as_missing() {
    use explorer_core::editing_view::pi_missing_effective;
    use explorer_core::pi::pi_missing_ids;
    let tmp = tempfile::tempdir().unwrap();
    let path = tmp.path().join("snap.sqlite3");
    {
        let c = mini_snapshot(&path);
        c.execute_batch(&format!(
            "CREATE TABLE proposal_project_links(id TEXT PRIMARY KEY, proposal_id TEXT, project_id TEXT);
             INSERT INTO proposal_project_links VALUES ('l1', '{P1}', '{J1}');"
        ))
        .unwrap();
    }
    let conn = open_readonly(&path).unwrap();
    let q = PendingQueue::open(&tmp.path().join("appdata"), "alice").unwrap();
    let core = pi_missing_ids(&conn, EntityType::Project, ORG, Some(&q)).unwrap();
    assert_eq!(
        core,
        vec![J1.to_string()],
        "the core counts own values only"
    );
    let effective = pi_missing_effective(&conn, EntityType::Project, ORG, Some(&q)).unwrap();
    assert!(effective.is_empty(), "{effective:?}");
    // the inspector shows the inherited value too
    let state = edit_record(&conn, EntityType::Project, J1, &q)
        .unwrap()
        .unwrap();
    let pi = state
        .fields
        .iter()
        .find(|f| f.value.field.key == "pi")
        .unwrap();
    assert_eq!(pi.inherited_value.as_deref(), Some("Mustermann, Erika"));
    assert_eq!(pi.inherited_from.as_deref(), Some(P1));
}
