//! User-field metadata and typed values (plan B6, `contracts/field_ownership.md`).
//!
//! The encoding rules are the twin of `encode_value` in `sync/src/portal_sync/ops/changesets.py`:
//! what the app accepts here, the ingest accepts too (text/user string, choice one of the
//! choices, date a real `YYYY-MM-DD`, number a finite JSON number, bool a JSON boolean).

use rusqlite::{Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::changeset::{EntityType, FieldType};
use crate::db::{parse_day_text, parse_number};
use crate::error::{Error, Result};
use crate::query::{Entity, Kind};

fn edit<T>(message: impl Into<String>) -> Result<T> {
    Err(Error::Edit(message.into()))
}

/// `proposals` / `projects` for the record table of an entity type.
pub fn table_of(entity: EntityType) -> &'static str {
    match entity {
        EntityType::Proposal => "proposals",
        EntityType::Project => "projects",
    }
}

pub fn entity_type_of(entity: Entity) -> EntityType {
    match entity {
        Entity::Proposals => EntityType::Proposal,
        Entity::Projects => EntityType::Project,
    }
}

pub fn entity_of(entity_type: EntityType) -> Entity {
    match entity_type {
        EntityType::Proposal => Entity::Proposals,
        EntityType::Project => Entity::Projects,
    }
}

pub(crate) fn entity_type_from_db(text: &str) -> Option<EntityType> {
    match text {
        "proposal" => Some(EntityType::Proposal),
        "project" => Some(EntityType::Project),
        _ => None,
    }
}

pub(crate) fn field_type_from_db(text: &str) -> Option<FieldType> {
    match text {
        "text" => Some(FieldType::Text),
        "number" => Some(FieldType::Number),
        "date" => Some(FieldType::Date),
        "bool" => Some(FieldType::Bool),
        "choice" => Some(FieldType::Choice),
        "user" => Some(FieldType::User),
        _ => None,
    }
}

/// How a user field behaves in the query layer (same mapping as `UserField::column`).
pub fn column_kind(field_type: FieldType) -> Kind {
    match field_type {
        FieldType::Number => Kind::Number,
        FieldType::Date => Kind::Day,
        FieldType::Choice | FieldType::User | FieldType::Bool => Kind::Enum,
        FieldType::Text => Kind::Text,
    }
}

/// One row of `field_definitions`, or a field defined by a pending `define_field` operation.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FieldDef {
    pub id: String,
    pub entity_type: EntityType,
    pub key: String,
    pub label: String,
    pub field_type: FieldType,
    pub is_match_key: bool,
    pub choices: Option<Vec<String>>,
    /// `user` (editable) or `portal` (reserved, read-only).
    pub owner: String,
    pub archived: bool,
    /// True while the definition only exists as a pending operation.
    #[serde(default)]
    pub pending: bool,
    /// Contract v1.3: the team that owns the field (only its members can change it); `None` =
    /// global field. Left out of the JSON for a global field, so the IPC shape of a global field
    /// is the one of older versions.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub team_key: Option<String>,
    /// Contract v1.4: the (sanitised) name of the creator of a personal field; only that user
    /// can change it. `None` = not personal; mutually exclusive with `team_key`. Left out of the
    /// JSON for a field that is not personal.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub owner_user: Option<String>,
    /// Who the field belongs to, from the point of view of the current user (see
    /// [`crate::teams::FieldScope`]). Only set where the user is known (the field catalogue);
    /// left out of the JSON for a shared field and where it is not computed.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub scope: Option<crate::teams::FieldScope>,
}

impl FieldDef {
    /// Editable in the app: a non-archived user field.
    pub fn is_editable(&self) -> bool {
        self.owner == "user" && !self.archived
    }
}

pub(crate) fn column_exists(conn: &Connection, table: &str, column: &str) -> Result<bool> {
    let mut statement = conn.prepare(&format!("PRAGMA table_info({table})"))?;
    let mut names = statement.query_map([], |row| row.get::<_, String>(1))?;
    Ok(names.any(|name| name.is_ok_and(|n| n == column)))
}

pub(crate) fn table_exists(conn: &Connection, name: &str) -> Result<bool> {
    Ok(conn.query_row(
        "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = ?1",
        [name],
        |row| row.get::<_, i64>(0),
    )? > 0)
}

fn row_to_def(row: &rusqlite::Row<'_>) -> rusqlite::Result<Option<FieldDef>> {
    let entity_type: String = row.get(1)?;
    let field_type: String = row.get(4)?;
    let choices: Option<String> = row.get(6)?;
    let archived: Option<String> = row.get(8)?;
    let (Some(entity_type), Some(field_type)) = (
        entity_type_from_db(&entity_type),
        field_type_from_db(&field_type),
    ) else {
        // a later contract minor may add values; the app ignores what it does not know
        return Ok(None);
    };
    Ok(Some(FieldDef {
        id: row.get(0)?,
        entity_type,
        key: row.get(2)?,
        label: row.get(3)?,
        field_type,
        is_match_key: row.get::<_, i64>(5)? != 0,
        choices: choices.and_then(|c| serde_json::from_str(&c).ok()),
        owner: row.get(7)?,
        archived: archived.is_some(),
        pending: false,
        team_key: row.get(9)?,
        owner_user: row.get(10)?,
        scope: None,
    }))
}

/// Explicit columns (a later minor may add more); `team_key` (v1.3) and `owner_user` (v1.4) are
/// NULL for snapshots without them.
fn field_sql(conn: &Connection) -> Result<String> {
    let optional = |column: &str| -> Result<String> {
        Ok(if column_exists(conn, "field_definitions", column)? {
            column.to_string()
        } else {
            "NULL".to_string()
        })
    };
    let (team, owner) = (optional("team_key")?, optional("owner_user")?);
    Ok(format!(
        "SELECT id, entity_type, key, label, type, is_match_key, choices_json, owner, \
         archived_at, {team}, {owner} FROM field_definitions"
    ))
}

/// All field definitions of the snapshot (archived ones too), ordered by entity type and key.
pub fn load_field_defs(conn: &Connection) -> Result<Vec<FieldDef>> {
    if !table_exists(conn, "field_definitions")? {
        return Ok(Vec::new());
    }
    let mut statement = conn.prepare(&format!("{} ORDER BY entity_type, key", field_sql(conn)?))?;
    let rows = statement.query_map([], row_to_def)?;
    let mut out = Vec::new();
    for row in rows {
        out.extend(row?);
    }
    Ok(out)
}

pub fn find_field(conn: &Connection, field_id: &str) -> Result<Option<FieldDef>> {
    if !table_exists(conn, "field_definitions")? {
        return Ok(None);
    }
    let found = conn
        .query_row(
            &format!("{} WHERE id = ?1", field_sql(conn)?),
            [field_id],
            row_to_def,
        )
        .optional()?;
    Ok(found.flatten())
}

/// The predefined match key `pi` of an entity type.
pub fn pi_field(conn: &Connection, entity: EntityType) -> Result<Option<FieldDef>> {
    Ok(load_field_defs(conn)?
        .into_iter()
        .find(|f| f.entity_type == entity && f.key == "pi" && f.owner == "user"))
}

/// A stored value with its version (`entity_field_values`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct StoredValue {
    pub value: Option<String>,
    /// 0 = no row yet.
    pub version: u64,
    pub updated_by: Option<String>,
    pub updated_at: Option<String>,
}

impl StoredValue {
    pub fn none() -> Self {
        Self {
            value: None,
            version: 0,
            updated_by: None,
            updated_at: None,
        }
    }
}

/// Stored value of one cell; absent rows give version 0.
pub fn stored_value(
    conn: &Connection,
    entity: EntityType,
    entity_id: &str,
    field_id: &str,
) -> Result<StoredValue> {
    if !table_exists(conn, "entity_field_values")? {
        return Ok(StoredValue::none());
    }
    let found = conn
        .query_row(
            "SELECT value, value_version, updated_by, updated_at FROM entity_field_values \
             WHERE entity_type = ?1 AND entity_id = ?2 AND field_id = ?3",
            [
                match entity {
                    EntityType::Proposal => "proposal",
                    EntityType::Project => "project",
                },
                entity_id,
                field_id,
            ],
            |row| {
                Ok(StoredValue {
                    value: row.get(0)?,
                    version: row.get::<_, i64>(1)? as u64,
                    updated_by: row.get(2)?,
                    updated_at: row.get(3)?,
                })
            },
        )
        .optional()?;
    Ok(found.unwrap_or_else(StoredValue::none))
}

// ------------------------------------------------------------------------------------ values

/// Stored text of a JSON number the way Python's ingest formats it (`format(Decimal(str(v)),
/// 'f')`): integers as is, integral floats below 1e16 keep `.0` (`7.0`), others shortest form.
fn number_text(n: &serde_json::Number) -> String {
    if let Some(i) = n.as_i64() {
        return i.to_string();
    }
    let f = n.as_f64().unwrap_or(0.0);
    if f.fract() == 0.0 && f.abs() < 1e16 {
        format!("{f:.1}")
    } else {
        format!("{f}")
    }
}

/// Twin of Python `encode_value`: validate a JSON value for the field type and return the text
/// the ingest stores (`None` = cleared).
pub fn encode_value(
    field_type: FieldType,
    choices: Option<&[String]>,
    value: &Value,
) -> Result<Option<String>> {
    if value.is_null() {
        return Ok(None);
    }
    match field_type {
        FieldType::Text | FieldType::User => match value.as_str() {
            Some(text) => Ok(Some(text.to_string())),
            None => edit("this field needs text"),
        },
        FieldType::Choice => match value.as_str() {
            Some(text) if choices.is_some_and(|c| c.iter().any(|x| x == text)) => {
                Ok(Some(text.to_string()))
            }
            _ => edit("value is not one of the field's choices"),
        },
        FieldType::Date => match value.as_str() {
            Some(text) if parse_day_text(text).is_some() => Ok(Some(text.to_string())),
            _ => edit("date must be a real calendar date as YYYY-MM-DD"),
        },
        FieldType::Number => match value {
            Value::Number(n) => match n.as_f64() {
                Some(f) if f.is_finite() => Ok(Some(number_text(n))),
                _ => edit("number must be finite"),
            },
            _ => edit("this field needs a number"),
        },
        FieldType::Bool => match value.as_bool() {
            Some(b) => Ok(Some(if b { "true" } else { "false" }.to_string())),
            None => edit("this field needs true or false"),
        },
    }
}

/// The text the ingest would store for an already validated JSON value (display of pending
/// values; `encode_value` is the validating twin).
pub fn stored_text(value: &Value) -> Option<String> {
    match value {
        Value::Null => None,
        Value::String(text) => Some(text.clone()),
        Value::Bool(b) => Some(if *b { "true" } else { "false" }.to_string()),
        Value::Number(n) => Some(number_text(n)),
        other => Some(other.to_string()),
    }
}

/// Typed text of an input box -> JSON value. Blank means "clear the value".
pub fn parse_input(
    field_type: FieldType,
    choices: Option<&[String]>,
    input: &str,
) -> Result<Value> {
    let text = input.trim();
    if text.is_empty() {
        return Ok(Value::Null);
    }
    let value = match field_type {
        FieldType::Text | FieldType::User | FieldType::Choice | FieldType::Date => {
            Value::String(text.to_string())
        }
        FieldType::Number => {
            let Some(number) = parse_number(text) else {
                return edit("not a number (use digits and a decimal point, e.g. 1250.5)");
            };
            let integral = text
                .bytes()
                .all(|b| b.is_ascii_digit() || b == b'-' || b == b'+');
            match text.parse::<i64>() {
                Ok(i) if integral => Value::from(i),
                _ => match serde_json::Number::from_f64(number) {
                    Some(n) => Value::Number(n),
                    None => return edit("number must be finite"),
                },
            }
        }
        FieldType::Bool => match text.to_lowercase().as_str() {
            "true" => Value::Bool(true),
            "false" => Value::Bool(false),
            _ => return edit("use true or false"),
        },
    };
    // single source of truth for what is acceptable
    encode_value(field_type, choices, &value)?;
    Ok(value)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn choices() -> Vec<String> {
        vec!["low".into(), "high".into()]
    }

    #[test]
    fn encoding_matches_the_python_ingest_rules() {
        let c = choices();
        assert_eq!(
            encode_value(FieldType::Text, None, &json!("x")).unwrap(),
            Some("x".into())
        );
        assert_eq!(
            encode_value(FieldType::Text, None, &Value::Null).unwrap(),
            None
        );
        assert!(encode_value(FieldType::Text, None, &json!(1)).is_err());
        assert!(encode_value(FieldType::Choice, Some(&c), &json!("mid")).is_err());
        assert!(encode_value(FieldType::Choice, None, &json!("low")).is_err());
        assert!(encode_value(FieldType::Choice, Some(&c), &json!("low")).is_ok());
        assert!(encode_value(FieldType::Date, None, &json!("2026-02-30")).is_err());
        assert!(encode_value(FieldType::Date, None, &json!("31.12.2025")).is_err());
        assert!(encode_value(FieldType::Date, None, &json!("2026-03-09")).is_ok());
        assert_eq!(
            encode_value(FieldType::Number, None, &json!(9)).unwrap(),
            Some("9".into())
        );
        assert_eq!(
            encode_value(FieldType::Number, None, &json!(100.5)).unwrap(),
            Some("100.5".into())
        );
        assert!(encode_value(FieldType::Number, None, &json!("9")).is_err());
        assert!(encode_value(FieldType::Number, None, &json!(true)).is_err());
        assert_eq!(
            encode_value(FieldType::Bool, None, &json!(true)).unwrap(),
            Some("true".into())
        );
        assert!(encode_value(FieldType::Bool, None, &json!("true")).is_err());
    }

    #[test]
    fn input_text_becomes_a_typed_value() {
        assert_eq!(
            parse_input(FieldType::Text, None, "  Hi ").unwrap(),
            json!("Hi")
        );
        assert_eq!(
            parse_input(FieldType::Text, None, "   ").unwrap(),
            Value::Null
        );
        assert_eq!(
            parse_input(FieldType::Number, None, "42").unwrap(),
            json!(42)
        );
        assert_eq!(
            parse_input(FieldType::Number, None, "1250.5").unwrap(),
            json!(1250.5)
        );
        assert!(parse_input(FieldType::Number, None, "12,5").is_err());
        assert!(parse_input(FieldType::Number, None, "abc").is_err());
        assert!(parse_input(FieldType::Date, None, "2026-13-01").is_err());
        assert_eq!(
            parse_input(FieldType::Bool, None, "TRUE").unwrap(),
            json!(true)
        );
        assert!(parse_input(FieldType::Bool, None, "yes").is_err());
        let c = choices();
        assert!(parse_input(FieldType::Choice, Some(&c), "mid").is_err());
        assert_eq!(
            parse_input(FieldType::Choice, Some(&c), "high").unwrap(),
            json!("high")
        );
    }
}
