//! D19: peer overlay on lists and in the inspector (miniature snapshot, synthetic changesets).

use explorer_core::changeset::{write_to_inbox, Changeset, EntityType, Operation};
use explorer_core::db::open_readonly;
use explorer_core::edit::Editor;
use explorer_core::editing_view::{answer_query, attach_peers, edit_record, overlay_peers};
use explorer_core::peer::PeerScanner;
use explorer_core::pending::PendingQueue;
use explorer_core::query::view::QueryRequest;
use explorer_core::query::Entity;
use explorer_core::testkit::{ids::*, mini_snapshot};
use serde_json::json;

fn send(root: &std::path::Path, author: &str, field: &str, id: &str, base: u64, v: &str) {
    let mut cs = Changeset::new(
        author,
        "0.0.6",
        1,
        vec![Operation::SetValue {
            entity_type: EntityType::Proposal,
            entity_id: id.into(),
            field_id: field.into(),
            base_value_version: base,
            value: json!(v),
        }],
    );
    cs.created_at = "2026-12-01T10:00:00Z".into();
    write_to_inbox(root, author, &cs).unwrap();
}

#[test]
fn peer_values_show_in_list_and_inspector_unless_the_user_has_a_pending_change() {
    let tmp = tempfile::tempdir().unwrap();
    let path = tmp.path().join("snap.sqlite3");
    {
        let c = mini_snapshot(&path);
        c.execute_batch("ALTER TABLE proposals ADD COLUMN source_key TEXT")
            .unwrap();
    }
    let conn = open_readonly(&path).unwrap();
    // P4: a free cell, P1: stale base (published version is 1) -> held, P2: own pending wins
    send(tmp.path(), "bob", F_NOTES, P4, 0, "from bob");
    send(tmp.path(), "bob", F_NOTES, P1, 0, "late");
    send(tmp.path(), "bob", F_NOTES, P2, 0, "bob on P2");
    let mut scanner = PeerScanner::default();
    scanner
        .refresh(&conn, tmp.path(), "snap.sqlite3", "alice")
        .unwrap();
    let mut queue = PendingQueue::open(&tmp.path().join("appdata"), "alice").unwrap();
    Editor::new(&conn, &mut queue, 1)
        .set_value_from_input(EntityType::Proposal, P2, F_NOTES, "alice on P2")
        .unwrap();

    let request: QueryRequest = serde_json::from_value(json!({
        "entity": "proposals", "page": 1, "page_size": 50,
        "columns": ["acronym", "field:notes"], "sort": "acronym", "direction": "asc"
    }))
    .unwrap();
    let mut answer = answer_query(&conn, &request, ORG, false, false, Some(&queue)).unwrap();
    overlay_peers(&conn, ORG, Entity::Proposals, &mut answer, &scanner.overlay).unwrap();
    let cell_of = |answer: &explorer_core::editing_view::QueryAnswer, id: &str| {
        let row = answer.view.rows.iter().find(|r| r.id == id).unwrap();
        serde_json::to_value(&row.cells[1]).unwrap()
    };
    assert_eq!(cell_of(&answer, P4), json!("from bob"));
    assert_eq!(cell_of(&answer, P2), json!("alice on P2"));
    // held stays on the published value
    assert_eq!(cell_of(&answer, P1), json!("kick-off done"));
    let marks: Vec<_> = answer
        .peer
        .iter()
        .map(|m| (m.row.as_str(), m.mark.held.len()))
        .collect();
    assert!(marks.contains(&(P4, 0)));
    assert!(marks.contains(&(P1, 1)));

    let mut state = edit_record(&conn, EntityType::Proposal, P4, &queue)
        .unwrap()
        .unwrap();
    attach_peers(&mut state, &scanner.overlay);
    let notes = state
        .fields
        .iter()
        .find(|f| f.value.field.id == F_NOTES)
        .unwrap();
    assert_eq!(
        notes
            .peer
            .as_ref()
            .unwrap()
            .applied
            .as_ref()
            .unwrap()
            .author,
        "bob"
    );
    let mut own = edit_record(&conn, EntityType::Proposal, P2, &queue)
        .unwrap()
        .unwrap();
    attach_peers(&mut own, &scanner.overlay);
    let notes = own
        .fields
        .iter()
        .find(|f| f.value.field.id == F_NOTES)
        .unwrap();
    assert!(
        notes.peer.is_none(),
        "the own pending change wins on screen"
    );
}
