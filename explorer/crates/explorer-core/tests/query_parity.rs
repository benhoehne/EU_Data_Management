//! Parity of the Rust query layer with Python (`services/explore.py`): the shared case file
//! `contracts/fixtures/query_cases.json` holds golden totals, ids (in order), visible rows and
//! facet counts; `sync/tests/test_query_cases.py` checks the same values in Python.

mod fixture_db;

use explorer_core::db::open_readonly;
use explorer_core::query::{facets, run_query, Cell, Context, Entity};
use serde_json::Value;

fn cell_matches(cell: &Cell, expected: &Value) -> bool {
    match (cell, expected) {
        (Cell::Null, Value::Null) => true,
        (Cell::Text(a), Value::String(b)) => a == b,
        // Numbers compare numerically: JSON has no int/float distinction in Python's output.
        (Cell::Int(a), Value::Number(b)) => b.as_f64() == Some(*a as f64),
        (Cell::Float(a), Value::Number(b)) => b.as_f64() == Some(*a),
        _ => false,
    }
}

pub fn pairs(params: &Value) -> Vec<(String, String)> {
    params
        .as_array()
        .expect("params")
        .iter()
        .map(|pair| {
            (
                pair[0].as_str().expect("key").to_string(),
                pair[1].as_str().expect("value").to_string(),
            )
        })
        .collect()
}

#[test]
fn rust_matches_the_golden_cases_shared_with_python() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let spec: Value = serde_json::from_slice(
        &std::fs::read(fixture_db::repo_root().join("contracts/fixtures/query_cases.json"))
            .unwrap(),
    )
    .unwrap();
    assert_eq!(spec["organisation_key"], fixture_db::ORG);
    assert_eq!(spec["timezone"], fixture_db::TZ);

    let mut failures = Vec::new();
    let cases = spec["cases"].as_array().unwrap();
    assert!(cases.len() > 120);
    for case in cases {
        let name = case["name"].as_str().unwrap();
        let expect = &case["expect"];
        let entity: Entity = case["entity"].as_str().unwrap().parse().unwrap();
        let ctx = Context::load(&conn, entity, fixture_db::ORG, fixture_db::TZ).unwrap();
        let params = pairs(&case["params"]);
        let outcome = ctx
            .parse_query(&params, 50)
            .and_then(|query| run_query(&conn, &query, &ctx, false).map(|page| (query, page)));

        if expect["error"] == true {
            if outcome.is_ok() {
                failures.push(format!("{name}: expected an error"));
            }
            continue;
        }
        let (query, page) = match outcome {
            Ok(done) => done,
            Err(error) => {
                failures.push(format!("{name}: unexpected error {error}"));
                continue;
            }
        };
        if page.total != expect["total"].as_u64().unwrap() {
            failures.push(format!(
                "{name}: total {} != {}",
                page.total, expect["total"]
            ));
        }
        let ids: Vec<&str> = page.rows.iter().map(|r| r.id.as_str()).collect();
        let want_ids: Vec<&str> = expect["ids"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_str().unwrap())
            .collect();
        if ids != want_ids {
            failures.push(format!("{name}: ids {ids:?} != {want_ids:?}"));
        }
        let want_columns: Vec<&str> = expect["columns"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_str().unwrap())
            .collect();
        if page.columns != want_columns {
            failures.push(format!("{name}: columns differ"));
        }
        for (row, want) in page.rows.iter().zip(expect["rows"].as_array().unwrap()) {
            let want = want.as_array().unwrap();
            let same = row.cells.len() == want.len()
                && row.cells.iter().zip(want).all(|(c, w)| cell_matches(c, w));
            if !same {
                failures.push(format!(
                    "{name}: row {} is {:?}, expected {want:?}",
                    row.id, row.cells
                ));
            }
        }
        if case["facets"] == true {
            let got = facets(&conn, &query, &ctx).unwrap();
            let want = expect["facets"].as_object().expect("golden facets");
            if got.len() != want.len() {
                failures.push(format!("{name}: facet columns differ"));
            }
            for (key, items) in got {
                let actual: Vec<(String, u64)> =
                    items.into_iter().map(|i| (i.value, i.count)).collect();
                let wanted: Vec<(String, u64)> = want
                    .get(&key)
                    .map(|v| {
                        v.as_array()
                            .unwrap()
                            .iter()
                            .map(|i| {
                                (
                                    i["value"].as_str().unwrap().to_string(),
                                    i["count"].as_u64().unwrap(),
                                )
                            })
                            .collect()
                    })
                    .unwrap_or_default();
                if actual != wanted {
                    failures.push(format!("{name}: facet {key}: {actual:?} != {wanted:?}"));
                }
            }
        }
    }
    assert!(
        failures.is_empty(),
        "{} failures:\n{}",
        failures.len(),
        failures.join("\n")
    );
}

/// A snapshot without `acronym_history` (older schema) still searches everything else.
#[test]
fn search_works_on_a_snapshot_without_acronym_history() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    {
        let rw = rusqlite::Connection::open(&db).unwrap();
        rw.execute_batch("DROP TABLE acronym_history").unwrap();
    }
    let conn = open_readonly(&db).unwrap();
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    assert!(!ctx.has_acronym_history);
    let total = |q: &str| {
        let query = ctx.parse_query(&[("q".into(), q.into())], 50).unwrap();
        run_query(&conn, &query, &ctx, false).unwrap().total
    };
    assert_eq!(total("alpha-old"), 0);
    assert_eq!(total("ökologie"), 1);
    assert_eq!(total("alpha"), 1);
}

/// Version skew (contract v1.7): a snapshot published before migration 0012 has no
/// `proposal_partners.contact_*`. The contact columns then show NULL for both entities and every
/// way of using them (display, sort, filter, facet, search) works instead of "no such column".
#[test]
fn contact_columns_are_null_on_a_snapshot_before_contract_v1_7() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    {
        let rw = rusqlite::Connection::open(&db).unwrap();
        for column in ["contact_email", "contact_name", "contact_role"] {
            rw.execute_batch(&format!(
                "ALTER TABLE proposal_partners DROP COLUMN {column}"
            ))
            .unwrap();
        }
    }
    let conn = open_readonly(&db).unwrap();
    let columns = "acronym,contact_email,contact_name,contact_role";
    for (entity, rows) in [(Entity::Proposals, 5), (Entity::Projects, 6)] {
        let ctx = Context::load(&conn, entity, fixture_db::ORG, fixture_db::TZ).unwrap();
        assert!(!ctx.has_contact_columns);
        let run = |params: &[(&str, &str)]| {
            let params: Vec<(String, String)> = params
                .iter()
                .map(|(k, v)| (k.to_string(), v.to_string()))
                .collect();
            let query = ctx.parse_query(&params, 50).unwrap();
            let page = run_query(&conn, &query, &ctx, true).unwrap();
            (page, query)
        };
        let (page, _) = run(&[("columns", columns), ("sort", "contact_email")]);
        assert_eq!(page.total, rows);
        assert!(page
            .rows
            .iter()
            .all(|r| r.cells[1..].iter().all(|cell| matches!(cell, Cell::Null))));
        assert_eq!(run(&[("q", "anna.example")]).0.total, 0);
        assert_eq!(run(&[("contact_name_contains", "x")]).0.total, 0);
        assert_eq!(run(&[("contact_role", "(blank)")]).0.total, rows);
        assert_eq!(run(&[("q", "alpha")]).0.total, 1);
    }
}

/// A snapshot from before contract v1.8 has no `record_teams`; one without `teams` (before v1.3)
/// neither can name a team. Everybody is unassigned then; display, sort, filter and facets of the
/// team columns work instead of "no such table".
#[test]
fn team_columns_show_everybody_unassigned_without_record_teams_or_teams() {
    for dropped in ["record_teams", "teams"] {
        let tmp = tempfile::tempdir().unwrap();
        let Some(db) = fixture_db::build(tmp.path()) else {
            return;
        };
        {
            let rw = rusqlite::Connection::open(&db).unwrap();
            rw.execute_batch(&format!("DROP TABLE {dropped}")).unwrap();
        }
        let conn = open_readonly(&db).unwrap();
        let columns = "acronym,assigned_team,assigned_team_label,assigned_team_inherited";
        for (entity, rows) in [(Entity::Proposals, 5), (Entity::Projects, 6)] {
            let ctx = Context::load(&conn, entity, fixture_db::ORG, fixture_db::TZ).unwrap();
            assert!(!ctx.has_record_teams, "{dropped}");
            let run = |params: &[(&str, &str)]| {
                let params: Vec<(String, String)> = params
                    .iter()
                    .map(|(k, v)| (k.to_string(), v.to_string()))
                    .collect();
                let query = ctx.parse_query(&params, 50).unwrap();
                let page = run_query(&conn, &query, &ctx, true).unwrap();
                (page, query)
            };
            let (page, _) = run(&[("columns", columns), ("sort", "assigned_team")]);
            assert_eq!(page.total, rows, "{dropped}");
            assert!(page.rows.iter().all(|r| {
                matches!(r.cells[1], Cell::Null)
                    && matches!(r.cells[2], Cell::Null)
                    && format!("{:?}", r.cells[3]).contains("no")
            }));
            assert_eq!(run(&[("assigned_team", "(blank)")]).0.total, rows);
            assert_eq!(run(&[("assigned_team", "team_a")]).0.total, 0);
            assert_eq!(run(&[("assigned_team_inherited", "yes")]).0.total, 0);
        }
    }
}

/// Column-chooser attribute `team_key` of the user-field columns (contract v1.3): the same
/// golden values as `test_user_field_columns_carry_the_team_key` in Python.
#[test]
fn user_field_columns_carry_the_team_key_like_python() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let spec: Value = serde_json::from_slice(
        &std::fs::read(fixture_db::repo_root().join("contracts/fixtures/query_cases.json"))
            .unwrap(),
    )
    .unwrap();
    for entity in ["proposals", "projects"] {
        let ctx = Context::load(
            &conn,
            entity.parse().unwrap(),
            fixture_db::ORG,
            fixture_db::TZ,
        )
        .unwrap();
        let expected = spec["column_team_keys"][entity].as_object().unwrap();
        let actual: Vec<(String, Option<String>)> = ctx
            .columns()
            .into_iter()
            .filter(|c| c.key.starts_with("field:"))
            .map(|c| (c.key, c.team_key))
            .collect();
        assert_eq!(actual.len(), expected.len(), "{entity}");
        for (key, team) in actual {
            assert_eq!(expected[&key].as_str().map(str::to_string), team, "{key}");
        }
        // contract v1.4: the creator of a personal field
        let expected = spec["column_owner_users"][entity].as_object().unwrap();
        let actual: Vec<(String, Option<String>)> = ctx
            .columns()
            .into_iter()
            .filter(|c| c.key.starts_with("field:"))
            .map(|c| (c.key, c.owner_user))
            .collect();
        assert_eq!(actual.len(), expected.len(), "{entity}");
        for (key, owner) in actual {
            assert_eq!(expected[&key].as_str().map(str::to_string), owner, "{key}");
        }
    }
    // static columns never carry a team
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    assert!(ctx
        .columns()
        .iter()
        .filter(|c| !c.key.starts_with("field:"))
        .all(|c| c.team_key.is_none() && c.owner_user.is_none()));
}
