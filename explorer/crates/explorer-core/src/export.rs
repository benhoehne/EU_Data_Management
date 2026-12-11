//! Export of **all** rows matching a query (no paging), with the visible columns, the view's
//! sort order and the user fields that are shown (plan B4).
//!
//! - XLSX: real numbers and dates, text cells always literal strings (`=HYPERLINK(...)` stays
//!   text), a `Filter` sheet with filters, row count, snapshot `seq`/date and time zone.
//! - CSV (D12): UTF-8 with BOM, separator from the settings (default `;`), formula-injection
//!   guard for text cells, filter summary as a companion text.
//!
//! The data sheet equals the Python export (`adapters/excel_query.py`); the Rust Filter sheet
//! additionally names the snapshot. `tests/export_parity.rs` checks both against a shared golden.

use std::collections::{HashMap, HashSet};

use chrono::{DateTime, NaiveDate, Utc};
use rusqlite::Connection;
use rust_xlsxwriter::{ExcelDateTime, Format, Workbook, Worksheet};

use crate::error::{Error, Result};
use crate::query::{
    columns_for, describe_filters, iso_to_local, run_query, Cell, Column, Context, Direction, Kind,
    Page, Query,
};

/// Excel's limit for the text in one cell.
const MAX_CELL_CHARS: usize = 32_767;
const MONEY_FORMAT: &str = "#,##0.00";
const DATE_FORMAT: &str = "yyyy-mm-dd";
/// Years are numbers without a thousands separator.
const YEAR_FORMAT: &str = "0";

/// What the Filter sheet / summary says about the moment and the snapshot of the export.
#[derive(Debug, Clone)]
pub struct ExportMeta {
    pub now: DateTime<Utc>,
    pub snapshot_seq: Option<u64>,
    pub snapshot_published_at: Option<String>,
}

impl ExportMeta {
    pub fn now_with_snapshot(seq: u64, published_at: &str) -> Self {
        ExportMeta {
            now: Utc::now(),
            snapshot_seq: Some(seq),
            snapshot_published_at: Some(published_at.to_string()),
        }
    }
}

fn xlsx_error(error: rust_xlsxwriter::XlsxError) -> Error {
    Error::Other(format!("could not write the Excel file: {error}"))
}

/// Narrows an export to a named subset of the rows of the query (the "PI missing" view): only
/// rows whose id is in `ids` are written, in the view's sort order, and the Filter sheet / CSV
/// summary states `mode`.
#[derive(Debug, Clone, Copy)]
pub struct ExportScope<'a> {
    pub ids: &'a HashSet<String>,
    pub mode: &'a str,
}

struct Prepared {
    page: Page,
    columns: Vec<Column>,
}

fn prepare(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
    scope: Option<&ExportScope>,
) -> Result<Prepared> {
    let mut page = run_query(conn, query, ctx, true)?;
    if let Some(scope) = scope {
        page.rows.retain(|row| scope.ids.contains(&row.id));
        page.total = page.rows.len() as u64;
    }
    let all = columns_for(query.entity, &query.user_fields);
    let columns = page
        .columns
        .iter()
        .map(|key| {
            all.iter()
                .find(|c| &c.key == key)
                .cloned()
                .expect("query columns are validated")
        })
        .collect();
    Ok(Prepared { page, columns })
}

fn sorted_by(query: &Query) -> String {
    let all = columns_for(query.entity, &query.user_fields);
    let label = all
        .iter()
        .find(|c| c.key == query.sort)
        .map(|c| c.label.as_str())
        .unwrap_or(query.sort.as_str());
    let direction = match query.direction {
        Direction::Asc => "asc",
        Direction::Desc => "desc",
    };
    format!("{label} ({direction})")
}

/// The facts above the filter list (shared by the Filter sheet and the CSV summary).
pub fn summary_facts(
    query: &Query,
    ctx: &Context,
    rows: u64,
    meta: &ExportMeta,
) -> Vec<(String, String)> {
    let local = meta.now.with_timezone(&ctx.tz);
    let mut facts = vec![
        ("Entity".to_string(), query.entity.as_str().to_string()),
        (
            "Exported".to_string(),
            local.format("%Y-%m-%d %H:%M %Z").to_string(),
        ),
        ("Rows".to_string(), rows.to_string()),
    ];
    if let Some(seq) = meta.snapshot_seq {
        facts.push(("Snapshot seq".to_string(), seq.to_string()));
    }
    if let Some(published) = &meta.snapshot_published_at {
        facts.push((
            "Snapshot published".to_string(),
            iso_to_local(published, &ctx.tz),
        ));
    }
    facts.push((
        "Latest import finished".to_string(),
        ctx.latest_finished_at
            .as_deref()
            .map(|raw| iso_to_local(raw, &ctx.tz))
            .unwrap_or_else(|| "unknown".to_string()),
    ));
    facts.push(("Sorted by".to_string(), sorted_by(query)));
    facts.push(("Timezone for dates".to_string(), ctx.tz.to_string()));
    facts
}

/// All lines of the Filter sheet: the facts, a blank line, `Filters` and one line per filter.
pub fn filter_sheet_lines(
    query: &Query,
    ctx: &Context,
    rows: u64,
    meta: &ExportMeta,
) -> Vec<(String, String)> {
    filter_sheet_lines_scoped(query, ctx, rows, meta, None)
}

/// [`filter_sheet_lines`] with a `Mode` line right after `Rows` when the export is scoped.
pub fn filter_sheet_lines_scoped(
    query: &Query,
    ctx: &Context,
    rows: u64,
    meta: &ExportMeta,
    scope: Option<&ExportScope>,
) -> Vec<(String, String)> {
    let filters = describe_filters(query);
    let mut lines = summary_facts(query, ctx, rows, meta);
    if let Some(scope) = scope {
        let at = lines
            .iter()
            .position(|(k, _)| k == "Rows")
            .map_or(0, |i| i + 1);
        lines.insert(at, ("Mode".to_string(), scope.mode.to_string()));
    }
    lines.push((String::new(), String::new()));
    lines.push((
        "Filters".to_string(),
        if filters.is_empty() { "(none)" } else { "" }.to_string(),
    ));
    lines.extend(filters);
    lines
}

fn clip(text: &str) -> &str {
    match text.char_indices().nth(MAX_CELL_CHARS) {
        Some((index, _)) => &text[..index],
        None => text,
    }
}

fn write_text(sheet: &mut Worksheet, row: u32, col: u16, text: &str) -> Result<()> {
    // Always a literal string, never a formula.
    sheet
        .write_string(row, col, clip(text))
        .map_err(xlsx_error)?;
    Ok(())
}

struct Formats {
    money: Format,
    year: Format,
    date: Format,
    plain: Format,
}

impl Formats {
    fn number(&self, kind: Kind) -> &Format {
        match kind {
            Kind::Money => &self.money,
            Kind::Year => &self.year,
            _ => &self.plain,
        }
    }
}

fn write_cell(
    sheet: &mut Worksheet,
    row: u32,
    col: u16,
    cell: &Cell,
    kind: Kind,
    formats: &Formats,
) -> Result<()> {
    match cell {
        Cell::Null => {}
        Cell::Text(text) => {
            let day = matches!(kind, Kind::DateMs | Kind::Day)
                .then(|| NaiveDate::parse_from_str(text, "%Y-%m-%d").ok())
                .flatten();
            match day {
                Some(day) => {
                    use chrono::Datelike;
                    let value = ExcelDateTime::from_ymd(
                        day.year() as u16,
                        day.month() as u8,
                        day.day() as u8,
                    )
                    .map_err(xlsx_error)?;
                    sheet
                        .write_datetime_with_format(row, col, &value, &formats.date)
                        .map_err(xlsx_error)?;
                }
                None => write_text(sheet, row, col, text)?,
            }
        }
        Cell::Int(number) => {
            sheet
                .write_number_with_format(row, col, *number as f64, formats.number(kind))
                .map_err(xlsx_error)?;
        }
        Cell::Float(number) => {
            sheet
                .write_number_with_format(row, col, *number, formats.number(kind))
                .map_err(xlsx_error)?;
        }
    }
    Ok(())
}

/// XLSX of every row matching `query`. Returns the file and the number of rows.
pub fn export_xlsx(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
    meta: &ExportMeta,
) -> Result<(Vec<u8>, u64)> {
    export_xlsx_with_headers(conn, query, ctx, meta, &Headers::new())
}

/// Column header texts by column key (plus `local_id`); a key that is missing keeps the core label.
/// Lets the app write the headers in its own language while the core labels (and the parity
/// cases that depend on them) stay English.
pub type Headers = HashMap<String, String>;

fn relabel(columns: &mut [Column], headers: &Headers) {
    for column in columns {
        if let Some(text) = headers.get(&column.key).filter(|t| !t.trim().is_empty()) {
            column.label = text.clone();
        }
    }
}

fn local_id_header(headers: &Headers) -> &str {
    headers
        .get("local_id")
        .map(String::as_str)
        .filter(|t| !t.trim().is_empty())
        .unwrap_or("Local ID")
}

/// [`export_xlsx`] with translated column headers.
pub fn export_xlsx_with_headers(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
    meta: &ExportMeta,
    headers: &Headers,
) -> Result<(Vec<u8>, u64)> {
    export_xlsx_scoped(conn, query, ctx, meta, headers, None)
}

/// [`export_xlsx_with_headers`] restricted to a [`ExportScope`] (none = every row).
pub fn export_xlsx_scoped(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
    meta: &ExportMeta,
    headers: &Headers,
    scope: Option<&ExportScope>,
) -> Result<(Vec<u8>, u64)> {
    let Prepared { page, mut columns } = prepare(conn, query, ctx, scope)?;
    relabel(&mut columns, headers);
    let formats = Formats {
        money: Format::new().set_num_format(MONEY_FORMAT),
        year: Format::new().set_num_format(YEAR_FORMAT),
        date: Format::new().set_num_format(DATE_FORMAT),
        plain: Format::new(),
    };
    let header = Format::new().set_bold();

    let mut workbook = Workbook::new();
    {
        let data = workbook.add_worksheet();
        let mut title = query.entity.as_str().to_string();
        title[..1].make_ascii_uppercase();
        data.set_name(title).map_err(xlsx_error)?;
        data.write_string_with_format(0, 0, local_id_header(headers), &header)
            .map_err(xlsx_error)?;
        for (index, column) in columns.iter().enumerate() {
            data.write_string_with_format(0, index as u16 + 1, clip(&column.label), &header)
                .map_err(xlsx_error)?;
        }
        for (r, row) in page.rows.iter().enumerate() {
            let r = r as u32 + 1;
            write_text(data, r, 0, &row.id)?;
            for (c, (cell, column)) in row.cells.iter().zip(&columns).enumerate() {
                write_cell(data, r, c as u16 + 1, cell, column.kind, &formats)?;
            }
        }
        data.set_freeze_panes(1, 1).map_err(xlsx_error)?;
        if !page.rows.is_empty() {
            data.autofilter(0, 0, page.rows.len() as u32, columns.len() as u16)
                .map_err(xlsx_error)?;
        }
        data.set_column_width(0, 38).map_err(xlsx_error)?;
    }
    {
        let info = workbook.add_worksheet();
        info.set_name("Filter").map_err(xlsx_error)?;
        for (r, (label, value)) in filter_sheet_lines_scoped(query, ctx, page.total, meta, scope)
            .iter()
            .enumerate()
        {
            write_text(info, r as u32, 0, label)?;
            write_text(info, r as u32, 1, value)?;
        }
        info.set_column_width(0, 26).map_err(xlsx_error)?;
        info.set_column_width(1, 70).map_err(xlsx_error)?;
    }
    let bytes = workbook.save_to_buffer().map_err(xlsx_error)?;
    Ok((bytes, page.total))
}

// ----------------------------------------------------------------------------- CSV

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CsvOptions {
    /// Field separator; `;` by default because German Excel expects it (D12).
    pub separator: u8,
    /// Decimal separator of numbers (money, user numbers): `,` by default (owner decision
    /// 2026-12-11, German locale), `.` selectable. XLSX always holds real numbers.
    pub decimal_comma: bool,
}

impl Default for CsvOptions {
    fn default() -> Self {
        CsvOptions {
            separator: b';',
            decimal_comma: true,
        }
    }
}

impl CsvOptions {
    /// Accepts `;`, `,`, tab and `|` (the separators the settings offer). With `,` as field
    /// separator the decimal separator is `.` (a decimal comma would be ambiguous); use
    /// [`CsvOptions::with_decimal_separator`] to choose it explicitly.
    pub fn with_separator(separator: char) -> Result<Self> {
        match separator {
            ';' | ',' | '\t' | '|' => Ok(CsvOptions {
                separator: separator as u8,
                decimal_comma: separator != ',',
            }),
            other => Err(Error::Other(format!(
                "unsupported CSV separator {other:?} (use ; , tab or |)"
            ))),
        }
    }
}

impl CsvOptions {
    /// Choose the decimal separator (`,` or `.`); `,` together with a `,` field separator is
    /// refused.
    pub fn with_decimal_separator(mut self, decimal: char) -> Result<Self> {
        match decimal {
            '.' => self.decimal_comma = false,
            ',' if self.separator == b',' => {
                return Err(Error::Other(
                    "decimal comma and comma field separator cannot be combined".into(),
                ))
            }
            ',' => self.decimal_comma = true,
            other => {
                return Err(Error::Other(format!(
                    "unsupported decimal separator {other:?} (use , or .)"
                )))
            }
        }
        Ok(self)
    }
}

/// Formula-injection guard: a text that a spreadsheet could read as a formula gets a leading
/// `'` so it is shown as text. Only applied to text cells, never to numbers (negative amounts
/// stay numbers).
pub fn csv_guard(text: &str) -> String {
    match text.chars().next() {
        Some('=' | '+' | '-' | '@' | '\t' | '\r') => format!("'{text}"),
        _ => text.to_string(),
    }
}

fn csv_number(number: f64, comma: bool) -> String {
    let text = number.to_string();
    if comma {
        text.replace('.', ",")
    } else {
        text
    }
}

fn csv_cell(cell: &Cell, options: &CsvOptions) -> String {
    match cell {
        Cell::Null => String::new(),
        Cell::Text(text) => csv_guard(text),
        Cell::Int(number) => number.to_string(),
        Cell::Float(number) => csv_number(*number, options.decimal_comma),
    }
}

/// UTF-8 CSV with BOM of every row matching `query`; returns the bytes and the row count.
pub fn export_csv(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
    options: &CsvOptions,
) -> Result<(Vec<u8>, u64)> {
    export_csv_with_headers(conn, query, ctx, options, &Headers::new())
}

/// [`export_csv`] with translated column headers.
pub fn export_csv_with_headers(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
    options: &CsvOptions,
    headers: &Headers,
) -> Result<(Vec<u8>, u64)> {
    export_csv_scoped(conn, query, ctx, options, headers, None)
}

/// [`export_csv_with_headers`] restricted to a [`ExportScope`] (none = every row).
pub fn export_csv_scoped(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
    options: &CsvOptions,
    headers: &Headers,
    scope: Option<&ExportScope>,
) -> Result<(Vec<u8>, u64)> {
    let Prepared { page, mut columns } = prepare(conn, query, ctx, scope)?;
    relabel(&mut columns, headers);
    let mut writer = csv::WriterBuilder::new()
        .delimiter(options.separator)
        .terminator(csv::Terminator::CRLF)
        .from_writer(vec![0xEF, 0xBB, 0xBF]);
    let csv_error =
        |error: csv::Error| Error::Other(format!("could not write the CSV file: {error}"));
    let mut header = vec![csv_guard(local_id_header(headers))];
    header.extend(columns.iter().map(|c| csv_guard(&c.label)));
    writer.write_record(&header).map_err(csv_error)?;
    for row in &page.rows {
        let mut record = vec![csv_guard(&row.id)];
        record.extend(row.cells.iter().map(|cell| csv_cell(cell, options)));
        writer.write_record(&record).map_err(csv_error)?;
    }
    let bytes = writer
        .into_inner()
        .map_err(|e| Error::Other(format!("could not write the CSV file: {e}")))?;
    Ok((bytes, page.total))
}

/// Companion `.txt` for a CSV export: what was filtered, how many rows, which snapshot.
pub fn filter_summary_text(query: &Query, ctx: &Context, rows: u64, meta: &ExportMeta) -> String {
    filter_summary_text_scoped(query, ctx, rows, meta, None)
}

/// [`filter_summary_text`] that also names the mode of a scoped export.
pub fn filter_summary_text_scoped(
    query: &Query,
    ctx: &Context,
    rows: u64,
    meta: &ExportMeta,
    scope: Option<&ExportScope>,
) -> String {
    let mut text = String::new();
    for (label, value) in filter_sheet_lines_scoped(query, ctx, rows, meta, scope) {
        if label.is_empty() && value.is_empty() {
            text.push('\n');
        } else if value.is_empty() {
            text.push_str(&format!("{label}:\n"));
        } else {
            text.push_str(&format!("{label}: {value}\n"));
        }
    }
    text
}

/// `proposals-20261211-0930-12rows.xlsx` (stamp in the configured time zone, like Python).
pub fn export_file_name(
    query: &Query,
    ctx: &Context,
    rows: u64,
    now: DateTime<Utc>,
    ext: &str,
) -> String {
    let stamp = now.with_timezone(&ctx.tz).format("%Y%m%d-%H%M");
    format!("{}-{stamp}-{rows}rows.{ext}", query.entity.as_str())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn guard_prefixes_formula_starters_only() {
        for risky in ["=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"] {
            assert!(csv_guard(risky).starts_with('\''), "{risky:?}");
        }
        for safe in ["", "abc", "00123", "1+1", "x=1", "'quoted", " =1"] {
            assert_eq!(csv_guard(safe), safe);
        }
    }

    #[test]
    fn numbers_are_never_guarded() {
        let options = CsvOptions::default();
        assert_eq!(csv_cell(&Cell::Float(-5.5), &options), "-5,5");
        assert_eq!(csv_cell(&Cell::Int(-3), &options), "-3");
        assert_eq!(csv_cell(&Cell::Text("-3".into()), &options), "'-3");
        assert_eq!(csv_cell(&Cell::Float(75000.5), &options), "75000,5");
        let point = options.with_decimal_separator('.').unwrap();
        assert_eq!(csv_cell(&Cell::Float(75000.5), &point), "75000.5");
        assert_eq!(csv_cell(&Cell::Float(-5.5), &point), "-5.5");
    }

    #[test]
    fn decimal_separator_defaults_to_comma_but_never_clashes_with_the_field_separator() {
        assert!(CsvOptions::default().decimal_comma);
        assert!(CsvOptions::with_separator('|').unwrap().decimal_comma);
        let comma_fields = CsvOptions::with_separator(',').unwrap();
        assert!(!comma_fields.decimal_comma);
        assert!(comma_fields.with_decimal_separator(',').is_err());
        assert!(CsvOptions::default().with_decimal_separator(';').is_err());
    }

    #[test]
    fn separators_are_restricted() {
        assert_eq!(CsvOptions::default().separator, b';');
        assert!(CsvOptions::with_separator('\t').is_ok());
        assert!(CsvOptions::with_separator('"').is_err());
        assert!(CsvOptions::with_separator('\n').is_err());
    }
}
