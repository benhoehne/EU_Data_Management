//! PI helpers (plan B6a): normalised autocomplete and the "PI missing" filter.
//!
//! `normalise_pi` is the twin of `portal_sync.domain.matching_norm.normalise_pi`: trim, NFKC,
//! case fold, umlaut and accent folding (`ue` = `ü`), academic titles removed, whitespace
//! collapsed, tokens sorted (so `Last, First` and `First Last` agree). It is used for comparison
//! only; the original spelling is what the app shows and stores.

use std::collections::BTreeMap;

use caseless::default_case_fold_str;
use rusqlite::Connection;
use serde::Serialize;
use unicode_normalization::char::canonical_combining_class;
use unicode_normalization::UnicodeNormalization;

use crate::changeset::EntityType;
use crate::changeset::Operation;
use crate::error::Result;
use crate::fields::{pi_field, stored_text, table_exists};
use crate::pending::{EntryState, PendingQueue};

const TITLES: &[&str] = &[
    "prof", "dr", "pd", "apl", "priv", "doz", "dipl", "ing", "habil", "rer", "nat", "med", "phd",
    "mult", "hc", "univ", "em", "mr", "ms", "mrs",
];

fn is_title(token: &str) -> bool {
    TITLES.contains(&token)
}

fn fold(text: &str) -> String {
    let normalised: String = text.nfkc().collect();
    let folded = default_case_fold_str(&normalised);
    let mut out = String::with_capacity(folded.len());
    for c in folded.chars() {
        match c {
            'ä' => out.push_str("ae"),
            'ö' => out.push_str("oe"),
            'ü' => out.push_str("ue"),
            'ß' => out.push_str("ss"),
            other => out.push(other),
        }
    }
    out.nfkd()
        .filter(|c| canonical_combining_class(*c) == 0)
        .collect()
}

/// Comparison key of a person name, or `None` if nothing is left.
pub fn normalise_pi(value: &str) -> Option<String> {
    if value.trim().is_empty() {
        return None;
    }
    let text = fold(value);
    let mut tokens: Vec<String> = Vec::new();
    for part in text.split(',') {
        let part = part.replace('.', "");
        for token in part.split(|c: char| !(c.is_alphanumeric() || c == '_' || c == '-')) {
            if !token.is_empty() && !is_title(token) {
                tokens.push(token.to_string());
            }
        }
    }
    if tokens.is_empty() {
        return None;
    }
    tokens.sort();
    Some(tokens.join(" "))
}

/// One suggestion: the most frequent original spelling of a person.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PiSuggestion {
    /// Original spelling as stored (never the normalised form).
    pub value: String,
    /// Records that carry this person (any spelling).
    pub count: u64,
    /// Other spellings of the same normalised name.
    pub variants: Vec<String>,
}

/// (spelling, record id) of every non-blank PI of the snapshot, with pending PI edits applied.
fn pi_values(
    conn: &Connection,
    entity: EntityType,
    queue: Option<&PendingQueue>,
) -> Result<BTreeMap<String, Option<String>>> {
    let mut by_record: BTreeMap<String, Option<String>> = BTreeMap::new();
    let Some(def) = pi_field(conn, entity)? else {
        return Ok(by_record);
    };
    if table_exists(conn, "entity_field_values")? {
        let mut statement = conn.prepare(
            "SELECT entity_id, value FROM entity_field_values \
             WHERE entity_type = ?1 AND field_id = ?2",
        )?;
        let kind = match entity {
            EntityType::Proposal => "proposal",
            EntityType::Project => "project",
        };
        let rows = statement.query_map([kind, def.id.as_str()], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, Option<String>>(1)?))
        })?;
        for row in rows {
            let (id, value) = row?;
            by_record.insert(id, value.filter(|v| !v.trim().is_empty()));
        }
    }
    if let Some(queue) = queue {
        for entry in queue.entries() {
            if matches!(entry.state, EntryState::Conflict(_)) {
                continue;
            }
            if let Operation::SetValue {
                entity_id,
                field_id,
                value,
                ..
            } = &entry.operation
            {
                if *field_id == def.id {
                    by_record.insert(
                        entity_id.clone(),
                        stored_text(value).filter(|v| !v.trim().is_empty()),
                    );
                }
            }
        }
    }
    Ok(by_record)
}

/// Autocomplete values for a PI input. Words of `input` are compared after `normalise_pi`-style
/// folding and match as prefixes of the words of known names; an empty input lists the most
/// frequent names. Pending (unsent) PI edits count too. Best first, at most `limit`.
pub fn pi_suggestions(
    conn: &Connection,
    entity: EntityType,
    queue: Option<&PendingQueue>,
    input: &str,
    limit: usize,
) -> Result<Vec<PiSuggestion>> {
    let wanted: Vec<String> = if input.trim().is_empty() {
        Vec::new()
    } else {
        match normalise_pi(input) {
            Some(key) => key.split(' ').map(str::to_string).collect(),
            // e.g. "Dr." alone: nothing to match yet
            None => return Ok(Vec::new()),
        }
    };
    // key -> spelling -> records
    let mut groups: BTreeMap<String, BTreeMap<String, u64>> = BTreeMap::new();
    for value in pi_values(conn, entity, queue)?.into_values().flatten() {
        let Some(key) = normalise_pi(&value) else {
            continue;
        };
        *groups.entry(key).or_default().entry(value).or_insert(0) += 1;
    }
    let mut out: Vec<(PiSuggestion, bool)> = Vec::new();
    for (key, spellings) in groups {
        let words: Vec<&str> = key.split(' ').collect();
        if !wanted
            .iter()
            .all(|w| words.iter().any(|word| word.starts_with(w.as_str())))
        {
            continue;
        }
        let count: u64 = spellings.values().sum();
        let exact = wanted.join(" ") == key;
        let mut ranked: Vec<(&String, &u64)> = spellings.iter().collect();
        // most frequent spelling first, then alphabetical (BTreeMap order is stable)
        ranked.sort_by(|a, b| b.1.cmp(a.1).then(a.0.cmp(b.0)));
        out.push((
            PiSuggestion {
                value: ranked[0].0.clone(),
                count,
                variants: ranked[1..].iter().map(|(s, _)| (*s).clone()).collect(),
            },
            exact,
        ));
    }
    out.sort_by(|a, b| {
        b.1.cmp(&a.1)
            .then(b.0.count.cmp(&a.0.count))
            .then(a.0.value.cmp(&b.0.value))
    });
    Ok(out.into_iter().take(limit).map(|(s, _)| s).collect())
}

/// Ids of the visible records of `organisation_key` without a PI ("PI missing"), counting
/// pending PI edits (a pending PI makes a record not missing, a pending clear makes it missing).
/// Same definition of blank as the query layer: NULL or only whitespace. Ordered by id.
pub fn pi_missing_ids(
    conn: &Connection,
    entity: EntityType,
    organisation_key: &str,
    queue: Option<&PendingQueue>,
) -> Result<Vec<String>> {
    let table = crate::fields::table_of(entity);
    let present = pi_values(conn, entity, queue)?;
    let mut statement = conn.prepare(&format!(
        "SELECT id FROM {table} WHERE organisation_key = ?1 AND merged_into IS NULL ORDER BY id"
    ))?;
    let rows = statement.query_map([organisation_key], |r| r.get::<_, String>(0))?;
    let mut out = Vec::new();
    for row in rows {
        let id = row?;
        if present.get(&id).is_none_or(|v| v.is_none()) {
            out.push(id);
        }
    }
    Ok(out)
}

pub fn pi_missing_count(
    conn: &Connection,
    entity: EntityType,
    organisation_key: &str,
    queue: Option<&PendingQueue>,
) -> Result<u64> {
    Ok(pi_missing_ids(conn, entity, organisation_key, queue)?.len() as u64)
}

/// The "PI missing" filter as a paged query: `run_query` with the same `query` (search, other
/// filters, sort, columns), keeping only records without a PI (pending PI edits counted) and
/// paginating the remainder. Mirrors the query layer's definition of blank, so Rust and Python
/// stay in parity (no extra query parameter exists on either side). Like an export it needs the
/// whole filtered list, so it fails with the usual "narrow the filter" error above
/// `MAX_EXPORT_ROWS`.
pub fn run_query_pi_missing(
    conn: &Connection,
    query: &crate::query::Query,
    ctx: &crate::query::Context,
    queue: Option<&PendingQueue>,
) -> Result<crate::query::Page> {
    let missing: std::collections::HashSet<String> = pi_missing_ids(
        conn,
        crate::fields::entity_type_of(ctx.entity),
        &ctx.organisation_key,
        queue,
    )?
    .into_iter()
    .collect();
    let all = crate::query::run_query(conn, query, ctx, true)?;
    let rows: Vec<crate::query::Row> = all
        .rows
        .into_iter()
        .filter(|row| missing.contains(&row.id))
        .collect();
    let total = rows.len() as u64;
    let start = (query.page as usize - 1) * query.page_size as usize;
    Ok(crate::query::Page {
        total,
        rows: rows
            .into_iter()
            .skip(start)
            .take(query.page_size as usize)
            .collect(),
        page: query.page,
        page_size: query.page_size,
        columns: all.columns,
    })
}

/// The "PI missing" group of the match view: brief records without a PI, ordered by acronym.
pub fn pi_missing_briefs(
    conn: &Connection,
    entity: EntityType,
    organisation_key: &str,
    queue: Option<&PendingQueue>,
    limit: usize,
) -> Result<Vec<crate::matches::RecordBrief>> {
    let mut out = Vec::new();
    for id in pi_missing_ids(conn, entity, organisation_key, queue)? {
        if let Some(brief) = crate::matches::record_brief(conn, entity, &id)? {
            out.push(brief);
        }
    }
    out.sort_by(|a, b| (&a.acronym, &a.id).cmp(&(&b.acronym, &b.id)));
    out.truncate(limit);
    Ok(out)
}
