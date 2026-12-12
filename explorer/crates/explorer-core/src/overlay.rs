//! Pending values on top of snapshot data (plan B6): list rows and record detail.
//!
//! The overlay is display only. It takes what `query::run_query` returned (unchanged, so the
//! query semantics and parity are untouched) and the queue, and returns the same rows with the
//! pending user-field values substituted and marked. Sorting, filtering and facets still work on
//! the snapshot values; a pending value only shows up in its cell.

use chrono_tz::Tz;
use rusqlite::types::Value as SqlValue;
use rusqlite::Connection;
use serde::Serialize;
use serde_json::Value;

use crate::changeset::{EntityType, Operation};
use crate::error::Result;
use crate::fields::{load_field_defs, stored_text, stored_value, table_of, FieldDef, StoredValue};
use crate::matches::resolve_record;
use crate::pending::{EntryState, PendingEntry, PendingQueue};
use crate::query::{display_value, Cell, Context, Page, USER_FIELD_PREFIX};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum MarkState {
    /// Waiting for the flush.
    Queued,
    /// Written to the shared folder, not applied by the operator yet.
    Sent,
    /// Sent, and the operator holds it for a decision because it clashed with another user's
    /// change (contract v1.5). Not a conflict of the author.
    Held,
    /// Could not be applied; see the conflicts view. The cell still shows the snapshot value.
    Conflict,
}

/// A pending change on one cell.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PendingMark {
    pub entry_id: String,
    pub state: MarkState,
    /// `Held` only: whose change the value clashed with, if the snapshot says.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub held_other: Option<String>,
    /// The pending value as stored text (`None` = pending clear).
    pub value: Option<String>,
}

fn mark_of(entry: &PendingEntry) -> Option<PendingMark> {
    let Operation::SetValue { value, .. } = &entry.operation else {
        return None;
    };
    Some(PendingMark {
        entry_id: entry.id.clone(),
        state: match entry.state {
            EntryState::Queued | EntryState::Staged { .. } => MarkState::Queued,
            EntryState::Sent { held: Some(_), .. } => MarkState::Held,
            EntryState::Sent { .. } => MarkState::Sent,
            EntryState::Conflict(_) => MarkState::Conflict,
        },
        value: stored_text(value),
        held_other: match &entry.state {
            EntryState::Sent {
                held: Some(note), ..
            } => note.other_author.clone(),
            _ => None,
        },
    })
}

/// The mark that wins for a cell: the newest live entry, else the newest conflict.
pub fn cell_mark(queue: &PendingQueue, entity_id: &str, field_id: &str) -> Option<PendingMark> {
    let entries = crate::edit::cell_entries(queue, entity_id, field_id);
    entries
        .iter()
        .rev()
        .find(|e| !matches!(e.state, EntryState::Conflict(_)))
        .or_else(|| entries.last())
        .and_then(|e| mark_of(e))
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct PendingCell {
    /// Column key, e.g. `field:notes`.
    pub column: String,
    #[serde(flatten)]
    pub mark: PendingMark,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct OverlaidRow {
    pub id: String,
    pub cells: Vec<Cell>,
    pub pending: Vec<PendingCell>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct OverlaidPage {
    pub total: u64,
    pub rows: Vec<OverlaidRow>,
    pub page: u32,
    pub page_size: u32,
    pub columns: Vec<String>,
}

/// Rows of `page` with pending user-field values overlaid and marked. Rows without pending
/// changes are returned unchanged.
pub fn overlay_page(ctx: &Context, page: &Page, queue: &PendingQueue) -> OverlaidPage {
    let columns = ctx.columns();
    let user_cols: Vec<(usize, String, String, crate::query::Column)> = page
        .columns
        .iter()
        .enumerate()
        .filter_map(|(index, key)| {
            let name = key.strip_prefix(USER_FIELD_PREFIX)?;
            let field = ctx.user_fields.iter().find(|f| f.key == name)?;
            let column = columns.iter().find(|c| &c.key == key)?.clone();
            Some((index, key.clone(), field.id.clone(), column))
        })
        .collect();
    let tz: Tz = ctx.tz;
    let rows = page
        .rows
        .iter()
        .map(|row| {
            let mut cells = row.cells.clone();
            let mut pending = Vec::new();
            for (index, key, field_id, column) in &user_cols {
                let Some(mark) = cell_mark(queue, &row.id, field_id) else {
                    continue;
                };
                if mark.state != MarkState::Conflict {
                    cells[*index] = match &mark.value {
                        Some(text) => display_value(column, &SqlValue::Text(text.clone()), &tz),
                        None => Cell::Null,
                    };
                }
                pending.push(PendingCell {
                    column: key.clone(),
                    mark,
                });
            }
            OverlaidRow {
                id: row.id.clone(),
                cells,
                pending,
            }
        })
        .collect();
    OverlaidPage {
        total: page.total,
        rows,
        page: page.page,
        page_size: page.page_size,
        columns: page.columns.clone(),
    }
}

// ----------------------------------------------------------------------------- record detail

/// One user field of a record: stored value, pending change, and what is effectively shown.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct FieldValue {
    pub field: FieldDef,
    pub value: Option<String>,
    pub version: u64,
    pub updated_by: Option<String>,
    pub updated_at: Option<String>,
    pub pending: Option<PendingMark>,
    /// The pending value if there is a live pending change, else the stored value.
    pub effective: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct RecordDetail {
    pub id: String,
    pub entity_type: EntityType,
    /// Set when the requested id was a merged record: this is its survivor.
    pub redirected_from: Option<String>,
    /// Portal columns as text, in table order (`None` = NULL). Read-only.
    pub portal: Vec<(String, Option<String>)>,
    /// User fields (non-archived, plus fields that are only defined by a pending operation).
    pub fields: Vec<FieldValue>,
}

/// Columns that are bookkeeping, not business data (`contracts/schema.md`: the app must not
/// depend on them).
const HIDDEN_COLUMNS: [&str; 3] = ["source_hash", "normalizer_version", "merged_into"];

/// Detail of one record with portal columns and user fields, pending values overlaid. An old id
/// of a merged record resolves to its survivor (`redirected_from`). `None` for an unknown id.
pub fn record_detail(
    conn: &Connection,
    entity: EntityType,
    id: &str,
    queue: Option<&PendingQueue>,
) -> Result<Option<RecordDetail>> {
    let Some(resolved) = resolve_record(conn, entity, id)? else {
        return Ok(None);
    };
    let mut statement =
        conn.prepare(&format!("SELECT * FROM {} WHERE id = ?1", table_of(entity)))?;
    let names: Vec<String> = statement.column_names().map(str::to_string).collect();
    let portal = statement.query_row([&resolved.id], |row| {
        let mut out = Vec::new();
        for (index, name) in names.iter().enumerate() {
            if HIDDEN_COLUMNS.contains(&name.as_str()) {
                continue;
            }
            let text = match row.get::<_, SqlValue>(index)? {
                SqlValue::Null | SqlValue::Blob(_) => None,
                SqlValue::Integer(i) => Some(i.to_string()),
                SqlValue::Real(r) => Some(r.to_string()),
                SqlValue::Text(t) => Some(t),
            };
            out.push((name.clone(), text));
        }
        Ok(out)
    })?;

    let mut defs: Vec<FieldDef> = load_field_defs(conn)?
        .into_iter()
        .filter(|d| d.entity_type == entity && !d.archived && d.owner == "user")
        .collect();
    if let Some(queue) = queue {
        // choices queued with add_choices are offered before the operator ingests them
        for def in &mut defs {
            crate::edit::apply_pending_choices(def, queue);
        }
        defs.extend(
            crate::edit::pending_field_defs(queue)
                .into_iter()
                .filter(|d| d.entity_type == entity),
        );
    }
    defs.sort_by(|a, b| (a.key != "pi", a.key.as_str()).cmp(&(b.key != "pi", b.key.as_str())));
    let mut fields = Vec::new();
    for def in defs {
        let stored = if def.pending {
            StoredValue::none()
        } else {
            stored_value(conn, entity, &resolved.id, &def.id)?
        };
        let pending = queue.and_then(|q| cell_mark(q, &resolved.id, &def.id));
        let effective = match &pending {
            Some(mark) if mark.state != MarkState::Conflict => mark.value.clone(),
            _ => stored.value.clone(),
        };
        fields.push(FieldValue {
            value: stored.value,
            version: stored.version,
            updated_by: stored.updated_by,
            updated_at: stored.updated_at,
            pending,
            effective,
            field: def,
        });
    }
    Ok(Some(RecordDetail {
        id: resolved.id,
        entity_type: entity,
        redirected_from: resolved.redirected_from,
        portal,
        fields,
    }))
}

/// JSON value of a pending change for display (`None` when the entry is no `set_value`).
pub fn pending_json_value(entry: &PendingEntry) -> Option<&Value> {
    match &entry.operation {
        Operation::SetValue { value, .. } => Some(value),
        _ => None,
    }
}
