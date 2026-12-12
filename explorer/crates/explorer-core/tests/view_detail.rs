//! B5: the UI-facing layer (`query::view`, `query::detail`) on the contract fixture.

mod fixture_db;

use std::path::Path;

use explorer_core::db::open_readonly;
use explorer_core::export::{CsvOptions, ExportMeta};
use explorer_core::query::detail::record_detail;
use explorer_core::query::view::{
    build_export, check_export_target, chips, counts, guess_organisation_key, run_view, view_meta,
    ExportFormat, QueryRequest,
};
use explorer_core::query::{describe_filters, Cell, Context, Entity};
use rusqlite::Connection;
use serde_json::{json, Value};

const ALPHA_PROPOSAL: &str = "86cf770c-9695-567f-8800-7fe06f9d4d42";
const ALPHA_PROJECT: &str = "98770c2c-c094-537c-b2e0-1b3e852ec2dd";
const MERGED_PROPOSAL: &str = "6aa9b2d2-100a-5b15-a791-a9f949237b73";
const OTHER_ORG: &str = "4ca1dae9-28bf-5748-961a-58b3ebff1dfb";

fn db() -> Option<(tempfile::TempDir, Connection)> {
    let tmp = tempfile::tempdir().unwrap();
    let path = fixture_db::build(tmp.path())?;
    let conn = open_readonly(&path).unwrap();
    Some((tmp, conn))
}

fn request(value: serde_json::Value) -> QueryRequest {
    serde_json::from_value(value).unwrap()
}

#[test]
fn organisation_is_guessed_and_counts_equal_the_visible_table() {
    let Some((_tmp, conn)) = db() else { return };
    assert_eq!(
        guess_organisation_key(&conn).unwrap().as_deref(),
        Some(fixture_db::ORG)
    );
    let c = counts(&conn, fixture_db::ORG).unwrap();
    // 7 proposal rows: one merged, one of another organisation -> 5 visible (like the table)
    assert_eq!(c.proposals, 5);
    assert_eq!(c.projects, 6);
    assert_eq!(c.matches_open, Some(2));
    let meta = view_meta(&conn, Entity::Proposals, fixture_db::ORG).unwrap();
    assert_eq!(meta.total, 5);
    assert!(meta.columns.iter().any(|c| c.key == "acronym" && c.default));
    assert!(meta.columns.iter().any(|c| c.key.starts_with("field:")));
}

#[test]
fn view_result_has_rows_facets_chips_and_the_unfiltered_total() {
    let Some((_tmp, conn)) = db() else { return };
    let all = run_view(
        &conn,
        &request(json!({"entity": "proposals", "columns": ["acronym", "status_code"], "sort": "acronym", "direction": "asc"})),
        fixture_db::ORG,
        true,
    )
    .unwrap();
    assert_eq!(all.total, 5);
    assert_eq!(all.unfiltered_total, 5);
    assert_eq!(all.columns, vec!["acronym", "status_code"]);
    assert!(all.chips.is_empty() && all.summary.is_empty());
    let facets = all.facets.unwrap();
    let status = facets.iter().find(|f| f.key == "status_code").unwrap();
    assert!(status.items.iter().any(|i| i.value == "(blank)"));

    let filtered = run_view(
        &conn,
        &request(json!({"entity": "proposals", "search": "alpha",
            "multi": [{"key": "status_code", "values": ["Submitted"]}],
            "columns": ["acronym"]})),
        fixture_db::ORG,
        false,
    )
    .unwrap();
    assert!(filtered.facets.is_none());
    assert_eq!(filtered.total, 1);
    assert_eq!(filtered.unfiltered_total, 5);
    assert_eq!(filtered.rows[0].id, ALPHA_PROPOSAL);
    assert_eq!(
        filtered
            .chips
            .iter()
            .map(|c| c.key.as_str())
            .collect::<Vec<_>>(),
        vec!["q", "status_code"]
    );
    assert_eq!(filtered.summary, "Search: alpha \u{b7} Status: Submitted");
}

#[test]
fn blank_filter_and_typed_user_field_ranges_go_through_the_same_layer() {
    let Some((_tmp, conn)) = db() else { return };
    let blank = run_view(
        &conn,
        &request(json!({"entity": "proposals", "multi": [{"key": "status_code", "values": ["(blank)"]}], "columns": ["acronym"]})),
        fixture_db::ORG,
        false,
    )
    .unwrap();
    assert_eq!(blank.total, 1, "whitespace-only status counts as blank");
    let range = run_view(
        &conn,
        &request(json!({"entity": "proposals", "ranges": [{"key": "field:amount", "min": "9.5", "max": "100.5"}], "columns": ["acronym"]})),
        fixture_db::ORG,
        false,
    )
    .unwrap();
    assert!(range.total >= 1);
    assert_eq!(range.chips[0].key, "field:amount");
    // an invalid bound is an error (shown inline by the UI), not a silently wider list
    let bad = run_view(
        &conn,
        &request(
            json!({"entity": "proposals", "ranges": [{"key": "field:amount", "min": "12,5"}]}),
        ),
        fixture_db::ORG,
        false,
    );
    assert!(bad.unwrap_err().to_string().contains("not a number"));
    // an empty bound alone is no filter
    let empty = run_view(
        &conn,
        &request(json!({"entity": "proposals", "ranges": [{"key": "field:amount"}]})),
        fixture_db::ORG,
        false,
    )
    .unwrap();
    assert!(empty.chips.is_empty());
}

#[test]
fn chips_equal_describe_filters() {
    let Some((_tmp, conn)) = db() else { return };
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, "Europe/Brussels").unwrap();
    let query = ctx
        .parse_query(
            &request(json!({"entity": "proposals", "search": "x",
                "multi": [{"key": "status_code", "values": ["A", "B"]}],
                "contains": [{"key": "call_identifier", "value": "HORIZON"}],
                "ranges": [{"key": "total_cost", "min": "1"}, {"key": "duration"}]}))
            .params(),
            10,
        )
        .unwrap();
    let described = describe_filters(&query);
    let from_chips: Vec<(String, String)> = chips(&query)
        .into_iter()
        .map(|c| (c.label, c.text))
        .collect();
    assert_eq!(from_chips, described);
    assert_eq!(described.len(), 4);
}

#[test]
fn detail_matches_the_table_and_collects_the_related_data() {
    let Some((_tmp, conn)) = db() else { return };
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, "Europe/Brussels").unwrap();
    let d = record_detail(&conn, &ctx, ALPHA_PROPOSAL).unwrap();
    assert_eq!(d.merged_into, None);
    // same display value as the table cell
    let table = run_view(
        &conn,
        &request(json!({"entity": "proposals", "search": "alpha", "columns": ["submission_date", "total_cost", "own_role", "program_code"]})),
        fixture_db::ORG,
        false,
    )
    .unwrap();
    assert_eq!(table.rows[0].id, ALPHA_PROPOSAL);
    for (index, key) in table.columns.iter().enumerate() {
        let field = d.fields.iter().find(|f| &f.key == key).unwrap();
        assert_eq!(field.value, table.rows[0].cells[index], "{key}");
    }
    assert!(!d.partners.is_empty());
    assert!(d.partners.iter().any(|p| p.own));
    assert!(matches!(
        d.partners[0].total_cost,
        Cell::Float(_) | Cell::Null
    ));
    assert!(d
        .links
        .iter()
        .any(|l| l.relation == "project" && l.id == ALPHA_PROJECT));
    assert!(d.acronyms.iter().any(|a| a.acronym == "ALPHA-OLD"));
    assert!(
        d.user_fields.iter().any(|f| f.key == "pi"),
        "fields without a value are listed"
    );
    assert!(!d.history.is_empty(), "edit_log of the user fields");

    let project_ctx =
        Context::load(&conn, Entity::Projects, fixture_db::ORG, "Europe/Brussels").unwrap();
    let p = record_detail(&conn, &project_ctx, ALPHA_PROJECT).unwrap();
    assert!(p
        .links
        .iter()
        .any(|l| l.relation == "proposal" && l.id == ALPHA_PROPOSAL));
}

#[test]
fn merged_records_report_their_survivor_and_other_organisations_are_not_found() {
    let Some((_tmp, conn)) = db() else { return };
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, "Europe/Brussels").unwrap();
    let merged = record_detail(&conn, &ctx, MERGED_PROPOSAL).unwrap();
    assert!(merged.merged_into.is_some());
    assert!(merged.links.iter().any(|l| l.relation == "merged_into"));
    assert!(record_detail(&conn, &ctx, OTHER_ORG).is_err());
    assert!(record_detail(&conn, &ctx, "nope' OR '1'='1").is_err());
}

#[test]
fn export_uses_all_filtered_rows_the_visible_columns_and_the_view_sort() {
    let Some((_tmp, conn)) = db() else { return };
    let req = request(json!({"entity": "proposals", "page": 3, "page_size": 1,
        "columns": ["acronym", "status_code"], "sort": "acronym", "direction": "desc"}));
    let meta = ExportMeta::now_with_snapshot(8, "2026-03-15T10:00:00Z");
    let csv = build_export(
        &conn,
        &req,
        fixture_db::ORG,
        ExportFormat::Csv,
        &CsvOptions::default(),
        &meta,
    )
    .unwrap();
    assert_eq!(csv.rows, 5, "paging is ignored");
    let text = String::from_utf8(csv.bytes).unwrap();
    let lines: Vec<&str> = text.trim_start_matches('\u{feff}').lines().collect();
    assert_eq!(lines[0], "Local ID;Acronym;Status");
    assert_eq!(lines.len(), 6);
    assert!(
        lines[1].contains("ZETA"),
        "sorted descending by the view: {}",
        lines[1]
    );
    let (companion_name, summary) = csv.companion.unwrap();
    assert!(companion_name.ends_with("rows.txt") && csv.file_name.ends_with("rows.csv"));
    assert!(summary.contains("Snapshot"), "{summary}");
    let xlsx = build_export(
        &conn,
        &req,
        fixture_db::ORG,
        ExportFormat::Xlsx,
        &CsvOptions::default(),
        &meta,
    )
    .unwrap();
    assert_eq!(&xlsx.bytes[..2], b"PK");
    assert!(xlsx.companion.is_none());
}

#[test]
fn export_headers_follow_a_key_map_and_fall_back_to_the_core_label() {
    let Some((_tmp, conn)) = db() else { return };
    let req = request(json!({"entity": "proposals", "columns": ["acronym", "status_code"]}));
    let meta = ExportMeta::now_with_snapshot(8, "2026-03-15T10:00:00Z");
    let headers: explorer_core::export::Headers = [
        ("local_id".to_string(), "Lokale ID".to_string()),
        ("acronym".to_string(), "Akronym".to_string()),
    ]
    .into();
    let csv = explorer_core::query::view::build_export_with_headers(
        &conn,
        &req,
        fixture_db::ORG,
        ExportFormat::Csv,
        &CsvOptions::default(),
        &meta,
        &headers,
    )
    .unwrap();
    let text = String::from_utf8(csv.bytes).unwrap();
    assert_eq!(
        text.trim_start_matches('\u{feff}').lines().next().unwrap(),
        "Lokale ID;Akronym;Status"
    );
}

#[test]
fn csv_decimal_option_reaches_the_file() {
    let Some((_tmp, conn)) = db() else { return };
    let req = request(json!({"entity": "proposals", "search": "beta", "columns": ["total_cost"]}));
    let meta = ExportMeta::now_with_snapshot(8, "2026-03-15T10:00:00Z");
    let comma = build_export(
        &conn,
        &req,
        fixture_db::ORG,
        ExportFormat::Csv,
        &CsvOptions::default(),
        &meta,
    )
    .unwrap();
    let point = build_export(
        &conn,
        &req,
        fixture_db::ORG,
        ExportFormat::Csv,
        &CsvOptions::default().with_decimal_separator('.').unwrap(),
        &meta,
    )
    .unwrap();
    let c = String::from_utf8(comma.bytes).unwrap();
    let p = String::from_utf8(point.bytes).unwrap();
    assert!(c.contains(";75000,5"), "{c}");
    assert!(p.contains(";75000.5"), "{p}");
}

#[test]
fn exports_never_land_inside_the_shared_data_folder() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("Library");
    std::fs::create_dir_all(root.join("EU-Data-Explorer/inbox/anna")).unwrap();
    let inside = [
        root.join("EU-Data-Explorer/x.xlsx"),
        root.join("EU-Data-Explorer/inbox/anna/x.csv"),
        root.join("EU-Data-Explorer/new-folder/x.csv"),
        root.join("EU-Data-Explorer/../EU-Data-Explorer/x.csv"),
    ];
    for path in &inside {
        assert!(check_export_target(path, Some(&root)).is_err(), "{path:?}");
    }
    let outside = [
        root.join("x.xlsx"),
        tmp.path().join("Desktop/x.xlsx"),
        root.join("EU-Data-Explorer-old/x.xlsx"),
    ];
    for path in &outside {
        assert!(check_export_target(path, Some(&root)).is_ok(), "{path:?}");
    }
    assert!(check_export_target(Path::new("/anywhere/x.csv"), None).is_ok());
    #[cfg(unix)]
    {
        let link = tmp.path().join("link");
        std::os::unix::fs::symlink(root.join("EU-Data-Explorer"), &link).unwrap();
        assert!(check_export_target(&link.join("x.csv"), Some(&root)).is_err());
    }
}

fn keys(value: &serde_json::Value) -> Vec<String> {
    let mut keys: Vec<String> = value.as_object().expect("object").keys().cloned().collect();
    keys.sort();
    keys
}

fn expected(shapes: &serde_json::Value, name: &str) -> Vec<String> {
    let mut list: Vec<String> = shapes[name]
        .as_array()
        .unwrap_or_else(|| panic!("shape {name}"))
        .iter()
        .map(|v| v.as_str().unwrap().to_string())
        .collect();
    list.sort();
    list
}

/// The UI (TypeScript) and the backend meet only through JSON: the exact request the UI sends
/// (with its explicit `null`s) must deserialise, and the answers must have the keys of `types.ts`
/// (`ui/src/lib/ipc-shapes.json`, also checked against the mock in Vitest).
/// A shared field of the list: team and personal fields carry optional keys of their own (their
/// shapes are pinned in `ipc_teams.rs`).
fn global_field(list: &Value) -> &Value {
    list.as_array()
        .unwrap()
        .iter()
        .find(|f| f["key"] == "notes")
        .expect("the fixture's global field `notes`")
}

#[test]
fn the_json_crossing_the_ipc_boundary_has_the_shape_the_ui_expects() {
    let Some((_tmp, conn)) = db() else { return };
    let shapes: serde_json::Value = serde_json::from_slice(
        &std::fs::read(fixture_db::repo_root().join("explorer/ui/src/lib/ipc-shapes.json"))
            .unwrap(),
    )
    .unwrap();

    // exactly what `browse.request()` sends for a filtered, sorted first page
    let sent = json!({
        "entity": "proposals", "search": "", "multi": [{"key": "status_code", "values": ["Submitted"]}],
        "contains": [], "ranges": [{"key": "total_cost", "min": "1", "max": null}],
        "sort": null, "direction": null, "page": 1, "page_size": 200, "columns": ["acronym", "total_cost"]
    });
    let request: QueryRequest = serde_json::from_value(sent).unwrap();
    let view = run_view(&conn, &request, fixture_db::ORG, true).unwrap();
    let value = serde_json::to_value(&view).unwrap();
    assert_eq!(keys(&value), expected(&shapes, "ViewResult"));
    assert_eq!(keys(&value["rows"][0]), expected(&shapes, "Row"));
    assert_eq!(keys(&value["chips"][0]), expected(&shapes, "FilterChip"));
    assert_eq!(keys(&value["facets"][0]), expected(&shapes, "Facet"));
    assert_eq!(
        keys(&value["facets"][0]["items"][0]),
        expected(&shapes, "FacetItem")
    );
    // cells are plain JSON values (null, string or number), as `Cell` in types.ts
    for cell in value["rows"][0]["cells"].as_array().unwrap() {
        assert!(cell.is_null() || cell.is_string() || cell.is_number());
    }

    let meta = serde_json::to_value(view_meta(&conn, Entity::Proposals, fixture_db::ORG).unwrap())
        .unwrap();
    assert_eq!(keys(&meta), expected(&shapes, "ViewMeta"));
    assert_eq!(keys(&meta["columns"][0]), expected(&shapes, "Column"));
    assert_eq!(
        keys(global_field(&meta["user_fields"])),
        expected(&shapes, "UserFieldDef")
    );
    let c = serde_json::to_value(counts(&conn, fixture_db::ORG).unwrap()).unwrap();
    assert_eq!(keys(&c), expected(&shapes, "Counts"));

    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, "Europe/Brussels").unwrap();
    let d = serde_json::to_value(record_detail(&conn, &ctx, ALPHA_PROPOSAL).unwrap()).unwrap();
    assert_eq!(keys(&d), expected(&shapes, "RecordDetail"));
    assert_eq!(keys(&d["fields"][0]), expected(&shapes, "DetailField"));
    assert_eq!(keys(&d["partners"][0]), expected(&shapes, "Partner"));
    assert_eq!(keys(&d["history"][0]), expected(&shapes, "HistoryEntry"));
    assert_eq!(keys(&d["links"][0]), expected(&shapes, "LinkedRecord"));
    assert_eq!(keys(&d["acronyms"][0]), expected(&shapes, "AcronymEntry"));
    assert_eq!(
        keys(global_field(&d["user_fields"])),
        expected(&shapes, "UserFieldValue")
    );
    assert_eq!(d["entity"], "proposals");
    assert_eq!(d["links"][0]["entity"], "projects");
    assert_eq!(
        meta["columns"][0]["kind"]
            .as_str()
            .map(|k| k.contains(char::is_uppercase)),
        Some(false)
    );
}

#[test]
fn links_to_other_organisations_are_not_shown() {
    let Some((tmp, conn)) = db() else { return };
    drop(conn);
    // make the linked project belong to another organisation in a scratch copy
    let path = tmp.path().join("fixture.sqlite3");
    let rw = Connection::open(&path).unwrap();
    rw.execute(
        "UPDATE projects SET organisation_key = 'OTHER_ORG' WHERE id = ?1",
        [ALPHA_PROJECT],
    )
    .unwrap();
    drop(rw);
    let conn = open_readonly(&path).unwrap();
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, "Europe/Brussels").unwrap();
    let d = record_detail(&conn, &ctx, ALPHA_PROPOSAL).unwrap();
    assert!(
        d.links.iter().all(|l| l.id != ALPHA_PROJECT),
        "{:?}",
        d.links
    );
}

#[test]
fn export_columns_follow_the_order_of_the_request() {
    let Some((_tmp, conn)) = db() else { return };
    let req = request(json!({"entity": "proposals", "columns": ["status_code", "acronym"]}));
    let meta = ExportMeta::now_with_snapshot(8, "2026-03-15T10:00:00Z");
    for format in [ExportFormat::Csv, ExportFormat::Xlsx] {
        let file = build_export(
            &conn,
            &req,
            fixture_db::ORG,
            format,
            &CsvOptions::default(),
            &meta,
        )
        .unwrap();
        if format == ExportFormat::Csv {
            let text = String::from_utf8(file.bytes).unwrap();
            assert_eq!(
                text.trim_start_matches('\u{feff}').lines().next().unwrap(),
                "Local ID;Status;Acronym"
            );
        } else {
            let mut book: calamine::Xlsx<_> =
                calamine::open_workbook_from_rs(std::io::Cursor::new(file.bytes)).unwrap();
            use calamine::Reader;
            let range = book.worksheet_range("Proposals").unwrap();
            let header: Vec<String> = range
                .rows()
                .next()
                .unwrap()
                .iter()
                .map(|c| c.to_string())
                .collect();
            assert_eq!(header, ["Local ID", "Status", "Acronym"]);
        }
    }
}
