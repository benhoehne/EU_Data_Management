//! Record detail for the inspector (B5): the record's columns exactly as the table shows them,
//! partners, history, links, acronym history and user fields. A child module of `query` so the
//! inspector uses the same SQL expressions and display rules as the table (no second copy that
//! could disagree). Read-only.
//!
//! "Version history": the contract strips the portal's change history, so what exists is the
//! record version, the two import dates (both are columns) and the append-only `edit_log` of the
//! user fields plus the merge log. Missing optional tables are skipped (older snapshots).

use rusqlite::types::Value;
use rusqlite::{params_from_iter, Connection};
use serde::Serialize;

use super::{
    columns_for, display_value, inherited_source, raw_expr, table_exists, value_text, Binder, Cell,
    Context, Entity, USER_FIELD_PREFIX,
};
use crate::error::{Error, Result};
use crate::teams::{field_access, FieldScope};

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct DetailField {
    pub key: String,
    pub label: String,
    pub value: Cell,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct PartnerRow {
    pub name: Option<String>,
    pub role: Option<String>,
    pub status: Option<String>,
    pub country: Option<String>,
    pub pic: Option<String>,
    pub total_cost: Cell,
    pub requested_ec: Cell,
    /// The partner is our own organisation (PIC equals the organisation key).
    pub own: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct HistoryEntry {
    pub at: Option<String>,
    pub by: Option<String>,
    /// `edit` (user field changed), `merge`, `undo_merge`.
    pub kind: String,
    pub field: Option<String>,
    pub old: Option<String>,
    pub new: Option<String>,
    pub detail: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct LinkedRecord {
    /// `project`, `proposal`, `resubmission`, `merged_from`, `merged_into`.
    pub relation: String,
    pub entity: Entity,
    pub id: String,
    pub acronym: Option<String>,
    pub title: Option<String>,
    pub note: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct AcronymEntry {
    pub acronym: String,
    pub first_seen_at: Option<String>,
    pub last_seen_at: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct UserFieldValue {
    pub id: String,
    pub key: String,
    pub label: String,
    #[serde(rename = "type")]
    pub field_type: String,
    pub value: Option<String>,
    pub value_version: u64,
    pub updated_by: Option<String>,
    pub updated_at: Option<String>,
    /// Projects only: the project has no own value and shows the one of this (single, linked,
    /// non-merged) proposal. `value` is then the inherited value; `value_version`, `updated_*`
    /// stay those of the project's own (empty) cell, and an edit writes the project's own field.
    pub inherited_from: Option<String>,
    /// Team fields only (contract v1.3; all three are left out of the JSON for a global field):
    /// the owning team, its label and whether the current user may change the field. The last
    /// one is only known when the caller passes the user (`record_detail_as`).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub team_key: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub team_label: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub editable_by_me: Option<bool>,
    /// Contract v1.4: the creator of a personal field (left out of the JSON otherwise), and the
    /// scope of any team or personal field for the current user (needs the user, see above).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub owner_user: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub scope: Option<FieldScope>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct RecordDetail {
    pub id: String,
    pub entity: Entity,
    /// Id of the surviving record when this one was merged (returned, not followed).
    pub merged_into: Option<String>,
    pub fields: Vec<DetailField>,
    pub partners: Vec<PartnerRow>,
    pub history: Vec<HistoryEntry>,
    pub links: Vec<LinkedRecord>,
    pub acronyms: Vec<AcronymEntry>,
    pub user_fields: Vec<UserFieldValue>,
}

fn text(value: &Value) -> Option<String> {
    value_text(value)
}

/// Detail of one record of the context's organisation.
pub fn record_detail(conn: &Connection, ctx: &Context, id: &str) -> Result<RecordDetail> {
    record_detail_as(conn, ctx, id, None)
}

/// [`record_detail`] for a known user: team fields also say whether `user` may change them.
pub fn record_detail_as(
    conn: &Connection,
    ctx: &Context,
    id: &str,
    user: Option<&str>,
) -> Result<RecordDetail> {
    let entity = ctx.entity;
    let table = entity.as_str();
    let columns: Vec<_> = columns_for(entity, &ctx.user_fields)
        .into_iter()
        .filter(|c| !c.key.starts_with(USER_FIELD_PREFIX))
        .collect();

    let mut b = Binder::default();
    let mut select: Vec<String> = columns.iter().map(|c| raw_expr(c, ctx, &mut b)).collect();
    select.push("m.merged_into".to_string());
    let org = b.bind(ctx.organisation_key.clone());
    let id_ph = b.bind(id.to_string());
    let sql = format!(
        "SELECT {} FROM {table} m WHERE m.organisation_key = {org} AND m.id = {id_ph}",
        select.join(", ")
    );
    let mut statement = conn.prepare(&sql)?;
    let mut rows = statement.query(params_from_iter(b.values))?;
    let Some(row) = rows.next()? else {
        return Err(Error::Other(format!("record {id} not found")));
    };
    let mut fields = Vec::new();
    for (index, column) in columns.iter().enumerate() {
        let raw: Value = row.get(index)?;
        fields.push(DetailField {
            key: column.key.clone(),
            label: column.label.clone(),
            value: display_value(column, &raw, &ctx.tz),
        });
    }
    let merged_into: Option<String> = row.get(columns.len())?;
    drop(rows);
    drop(statement);

    Ok(RecordDetail {
        id: id.to_string(),
        entity,
        merged_into: merged_into.filter(|s| !s.is_empty()),
        fields,
        partners: partners(conn, ctx, id)?,
        history: history(conn, ctx, id)?,
        links: links(conn, ctx, id)?,
        acronyms: acronyms(conn, ctx, id)?,
        user_fields: user_fields(conn, ctx, id, user)?,
    })
}

fn partners(conn: &Connection, ctx: &Context, id: &str) -> Result<Vec<PartnerRow>> {
    let (table, fk) = ctx.entity.partner_table();
    if !table_exists(conn, table)? {
        return Ok(Vec::new());
    }
    let sql = format!(
        "SELECT name, role, partner_status, country, source_key, total_cost, \
         requested_ec_contribution FROM {table} WHERE {fk} = ?1 \
         ORDER BY CASE WHEN upper(coalesce(role, '')) = 'COORDINATOR' THEN 0 ELSE 1 END, \
         lower(coalesce(name, '')), id"
    );
    let mut statement = conn.prepare(&sql)?;
    let mut cursor = statement.query([id])?;
    let money = super::static_columns(ctx.entity)
        .into_iter()
        .find(|c| c.key == "total_cost")
        .expect("total_cost column");
    let mut out = Vec::new();
    while let Some(row) = cursor.next()? {
        let pic: Option<String> = row.get(4)?;
        let total: Value = row.get(5)?;
        let requested: Value = row.get(6)?;
        out.push(PartnerRow {
            name: row.get(0)?,
            role: row.get(1)?,
            status: row.get(2)?,
            country: row.get(3)?,
            own: pic.as_deref() == Some(ctx.organisation_key.as_str()),
            pic,
            total_cost: display_value(&money, &total, &ctx.tz),
            requested_ec: display_value(&money, &requested, &ctx.tz),
        });
    }
    Ok(out)
}

fn history(conn: &Connection, ctx: &Context, id: &str) -> Result<Vec<HistoryEntry>> {
    let mut out = Vec::new();
    if table_exists(conn, "edit_log")? {
        let mut statement = conn.prepare(
            "SELECT e.at, e.author, e.op, coalesce(d.label, e.field_id), e.old_value, e.new_value \
             FROM edit_log e LEFT JOIN field_definitions d ON d.id = e.field_id \
             WHERE e.entity_id = ?1 AND e.entity_type IN (?2, ?3) ORDER BY e.at DESC, e.id DESC LIMIT 200",
        )?;
        let mut cursor = statement.query([id, ctx.entity.singular(), ctx.entity.as_str()])?;
        while let Some(row) = cursor.next()? {
            out.push(HistoryEntry {
                at: row.get(0)?,
                by: row.get(1)?,
                kind: "edit".into(),
                field: row.get(3)?,
                old: row.get(4)?,
                new: row.get(5)?,
                detail: row.get::<_, Option<String>>(2)?,
            });
        }
    }
    if table_exists(conn, "merge_log")? {
        let mut statement = conn.prepare(
            "SELECT merged_at, merged_by, undone_at, undone_by, survivor_id, merged_id \
             FROM merge_log WHERE entity_type IN (?2, ?3) AND (survivor_id = ?1 OR merged_id = ?1) \
             ORDER BY merged_at DESC, id DESC LIMIT 100",
        )?;
        let mut cursor = statement.query([id, ctx.entity.singular(), ctx.entity.as_str()])?;
        while let Some(row) = cursor.next()? {
            let survivor: String = row.get(4)?;
            let detail = if survivor == id {
                "another record was merged into this one"
            } else {
                "this record was merged into another one"
            };
            out.push(HistoryEntry {
                at: row.get(0)?,
                by: row.get(1)?,
                kind: "merge".into(),
                field: None,
                old: None,
                new: None,
                detail: Some(detail.into()),
            });
            if let Some(undone) = row.get::<_, Option<String>>(2)? {
                out.push(HistoryEntry {
                    at: Some(undone),
                    by: row.get(3)?,
                    kind: "undo_merge".into(),
                    field: None,
                    old: None,
                    new: None,
                    detail: Some("merge undone".into()),
                });
            }
        }
    }
    out.sort_by(|a, b| b.at.cmp(&a.at));
    Ok(out)
}

/// A linked record, looked up with the same organisation rule as the list; `None` when it belongs
/// to another organisation or does not exist (the link is then not shown).
fn record_ref(
    conn: &Connection,
    ctx: &Context,
    entity: Entity,
    id: &str,
    relation: &str,
    note: Option<String>,
) -> Result<Option<LinkedRecord>> {
    let sql = format!(
        "SELECT acronym, title FROM {} WHERE id = ?1 AND organisation_key = ?2",
        entity.as_str()
    );
    let found = conn.query_row(&sql, [id, ctx.organisation_key.as_str()], |row| {
        Ok((
            row.get::<_, Option<String>>(0)?,
            row.get::<_, Option<String>>(1)?,
        ))
    });
    let (acronym, title) = match found {
        Ok(pair) => pair,
        Err(rusqlite::Error::QueryReturnedNoRows) => return Ok(None),
        Err(other) => return Err(other.into()),
    };
    Ok(Some(LinkedRecord {
        relation: relation.into(),
        entity,
        id: id.into(),
        acronym,
        title,
        note,
    }))
}

fn links(conn: &Connection, ctx: &Context, id: &str) -> Result<Vec<LinkedRecord>> {
    let mut out = Vec::new();
    let pairs = |sql: &str, ids: &mut Vec<(String, Option<String>)>| -> Result<()> {
        let mut statement = conn.prepare(sql)?;
        let mut cursor = statement.query([id])?;
        while let Some(row) = cursor.next()? {
            ids.push((row.get(0)?, row.get(1)?));
        }
        Ok(())
    };
    if table_exists(conn, "proposal_project_links")? {
        let (sql, other, relation) = match ctx.entity {
            Entity::Proposals => (
                "SELECT project_id, note FROM proposal_project_links WHERE proposal_id = ?1 ORDER BY created_at, id",
                Entity::Projects,
                "project",
            ),
            Entity::Projects => (
                "SELECT proposal_id, note FROM proposal_project_links WHERE project_id = ?1 ORDER BY created_at, id",
                Entity::Proposals,
                "proposal",
            ),
        };
        let mut ids = Vec::new();
        pairs(sql, &mut ids)?;
        for (other_id, note) in ids {
            out.extend(record_ref(conn, ctx, other, &other_id, relation, note)?);
        }
    }
    if ctx.entity == Entity::Proposals && table_exists(conn, "proposal_links")? {
        let mut ids = Vec::new();
        pairs(
            "SELECT CASE WHEN left_id = ?1 THEN right_id ELSE left_id END, note \
             FROM proposal_links WHERE left_id = ?1 OR right_id = ?1 ORDER BY created_at, id",
            &mut ids,
        )?;
        for (other_id, note) in ids {
            out.extend(record_ref(
                conn,
                ctx,
                Entity::Proposals,
                &other_id,
                "resubmission",
                note,
            )?);
        }
    }
    if table_exists(conn, "merge_log")? {
        let mut statement = conn.prepare(
            "SELECT merged_id FROM merge_log WHERE survivor_id = ?1 AND undone_at IS NULL \
             AND entity_type IN (?2, ?3) ORDER BY merged_at, id",
        )?;
        let mut cursor = statement.query([id, ctx.entity.singular(), ctx.entity.as_str()])?;
        let mut merged = Vec::new();
        while let Some(row) = cursor.next()? {
            merged.push(row.get::<_, String>(0)?);
        }
        for other_id in merged {
            out.extend(record_ref(
                conn,
                ctx,
                ctx.entity,
                &other_id,
                "merged_from",
                None,
            )?);
        }
    }
    let target: Option<String> = conn
        .query_row(
            &format!(
                "SELECT merged_into FROM {} WHERE id = ?1",
                ctx.entity.as_str()
            ),
            [id],
            |row| row.get(0),
        )
        .unwrap_or(None);
    if let Some(target) = target.filter(|t| !t.is_empty()) {
        out.extend(record_ref(
            conn,
            ctx,
            ctx.entity,
            &target,
            "merged_into",
            None,
        )?);
    }
    Ok(out)
}

fn acronyms(conn: &Connection, ctx: &Context, id: &str) -> Result<Vec<AcronymEntry>> {
    if !ctx.has_acronym_history {
        return Ok(Vec::new());
    }
    let mut statement = conn.prepare(
        "SELECT acronym, first_seen_at, last_seen_at FROM acronym_history \
         WHERE entity_type = ?1 AND entity_id = ?2 ORDER BY first_seen_at, id",
    )?;
    let mut cursor = statement.query([ctx.entity.as_str(), id])?;
    let mut out = Vec::new();
    while let Some(row) = cursor.next()? {
        out.push(AcronymEntry {
            acronym: row.get(0)?,
            first_seen_at: row.get(1)?,
            last_seen_at: row.get(2)?,
        });
    }
    Ok(out)
}

fn user_fields(
    conn: &Connection,
    ctx: &Context,
    record_id: &str,
    user: Option<&str>,
) -> Result<Vec<UserFieldValue>> {
    if !table_exists(conn, "field_definitions")? || !table_exists(conn, "entity_field_values")? {
        return Ok(Vec::new());
    }
    let teams = ctx
        .user_fields
        .iter()
        .map(|f| {
            (
                f.id.as_str(),
                (f.team_key.as_deref(), f.owner_user.as_deref()),
            )
        })
        .collect::<std::collections::HashMap<_, _>>();
    // Every non-archived field of the entity, also those without a value yet (needed by B6).
    let mut statement = conn.prepare(
        "SELECT d.id, d.key, d.label, d.type, v.value, v.value_version, v.updated_by, v.updated_at \
         FROM field_definitions d LEFT JOIN entity_field_values v \
           ON v.field_id = d.id AND v.entity_type = d.entity_type AND v.entity_id = ?2 \
         WHERE d.entity_type = ?1 AND d.archived_at IS NULL ORDER BY d.key",
    )?;
    let mut cursor = statement.query([ctx.entity.singular(), record_id])?;
    let mut out = Vec::new();
    while let Some(row) = cursor.next()? {
        let value: Value = row.get(4)?;
        let id: String = row.get(0)?;
        let mut value = text(&value).filter(|v| !v.trim().is_empty());
        let mut inherited_from = None;
        if value.is_none() && ctx.entity == Entity::Projects {
            let sql = format!(
                "SELECT {}, {}",
                inherited_source("?1", "?2", "stored.value"),
                inherited_source("?1", "?2", "link.proposal_id"),
            );
            let found: Option<(Option<String>, Option<String>)> = conn
                .query_row(&sql, [id.as_str(), record_id], |r| {
                    Ok((r.get(0)?, r.get(1)?))
                })
                .ok();
            if let Some((Some(inherited), Some(from))) = found {
                value = Some(inherited);
                inherited_from = Some(from);
            }
        }
        let (team_key, owner_user) = teams.get(id.as_str()).copied().unwrap_or((None, None));
        let access = field_access(conn, team_key, owner_user, user)?;
        out.push(UserFieldValue {
            team_key: team_key.map(str::to_string),
            team_label: access.team_label,
            editable_by_me: access.editable_by_me,
            owner_user: owner_user.map(str::to_string),
            scope: access.scope,
            id,
            key: row.get(1)?,
            label: row.get(2)?,
            field_type: row.get(3)?,
            value,
            inherited_from,
            value_version: row.get::<_, Option<i64>>(5)?.unwrap_or(0) as u64,
            updated_by: row.get(6)?,
            updated_at: row.get(7)?,
        });
    }
    Ok(out)
}
