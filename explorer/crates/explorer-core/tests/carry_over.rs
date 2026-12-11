//! Carry-over of user fields from a proposal to its linked project (`contracts/schema.md`):
//! the inspector marks inherited values and edits on a project row write the project's own
//! field, never the proposal's.

mod fixture_db;

use explorer_core::changeset::{EntityType, Operation};
use explorer_core::db::open_readonly;
use explorer_core::edit::Editor;
use explorer_core::pending::PendingQueue;
use explorer_core::query::detail::record_detail;
use explorer_core::query::{Context, Entity};
use rusqlite::Connection;

const P2: &str = "70da863d-21bd-5ac7-9a81-053e533a16c1";
const J1: &str = "98770c2c-c094-537c-b2e0-1b3e852ec2dd";
const J2: &str = "05fd7662-8f77-54af-871b-86eefeb6c8d2";
const J3: &str = "d83c57a9-32d4-5363-a602-462a61e04602";
const J4: &str = "100c5585-5082-5a69-a144-554e650629cc";
const J5: &str = "4feac418-b78e-5f2b-acd3-fb0b7e351ed7";

fn db() -> Option<(tempfile::TempDir, Connection)> {
    let tmp = tempfile::tempdir().unwrap();
    let path = fixture_db::build(tmp.path())?;
    let conn = open_readonly(&path).unwrap();
    Some((tmp, conn))
}

/// `(value, inherited_from)` of the project's user field `key` in the inspector.
fn field(conn: &Connection, project: &str, key: &str) -> (Option<String>, Option<String>) {
    let ctx = Context::load(conn, Entity::Projects, fixture_db::ORG, "Europe/Brussels").unwrap();
    let detail = record_detail(conn, &ctx, project).unwrap();
    let f = detail
        .user_fields
        .into_iter()
        .find(|f| f.key == key)
        .unwrap_or_else(|| panic!("field {key}"));
    (f.value, f.inherited_from)
}

#[test]
fn the_inspector_marks_inherited_values_only_when_the_rules_hold() {
    let Some((_tmp, conn)) = db() else { return };
    // own value wins, nothing inherited
    assert_eq!(
        field(&conn, J1, "notes"),
        (Some("own project note".into()), None)
    );
    assert_eq!(
        field(&conn, J1, "pi"),
        (Some("Erika Mustermann".into()), None)
    );
    // single link, same key and type: inherited, with the proposal id
    assert_eq!(
        field(&conn, J2, "pi"),
        (Some("Prof. Dr. Max Beispiel".into()), Some(P2.into()))
    );
    assert_eq!(
        field(&conn, J2, "priority"),
        (Some("medium".into()), Some(P2.into()))
    );
    // two links, merged proposal, type mismatch: no carry-over
    assert_eq!(field(&conn, J3, "pi"), (None, None));
    assert_eq!(field(&conn, J4, "pi"), (None, None));
    assert_eq!(field(&conn, J5, "amount"), (None, None));
    // ... but another field of the same linked proposal still carries over
    assert_eq!(
        field(&conn, J5, "notes").0.as_deref(),
        Some("needs Ökologie review")
    );
}

#[test]
fn editing_an_inherited_value_writes_the_projects_own_field() {
    let Some((tmp, conn)) = db() else { return };
    let pi: String = conn
        .query_row(
            "SELECT id FROM field_definitions WHERE entity_type = 'project' AND key = 'pi'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    let mut queue = PendingQueue::open(&tmp.path().join("appdata"), "alice").unwrap();
    Editor::new(&conn, &mut queue, 1)
        .set_value_from_input(EntityType::Project, J2, &pi, "Own project PI")
        .unwrap();
    assert_eq!(queue.entries().len(), 1);
    match &queue.entries()[0].operation {
        Operation::SetValue {
            entity_type,
            entity_id,
            field_id,
            base_value_version,
            ..
        } => {
            assert_eq!(*entity_type, EntityType::Project);
            assert_eq!(entity_id, J2);
            assert_eq!(field_id, &pi);
            // the project's own cell has no row yet (version 0), whatever the proposal holds
            assert_eq!(*base_value_version, 0);
        }
        other => panic!("not a set_value: {other:?}"),
    }
}
