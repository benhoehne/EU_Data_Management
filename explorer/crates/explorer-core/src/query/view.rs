//! The UI's view of the query layer (B5): one serialisable request, one result with rows,
//! facets and removable filter chips, collection counts and the export entry point.
//!
//! Everything here is a thin composition of `query` and `export`; filter semantics, `(blank)`
//! handling and the filter text come from there, so the screen and the export agree.

use std::path::{Component, Path, PathBuf};

use chrono::{DateTime, Utc};
use rusqlite::Connection;
use serde::{Deserialize, Serialize};

use super::{
    describe_filters, facets, run_query, table_exists, Column, Context, Entity, FacetItem, Query,
    Row, UserField,
};
use crate::error::{Error, Result};
use crate::export::{
    export_csv_scoped, export_file_name, export_xlsx_scoped, filter_summary_text_scoped,
    CsvOptions, ExportMeta, ExportScope, Headers,
};
use crate::snapshot::data_root;

/// Display time zone of all dates (plan D11).
pub const DISPLAY_TIMEZONE: &str = "Europe/Brussels";

#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
pub struct MultiFilter {
    pub key: String,
    pub values: Vec<String>,
}
#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
pub struct ContainsFilter {
    pub key: String,
    pub value: String,
}
#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
pub struct RangeFilter {
    pub key: String,
    pub min: Option<String>,
    pub max: Option<String>,
}

/// Collection, search, filters, sort, paging and visible columns of one view.
#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
#[serde(default)]
pub struct QueryRequest {
    pub entity: String,
    pub search: String,
    pub multi: Vec<MultiFilter>,
    pub contains: Vec<ContainsFilter>,
    pub ranges: Vec<RangeFilter>,
    pub sort: Option<String>,
    pub direction: Option<String>,
    pub page: Option<u32>,
    pub page_size: Option<u32>,
    pub columns: Vec<String>,
}

impl QueryRequest {
    /// The parameter pairs `Query::parse` understands (same names as the Python web UI).
    pub fn params(&self) -> Vec<(String, String)> {
        let mut out: Vec<(String, String)> = Vec::new();
        let mut push = |k: &str, v: &str| out.push((k.to_string(), v.to_string()));
        push("q", &self.search);
        if let Some(sort) = &self.sort {
            push("sort", sort);
        }
        if let Some(direction) = &self.direction {
            push("dir", direction);
        }
        if let Some(page) = self.page {
            push("page", &page.to_string());
        }
        if let Some(size) = self.page_size {
            push("page_size", &size.to_string());
        }
        if !self.columns.is_empty() {
            push("columns", &self.columns.join(","));
        }
        for filter in &self.multi {
            for value in &filter.values {
                push(&filter.key, value);
            }
        }
        for filter in &self.contains {
            push(&format!("{}_contains", filter.key), &filter.value);
        }
        for filter in &self.ranges {
            if let Some(min) = &filter.min {
                push(&format!("{}_min", filter.key), min);
            }
            if let Some(max) = &filter.max {
                push(&format!("{}_max", filter.key), max);
            }
        }
        out
    }

    pub fn entity(&self) -> Result<Entity> {
        self.entity.parse()
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct FilterChip {
    /// `q` for the search, else the column key; removing a chip clears this key.
    pub key: String,
    pub label: String,
    pub text: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Facet {
    pub key: String,
    pub items: Vec<FacetItem>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ViewResult {
    pub total: u64,
    /// Rows of the collection without any filter (merged records excluded).
    pub unfiltered_total: u64,
    pub page: u32,
    pub page_size: u32,
    pub rows: Vec<Row>,
    /// Keys of the visible columns, in the order of the cells.
    pub columns: Vec<String>,
    /// Only when asked for (first page of a new filter state).
    pub facets: Option<Vec<Facet>>,
    pub chips: Vec<FilterChip>,
    /// One line, also the first line of the export's Filter sheet: `label: value · ...`.
    pub summary: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ViewMeta {
    pub entity: Entity,
    pub columns: Vec<Column>,
    pub user_fields: Vec<UserField>,
    pub total: u64,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Counts {
    pub proposals: u64,
    pub projects: u64,
    /// Open match candidates; `None` when the snapshot has no `match_candidates` table.
    pub matches_open: Option<u64>,
}

/// The organisation of a snapshot when none is configured: the most frequent `organisation_key`.
pub fn guess_organisation_key(conn: &Connection) -> Result<Option<String>> {
    let mut statement = conn.prepare(
        "SELECT organisation_key FROM (SELECT organisation_key FROM proposals \
         UNION ALL SELECT organisation_key FROM projects) \
         WHERE organisation_key IS NOT NULL AND organisation_key <> '' \
         GROUP BY organisation_key ORDER BY count(*) DESC, organisation_key LIMIT 1",
    )?;
    let mut rows = statement.query([])?;
    Ok(match rows.next()? {
        Some(row) => Some(row.get(0)?),
        None => None,
    })
}

fn unfiltered_total(conn: &Connection, ctx: &Context) -> Result<u64> {
    let query = ctx.parse_query(&[], 1)?;
    Ok(run_query(conn, &query, ctx, false)?.total)
}

pub fn counts(conn: &Connection, organisation_key: &str) -> Result<Counts> {
    let one = |entity| -> Result<u64> {
        let ctx = Context::load(conn, entity, organisation_key, DISPLAY_TIMEZONE)?;
        unfiltered_total(conn, &ctx)
    };
    let matches_open = if table_exists(conn, "match_candidates")? {
        Some(conn.query_row(
            "SELECT count(*) FROM match_candidates WHERE status = 'open'",
            [],
            |row| row.get::<_, i64>(0),
        )? as u64)
    } else {
        None
    };
    Ok(Counts {
        proposals: one(Entity::Proposals)?,
        projects: one(Entity::Projects)?,
        matches_open,
    })
}

pub fn view_meta(conn: &Connection, entity: Entity, organisation_key: &str) -> Result<ViewMeta> {
    let ctx = Context::load(conn, entity, organisation_key, DISPLAY_TIMEZONE)?;
    Ok(ViewMeta {
        entity,
        columns: ctx.columns(),
        user_fields: ctx.user_fields.clone(),
        total: unfiltered_total(conn, &ctx)?,
    })
}

/// Chips in the order of `describe_filters` (search, multi, contains, ranges), each with the key
/// that removes it.
pub fn chips(query: &Query) -> Vec<FilterChip> {
    let lines = describe_filters(query);
    let mut keys: Vec<String> = Vec::new();
    if !query.search.is_empty() {
        keys.push("q".into());
    }
    keys.extend(query.multi.iter().map(|(k, _)| k.clone()));
    keys.extend(query.contains.iter().map(|(k, _)| k.clone()));
    keys.extend(
        query
            .ranges
            .iter()
            .filter(|(_, (low, high))| low.is_some() || high.is_some())
            .map(|(k, _)| k.clone()),
    );
    debug_assert_eq!(keys.len(), lines.len());
    keys.into_iter()
        .zip(lines)
        .map(|(key, (label, text))| FilterChip { key, label, text })
        .collect()
}

pub fn run_view(
    conn: &Connection,
    request: &QueryRequest,
    organisation_key: &str,
    with_facets: bool,
) -> Result<ViewResult> {
    let entity = request.entity()?;
    let ctx = Context::load(conn, entity, organisation_key, DISPLAY_TIMEZONE)?;
    let query = ctx.parse_query(&request.params(), 200)?;
    let page = run_query(conn, &query, &ctx, false)?;
    let chips = chips(&query);
    let unfiltered = if chips.is_empty() {
        page.total
    } else {
        unfiltered_total(conn, &ctx)?
    };
    let facets = if with_facets {
        Some(
            facets(conn, &query, &ctx)?
                .into_iter()
                .map(|(key, items)| Facet { key, items })
                .collect(),
        )
    } else {
        None
    };
    let summary = chips
        .iter()
        .map(|c| format!("{}: {}", c.label, c.text))
        .collect::<Vec<_>>()
        .join(" \u{b7} ");
    Ok(ViewResult {
        total: page.total,
        unfiltered_total: unfiltered,
        page: page.page,
        page_size: page.page_size,
        rows: page.rows,
        columns: page.columns,
        facets,
        chips,
        summary,
    })
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ExportFormat {
    Xlsx,
    Csv,
}

pub struct ExportFile {
    pub file_name: String,
    pub bytes: Vec<u8>,
    pub rows: u64,
    /// CSV only: `(file name, text)` of the companion summary.
    pub companion: Option<(String, String)>,
}

/// All rows of the filter (paging ignored), visible columns, view sort order.
pub fn build_export(
    conn: &Connection,
    request: &QueryRequest,
    organisation_key: &str,
    format: ExportFormat,
    csv: &CsvOptions,
    meta: &ExportMeta,
) -> Result<ExportFile> {
    build_export_with_headers(
        conn,
        request,
        organisation_key,
        format,
        csv,
        meta,
        &Headers::new(),
    )
}

/// [`build_export`] with column headers in another language (by column key, see [`Headers`]).
pub fn build_export_with_headers(
    conn: &Connection,
    request: &QueryRequest,
    organisation_key: &str,
    format: ExportFormat,
    csv: &CsvOptions,
    meta: &ExportMeta,
    headers: &Headers,
) -> Result<ExportFile> {
    build_export_scoped(
        conn,
        request,
        organisation_key,
        format,
        csv,
        meta,
        headers,
        None,
    )
}

/// [`build_export_with_headers`] restricted to the rows of an [`ExportScope`] (the "PI missing"
/// view); the Filter sheet / summary names its mode.
#[allow(clippy::too_many_arguments)]
pub fn build_export_scoped(
    conn: &Connection,
    request: &QueryRequest,
    organisation_key: &str,
    format: ExportFormat,
    csv: &CsvOptions,
    meta: &ExportMeta,
    headers: &Headers,
    scope: Option<&ExportScope>,
) -> Result<ExportFile> {
    let entity = request.entity()?;
    let ctx = Context::load(conn, entity, organisation_key, DISPLAY_TIMEZONE)?;
    let query = ctx.parse_query(&request.params(), 200)?;
    let now: DateTime<Utc> = meta.now;
    match format {
        ExportFormat::Xlsx => {
            let (bytes, rows) = export_xlsx_scoped(conn, &query, &ctx, meta, headers, scope)?;
            Ok(ExportFile {
                file_name: export_file_name(&query, &ctx, rows, now, "xlsx"),
                bytes,
                rows,
                companion: None,
            })
        }
        ExportFormat::Csv => {
            let (bytes, rows) = export_csv_scoped(conn, &query, &ctx, csv, headers, scope)?;
            let name = export_file_name(&query, &ctx, rows, now, "csv");
            let companion = (
                format!("{}.txt", name.trim_end_matches(".csv")),
                filter_summary_text_scoped(&query, &ctx, rows, meta, scope),
            );
            Ok(ExportFile {
                file_name: name,
                bytes,
                rows,
                companion: Some(companion),
            })
        }
    }
}

fn normal(path: &Path) -> PathBuf {
    // Lexical normalisation (no symlink resolution) for paths that may not exist yet.
    let mut out = PathBuf::new();
    for component in path.components() {
        match component {
            Component::ParentDir => {
                out.pop();
            }
            Component::CurDir => {}
            other => out.push(other.as_os_str()),
        }
    }
    out
}

fn resolved(path: &Path) -> PathBuf {
    // Canonicalise the longest existing ancestor, then append the rest.
    let path = normal(path);
    let mut rest = PathBuf::new();
    let mut base = path.clone();
    loop {
        if let Ok(real) = base.canonicalize() {
            return real.join(rest);
        }
        let Some(name) = base.file_name().map(|n| n.to_owned()) else {
            return path;
        };
        rest = Path::new(&name).join(rest);
        if !base.pop() {
            return path;
        }
    }
}

/// Rule 5: the app writes into the shared folder only through `inbox/<user>/`. An export must
/// therefore never land inside `<shared root>/EU-Data-Explorer/`.
pub fn check_export_target(target: &Path, shared_root: Option<&Path>) -> Result<()> {
    let Some(root) = shared_root else {
        return Ok(());
    };
    let data = resolved(&data_root(root));
    let target = resolved(target);
    let fold = |p: &Path| -> Vec<String> {
        p.components()
            .map(|c| {
                let s = c.as_os_str().to_string_lossy().into_owned();
                if cfg!(target_os = "linux") {
                    s
                } else {
                    s.to_lowercase()
                }
            })
            .collect()
    };
    let (d, t) = (fold(&data), fold(&target));
    if t.len() >= d.len() && t[..d.len()] == d[..] {
        return Err(Error::Other(format!(
            "Please save the export outside the shared folder ({}): the app writes there only \
             through its own inbox.",
            data.display()
        )));
    }
    Ok(())
}
