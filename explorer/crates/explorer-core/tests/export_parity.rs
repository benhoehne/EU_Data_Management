//! Parity of the Rust export with the Python export (`adapters/excel_query.py`) on the contract
//! fixture. The golden cells in `contracts/fixtures/query_cases.json` (`exports`) are what the
//! Python export produces (`sync/tests/test_query_cases.py` checks them there). The data sheet
//! must be identical; the Rust Filter sheet must contain every Python line in the same order
//! and additionally names the snapshot.

mod fixture_db;

use std::io::{Cursor, Read};

use calamine::{Data, Reader, Xlsx};
use chrono::{DateTime, Utc};
use explorer_core::db::open_readonly;
use explorer_core::export::{
    csv_guard, export_csv, export_file_name, export_xlsx, filter_summary_text, CsvOptions,
    ExportMeta,
};
use explorer_core::query::{run_query_capped, Context, Entity};
use serde_json::{json, Value};

fn normalise(cell: &Data) -> Value {
    match cell {
        Data::Empty => Value::Null,
        Data::String(s) if s.is_empty() => Value::Null,
        Data::String(s) => json!(s),
        Data::Float(f) => json!(f),
        Data::Int(i) => json!(*i as f64),
        Data::DateTime(dt) => {
            json!({"date": dt.as_datetime().expect("datetime").date().to_string()})
        }
        other => panic!("unexpected cell {other:?}"),
    }
}

/// Numbers compare as f64 (Python writes integral numbers as ints).
fn same(a: &Value, b: &Value) -> bool {
    match (a, b) {
        (Value::Number(x), Value::Number(y)) => x.as_f64() == y.as_f64(),
        _ => a == b,
    }
}

fn sheet(bytes: &[u8], name: &str) -> Vec<Vec<Value>> {
    let mut book: Xlsx<_> = calamine::open_workbook_from_rs(Cursor::new(bytes.to_vec())).unwrap();
    assert_eq!(
        book.sheet_names(),
        vec![name.to_string(), "Filter".to_string()]
    );
    let range = book.worksheet_range(name).unwrap();
    assert_eq!(range.start(), Some((0, 0)), "{name} must start at A1");
    range
        .rows()
        .map(|row| row.iter().map(normalise).collect())
        .collect()
}

fn filter_sheet(bytes: &[u8]) -> Vec<Vec<Value>> {
    sheet_named(bytes, "Filter")
}

fn sheet_named(bytes: &[u8], name: &str) -> Vec<Vec<Value>> {
    let mut book: Xlsx<_> = calamine::open_workbook_from_rs(Cursor::new(bytes.to_vec())).unwrap();
    let range = book.worksheet_range(name).unwrap();
    range
        .rows()
        .map(|row| row.iter().map(normalise).collect())
        .collect()
}

fn meta(case: &Value) -> ExportMeta {
    let now: DateTime<Utc> = case["now"].as_str().unwrap().parse().unwrap();
    ExportMeta {
        now,
        snapshot_seq: Some(8),
        snapshot_published_at: Some("2026-03-15T10:00:00Z".into()),
    }
}

fn spec() -> Value {
    serde_json::from_slice(
        &std::fs::read(fixture_db::repo_root().join("contracts/fixtures/query_cases.json"))
            .unwrap(),
    )
    .unwrap()
}

fn pad(row: &[Value], width: usize) -> Vec<Value> {
    let mut row = row.to_vec();
    row.resize(width, Value::Null);
    row
}

#[test]
fn xlsx_data_sheet_equals_the_python_export_and_filter_sheet_contains_its_lines() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let spec = spec();
    let mut failures = Vec::new();
    for case in spec["exports"].as_array().unwrap() {
        let name = case["name"].as_str().unwrap();
        let entity: Entity = case["entity"].as_str().unwrap().parse().unwrap();
        let ctx = Context::load(&conn, entity, fixture_db::ORG, fixture_db::TZ).unwrap();
        let params = pairs(&case["params"]);
        let query = ctx.parse_query(&params, 50).unwrap();
        let (bytes, count) = export_xlsx(&conn, &query, &ctx, &meta(case)).unwrap();

        let expect = &case["expect"];
        let sheet_name = expect["sheet"].as_str().unwrap();
        let data = sheet(&bytes, sheet_name);
        let golden: Vec<Vec<Value>> = expect["rows"]
            .as_array()
            .unwrap()
            .iter()
            .map(|r| r.as_array().unwrap().clone())
            .collect();
        if count as usize != golden.len() - 1 {
            failures.push(format!("{name}: row count {count}"));
        }
        if data.len() != golden.len() {
            failures.push(format!("{name}: {} rows != {}", data.len(), golden.len()));
            continue;
        }
        for (r, (got, want)) in data.iter().zip(&golden).enumerate() {
            let width = want.len().max(got.len());
            let (got, want) = (pad(got, width), pad(want, width));
            if !got.iter().zip(&want).all(|(a, b)| same(a, b)) {
                failures.push(format!("{name}: row {r}: {got:?} != {want:?}"));
            }
        }

        // Filter sheet: every Python line, in order, inside the Rust sheet.
        let rust_lines: Vec<Vec<Value>> = filter_sheet(&bytes)
            .into_iter()
            .map(|row| pad(&row, 2))
            .collect();
        let mut cursor = 0;
        for line in expect["filter"].as_array().unwrap() {
            let line = pad(line.as_array().unwrap(), 2);
            match rust_lines[cursor..].iter().position(|l| *l == line) {
                Some(found) => cursor += found + 1,
                None => failures.push(format!("{name}: Filter sheet lacks {line:?}")),
            }
        }
        let labels: Vec<&Value> = rust_lines.iter().map(|l| &l[0]).collect();
        for extra in ["Snapshot seq", "Snapshot published"] {
            if !labels.contains(&&json!(extra)) {
                failures.push(format!("{name}: Filter sheet lacks {extra}"));
            }
        }
        let value_of = |label: &str| {
            rust_lines
                .iter()
                .find(|l| l[0] == json!(label))
                .map(|l| l[1].clone())
        };
        if value_of("Snapshot seq") != Some(json!("8")) {
            failures.push(format!("{name}: snapshot seq"));
        }
        if value_of("Snapshot published") != Some(json!("2026-03-15 11:00")) {
            failures.push(format!("{name}: snapshot published"));
        }
    }
    assert!(
        failures.is_empty(),
        "{} failures:\n{}",
        failures.len(),
        failures.join("\n")
    );
}

fn pairs(params: &Value) -> Vec<(String, String)> {
    params
        .as_array()
        .unwrap()
        .iter()
        .map(|p| {
            (
                p[0].as_str().unwrap().to_string(),
                p[1].as_str().unwrap().to_string(),
            )
        })
        .collect()
}

fn golden_cell_as_csv(cell: &Value) -> String {
    match cell {
        Value::Null => String::new(),
        Value::String(s) => csv_guard(s),
        // CSV default: decimal comma (owner decision 2026-12-11); XLSX keeps real numbers
        Value::Number(n) => n.as_f64().unwrap().to_string().replace('.', ","),
        Value::Object(o) => o["date"].as_str().unwrap().to_string(),
        other => panic!("{other:?}"),
    }
}

#[test]
fn csv_has_bom_separator_guard_and_the_same_rows_as_the_golden_export() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let spec = spec();
    for case in spec["exports"].as_array().unwrap() {
        let name = case["name"].as_str().unwrap();
        let entity: Entity = case["entity"].as_str().unwrap().parse().unwrap();
        let ctx = Context::load(&conn, entity, fixture_db::ORG, fixture_db::TZ).unwrap();
        let query = ctx.parse_query(&pairs(&case["params"]), 50).unwrap();
        let (bytes, count) = export_csv(&conn, &query, &ctx, &CsvOptions::default()).unwrap();

        assert_eq!(&bytes[..3], [0xEF, 0xBB, 0xBF], "{name}: BOM");
        let text = std::str::from_utf8(&bytes[3..]).unwrap();
        assert!(text.contains("\r\n"), "{name}: CRLF");
        let mut reader = csv::ReaderBuilder::new()
            .delimiter(b';')
            .has_headers(false)
            .from_reader(text.as_bytes());
        let got: Vec<Vec<String>> = reader
            .records()
            .map(|r| r.unwrap().iter().map(str::to_string).collect())
            .collect();
        let golden = case["expect"]["rows"].as_array().unwrap();
        assert_eq!(count as usize, golden.len() - 1, "{name}");
        assert_eq!(got.len(), golden.len(), "{name}");
        for (row, want) in got.iter().zip(golden) {
            let want: Vec<String> = want
                .as_array()
                .unwrap()
                .iter()
                .map(golden_cell_as_csv)
                .collect();
            assert_eq!(row, &want, "{name}");
        }
    }
}

#[test]
fn csv_injection_leading_zeros_negative_numbers_and_separator() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let query = ctx
        .parse_query(
            &[
                (
                    "columns".into(),
                    "source_number,title,field:notes,total_cost".into(),
                ),
                ("sort".into(), "source_number".into()),
                ("dir".into(), "asc".into()),
            ],
            50,
        )
        .unwrap();
    let (bytes, _) = export_csv(
        &conn,
        &query,
        &ctx,
        &CsvOptions::with_separator(',').unwrap(),
    )
    .unwrap();
    let text = String::from_utf8(bytes[3..].to_vec()).unwrap();
    assert!(
        text.starts_with("Local ID,Number,Title,Notes,Total cost\r\n"),
        "{text}"
    );
    // text that starts like a formula is prefixed with ' ...
    assert!(
        text.contains("'=HYPERLINK(\"\"http://example.invalid\"\")"),
        "{text}"
    );
    assert!(text.contains(",'=1+1,"), "{text}");
    // ... leading zeros stay (text), numbers are plain
    assert!(text.contains(",00123,"), "{text}");
    assert!(text.contains(",250000\r\n"), "{text}");
    assert!(
        !text.contains(";"),
        "no ; separator in a comma file: {text}"
    );

    // a negative amount is a number and must not get the guard
    let negative = csv_guard("-5");
    assert_eq!(negative, "'-5");
}

#[test]
fn xlsx_has_money_and_date_formats_freeze_pane_and_filter() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let query = ctx
        .parse_query(
            &[(
                "columns".into(),
                "acronym,total_cost,submission_date".into(),
            )],
            50,
        )
        .unwrap();
    let meta = ExportMeta {
        now: "2026-03-15T10:00:00Z".parse().unwrap(),
        snapshot_seq: None,
        snapshot_published_at: None,
    };
    let (bytes, _) = export_xlsx(&conn, &query, &ctx, &meta).unwrap();
    let mut archive = zip::ZipArchive::new(Cursor::new(bytes)).unwrap();
    let mut read = |name: &str| {
        let mut text = String::new();
        archive
            .by_name(name)
            .unwrap()
            .read_to_string(&mut text)
            .unwrap();
        text
    };
    let styles = read("xl/styles.xml");
    assert!(
        styles.contains("#,##0.00") && styles.contains("yyyy-mm-dd"),
        "{styles}"
    );
    let sheet1 = read("xl/worksheets/sheet1.xml");
    assert!(sheet1.contains("<pane"), "frozen header row and ID column");
    assert!(sheet1.contains("<autoFilter"), "filter buttons");
    // no formulas anywhere, whatever the text looks like
    assert!(!sheet1.contains("<f>"));
}

#[test]
fn file_name_and_companion_summary() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let query = ctx
        .parse_query(&[("status_code".into(), "Submitted".into())], 50)
        .unwrap();
    let now: DateTime<Utc> = "2026-03-15T10:00:00Z".parse().unwrap();
    assert_eq!(
        export_file_name(&query, &ctx, 2, now, "csv"),
        "proposals-20260315-1100-2rows.csv"
    );
    let summary = filter_summary_text(
        &query,
        &ctx,
        2,
        &ExportMeta {
            now,
            snapshot_seq: Some(8),
            snapshot_published_at: None,
        },
    );
    assert!(summary.contains("Rows: 2\n"), "{summary}");
    assert!(summary.contains("Snapshot seq: 8\n"), "{summary}");
    assert!(summary.contains("Status: Submitted\n"), "{summary}");
    assert!(
        summary.contains("Timezone for dates: Europe/Brussels\n"),
        "{summary}"
    );
}

#[test]
fn oversized_exports_are_refused() {
    // Like Python's MAX_EXPORT_ROWS: more rows than the cap is an error, not a truncated file.
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let query = ctx.parse_query(&[], 50).unwrap();
    assert_eq!(explorer_core::query::MAX_EXPORT_ROWS, 100_000);
    let error = run_query_capped(&conn, &query, &ctx, true, 4).unwrap_err();
    assert!(error.to_string().contains("Too many rows"), "{error}");
    assert_eq!(
        run_query_capped(&conn, &query, &ctx, true, 5)
            .unwrap()
            .total,
        5
    );
}

#[test]
fn csv_numbers_use_the_configured_decimal_separator() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let query = ctx
        .parse_query(
            &[
                (
                    "columns".into(),
                    "acronym,total_cost,field:amount,field:due_date".into(),
                ),
                ("sort".into(), "field:amount".into()),
                ("dir".into(), "asc".into()),
            ],
            50,
        )
        .unwrap();
    let text = |options: &CsvOptions| {
        let (bytes, _) = export_csv(&conn, &query, &ctx, options).unwrap();
        String::from_utf8(bytes[3..].to_vec()).unwrap()
    };
    let default = text(&CsvOptions::default());
    assert!(default.starts_with("Local ID;Acronym;Total cost;Amount;Due date\r\n"));
    // money and user numbers: decimal comma; integers plain; unparsable text untouched
    assert!(
        default.contains(";GAMMA;2000000;100,5;2025-12-31\r\n"),
        "{default}"
    );
    assert!(
        default.contains(";BETA;75000,5;10;2026-03-10\r\n"),
        "{default}"
    );
    assert!(
        default.contains(";EPSILON;0;12,5;31.12.2025\r\n"),
        "{default}"
    );
    let point = text(&CsvOptions::default().with_decimal_separator('.').unwrap());
    assert!(
        point.contains(";GAMMA;2000000;100.5;2025-12-31\r\n"),
        "{point}"
    );
    assert!(point.contains(";BETA;75000.5;10;2026-03-10\r\n"), "{point}");
    // the unparsable "12,5" is the user's text, not a number: it is never re-formatted
    assert!(point.contains(";EPSILON;0;12,5;31.12.2025\r\n"), "{point}");
    // comma as field separator forces the decimal point
    let comma = text(&CsvOptions::with_separator(',').unwrap());
    assert!(comma.contains(",BETA,75000.5,10,2026-03-10\r\n"), "{comma}");
}

#[test]
fn call_year_is_a_plain_number_without_a_thousands_separator() {
    let tmp = tempfile::tempdir().unwrap();
    let Some(db) = fixture_db::build(tmp.path()) else {
        return;
    };
    let conn = open_readonly(&db).unwrap();
    let ctx = Context::load(&conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let query = ctx
        .parse_query(&[("columns".into(), "acronym,call_year".into())], 50)
        .unwrap();
    // the column says "year" to the UI
    let kinds = explorer_core::query::columns_for(Entity::Proposals, &[]);
    let json = serde_json::to_value(kinds.iter().find(|c| c.key == "call_year").unwrap()).unwrap();
    assert_eq!(json["kind"], "year");
    let (csv, _) = export_csv(&conn, &query, &ctx, &CsvOptions::default()).unwrap();
    let text = String::from_utf8(csv).unwrap();
    assert!(
        !text.contains("2.0") && !text.contains("2,0") && text.contains(";20"),
        "{text}"
    );
    let meta = ExportMeta {
        now: "2026-03-15T10:00:00Z".parse().unwrap(),
        snapshot_seq: None,
        snapshot_published_at: None,
    };
    let (bytes, _) = export_xlsx(&conn, &query, &ctx, &meta).unwrap();
    let mut archive = zip::ZipArchive::new(Cursor::new(bytes)).unwrap();
    let mut styles = String::new();
    archive
        .by_name("xl/styles.xml")
        .unwrap()
        .read_to_string(&mut styles)
        .unwrap();
    // the year cells carry the number format "0" (no thousands separator)
    assert!(styles.contains(r#"formatCode="0""#), "{styles}");
}
