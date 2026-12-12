//! B9-ui: the JSON of team fields has the keys `ui/src/lib/types.ts` expects. The optional keys
//! (`team_key`, `team_label`, `editable_by_me`) are left out for a global field and present for a
//! team field; `ipc-shapes.json` lists both variants (`...Team`), and the mock backend is checked
//! against the same lists in Vitest. Synthetic fixture only; skipped without the Python publisher.

mod fixture_db;

use explorer_core::changeset::EntityType;
use explorer_core::db::open_readonly;
use explorer_core::editing_view::{edit_record, field_catalogue};
use explorer_core::pending::PendingQueue;
use explorer_core::query::detail::record_detail_as;
use explorer_core::query::view::view_meta;
use explorer_core::query::{Context, Entity};
use explorer_core::teams::{team_views, teams_of};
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
    assert_eq!(keys(value), want, "shape {name}");
}

#[test]
fn team_fields_have_the_optional_keys_and_global_fields_do_not() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(path) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&path).unwrap();
    let shapes = shapes();
    let find = |list: &Value, key: &str, field: &str| -> Value {
        list.as_array()
            .unwrap()
            .iter()
            .find(|f| f[field] == key)
            .unwrap_or_else(|| panic!("{key}"))
            .clone()
    };

    // teams and members (Settings picker)
    let views = serde_json::to_value(team_views(&conn, "alice").unwrap()).unwrap();
    same(&shapes, "TeamView", &views[0]);
    assert_eq!(views[0]["mine"], true);
    assert_eq!(views[1]["mine"], false);
    let mine = serde_json::to_value(teams_of(&conn, "alice").unwrap()).unwrap();
    same(&shapes, "Team", &mine[0]);
    // B11: where the user stands (Settings > Team)
    let queue = PendingQueue::open(&tmp.path().join("appdata"), "alice").unwrap();
    let state =
        serde_json::to_value(explorer_core::teams::team_state(&conn, &queue).unwrap()).unwrap();
    same(&shapes, "TeamState", &state);
    assert_eq!(state["current"], "team_a");

    // column chooser
    let meta = serde_json::to_value(view_meta(&conn, Entity::Proposals, fixture_db::ORG).unwrap())
        .unwrap();
    same(
        &shapes,
        "ColumnTeam",
        &find(&meta["columns"], "field:review_state", "key"),
    );
    same(
        &shapes,
        "Column",
        &find(&meta["columns"], "field:notes", "key"),
    );
    same(
        &shapes,
        "UserFieldDefTeam",
        &find(&meta["user_fields"], "review_state", "key"),
    );
    same(
        &shapes,
        "UserFieldDef",
        &find(&meta["user_fields"], "notes", "key"),
    );

    // record detail
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let p1: String = conn
        .query_row(
            "SELECT id FROM proposals WHERE source_key = 'synthetic:p1'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    let detail =
        serde_json::to_value(record_detail_as(&conn, &ctx, &p1, Some("carol")).unwrap()).unwrap();
    same(
        &shapes,
        "UserFieldValueTeam",
        &find(&detail["user_fields"], "review_state", "key"),
    );
    same(
        &shapes,
        "UserFieldValue",
        &find(&detail["user_fields"], "notes", "key"),
    );

    // editing state
    let queue = PendingQueue::open(&tmp.path().join("appdata"), "carol").unwrap();
    let state = serde_json::to_value(
        edit_record(&conn, EntityType::Proposal, &p1, &queue)
            .unwrap()
            .unwrap(),
    )
    .unwrap();
    let fields = state["fields"].as_array().unwrap();
    let team = fields
        .iter()
        .find(|f| f["field"]["key"] == "review_state")
        .unwrap();
    same(&shapes, "EditFieldTeam", team);
    same(&shapes, "FieldDefTeam", &team["field"]);
    assert_eq!(team["editable_by_me"], false);
    let global = fields
        .iter()
        .find(|f| f["field"]["key"] == "notes")
        .unwrap();
    same(&shapes, "EditField", global);
    same(&shapes, "FieldDef", &global["field"]);
}

/// B9a (contract v1.4): the personal variants of the same shapes; `scope` (and `editable_by_me`)
/// appear where the user is known. A shared field is unchanged (checked above).
#[test]
fn personal_fields_have_owner_user_and_scope() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(path) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&path).unwrap();
    let shapes = shapes();
    let find = |list: &Value, key: &str, field: &str| -> Value {
        list.as_array()
            .unwrap()
            .iter()
            .find(|f| f[field] == key)
            .unwrap_or_else(|| panic!("{key}"))
            .clone()
    };
    let meta = serde_json::to_value(view_meta(&conn, Entity::Proposals, fixture_db::ORG).unwrap())
        .unwrap();
    let column = find(&meta["columns"], "field:alice_todo", "key");
    same(&shapes, "ColumnPersonal", &column);
    assert_eq!(column["owner_user"], "alice");
    same(
        &shapes,
        "UserFieldDefPersonal",
        &find(&meta["user_fields"], "alice_todo", "key"),
    );

    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let p1: String = conn
        .query_row(
            "SELECT id FROM proposals WHERE source_key = 'synthetic:p1'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    let detail =
        serde_json::to_value(record_detail_as(&conn, &ctx, &p1, Some("bob")).unwrap()).unwrap();
    let value = find(&detail["user_fields"], "alice_todo", "key");
    same(&shapes, "UserFieldValuePersonal", &value);
    assert_eq!(
        (value["scope"].as_str(), value["editable_by_me"].as_bool()),
        (Some("others_personal"), Some(false))
    );
    // a team field now says whose it is, too
    let team = find(&detail["user_fields"], "review_state", "key");
    assert_eq!(team["scope"], "my_team");

    let queue = PendingQueue::open(&tmp.path().join("appdata"), "alice").unwrap();
    let state = serde_json::to_value(
        edit_record(&conn, EntityType::Proposal, &p1, &queue)
            .unwrap()
            .unwrap(),
    )
    .unwrap();
    let todo = state["fields"]
        .as_array()
        .unwrap()
        .iter()
        .find(|f| f["field"]["key"] == "alice_todo")
        .unwrap();
    same(&shapes, "EditFieldPersonal", todo);
    same(&shapes, "FieldDefPersonal", &todo["field"]);
    assert_eq!(todo["scope"], "my_personal");
    assert_eq!(todo["editable_by_me"], true);

    // the field list (add-field duplicate check, column chooser helper)
    let list = serde_json::to_value(field_catalogue(&conn, &queue).unwrap()).unwrap();
    let personal = find(&list, "alice_todo", "key");
    same(&shapes, "FieldDefPersonalScoped", &personal);
    same(
        &shapes,
        "FieldDefTeamScoped",
        &find(&list, "review_state", "key"),
    );
    same(&shapes, "FieldDef", &find(&list, "notes", "key"));
}
