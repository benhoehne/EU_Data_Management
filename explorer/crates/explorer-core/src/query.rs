//! Read-only query layer of the explorer: filters, sorting, facets, rows.
//!
//! Port of `sync/src/portal_sync/services/explore.py`; both implementations run the shared case
//! file `contracts/fixtures/query_cases.json` against the contract fixture and must give
//! identical ids, order, rows and facet counts (`tests/query_parity.rs`, `sync/tests/
//! test_query_cases.py`). Keep the two in step.
//!
//! Rules (same as in Python):
//! - Only whitelisted columns and filters exist. Unknown or malformed parameters are errors
//!   (never ignored), so a typo cannot silently widen an export.
//! - Every value is a bound parameter; user text never reaches SQL as code.
//! - Portal dates are epoch milliseconds (text); day boundaries use the configured time zone.
//! - Money is decimal text, cast to REAL only for comparing and sorting.
//! - Records merged into another one (`merged_into`) are hidden.
//! - Text search/contains is Unicode case-insensitive through the registered SQL function `ufold`
//!   (`str::to_lowercase`, see `db.rs`); SQLite's `lower()`/`LIKE` fold ASCII only. `ß` does not
//!   match `ss` (lower case, not casefold).
//! - Own organisation: the "own" partner row of a record is the partner row whose `source_key`
//!   (PIC) equals the record's own `organisation_key` (per row; no setting, no hardcoded PIC).
//!   Derived read-only columns: `own_role`, `own_total_cost`, `own_requested_ec`, `granted_ec`
//!   (project: own row; proposal: own row of the single linked project), `call_year` and the
//!   contact person `contact_email`/`contact_name`/`contact_role` (contract v1.7: own partner row
//!   of a proposal; a project takes it from ONE linked proposal, see `contact_value`).
//! - Carry-over: a project's effective user-field value is its own value, else the value of the
//!   single linked, non-merged proposal's field of the same key and type (`contracts/schema.md`).
//! - User fields of type number/date sort and filter by value (`unum`/`uday`); unparsable values
//!   are blank for sorting/filtering and shown as text.

use chrono::{DateTime, Duration, NaiveDate, NaiveDateTime, Offset, TimeZone, Utc};
use chrono_tz::Tz;
use rusqlite::types::Value;
use rusqlite::{params_from_iter, Connection};
use serde::Serialize;

use crate::db::{fold_text, parse_day_text, parse_number, register_functions};
use crate::error::{Error, Result};

// B5 (additive): record detail for the inspector and the request/response layer of the UI.
pub mod detail;
pub mod view;

pub const BLANK: &str = "(blank)";
pub const MAX_PAGE_SIZE: u32 = 500;
pub const MAX_EXPORT_ROWS: u64 = 100_000;
pub const USER_FIELD_PREFIX: &str = "field:";

fn filter_error<T>(message: impl Into<String>) -> Result<T> {
    Err(Error::Filter(message.into()))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Entity {
    Proposals,
    Projects,
}

impl Entity {
    pub fn as_str(self) -> &'static str {
        match self {
            Entity::Proposals => "proposals",
            Entity::Projects => "projects",
        }
    }
    /// Value of `entity_field_values.entity_type` (singular in the contract).
    pub fn singular(self) -> &'static str {
        match self {
            Entity::Proposals => "proposal",
            Entity::Projects => "project",
        }
    }
    fn partner_table(self) -> (&'static str, &'static str) {
        match self {
            Entity::Proposals => ("proposal_partners", "proposal_id"),
            Entity::Projects => ("project_partners", "project_id"),
        }
    }
    fn default_sort(self) -> (&'static str, Direction) {
        match self {
            Entity::Proposals => ("call_closure_date", Direction::Desc),
            Entity::Projects => ("start_date", Direction::Desc),
        }
    }
    fn has_summary(self) -> bool {
        self == Entity::Projects
    }
}

impl std::str::FromStr for Entity {
    type Err = Error;
    fn from_str(text: &str) -> Result<Self> {
        match text {
            "proposals" => Ok(Entity::Proposals),
            "projects" => Ok(Entity::Projects),
            other => filter_error(format!("Unknown entity {other:?}")),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    Text,
    Enum,
    DateMs,
    DateIso,
    Money,
    Int,
    /// Integer that is a calendar year (call year): like `Int`, but shown without a thousands
    /// separator (`2024`) and written to XLSX with the number format `0`.
    Year,
    Flag,
    /// User field of type `number`: sorted/filtered as a number, unparsable = blank.
    Number,
    /// User field of type `date` (`YYYY-MM-DD`): calendar day without time zone, unparsable = blank.
    Day,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FilterKind {
    None,
    Multi,
    Contains,
    Range,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Column {
    pub key: String,
    pub label: String,
    pub kind: Kind,
    /// Model column; for user fields the field id; `None` = derived.
    #[serde(skip)]
    pub attr: Option<String>,
    pub filter: FilterKind,
    pub default: bool,
    /// Column-chooser attribute (contract v1.3): the team of a team field, so the UI can group
    /// or hide a team's columns. `None` (and left out of the JSON) for every other column.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub team_key: Option<String>,
    /// Contract v1.4: the creator of a personal field (user-field columns only; left out of the
    /// JSON for every other column), so the UI can hide other users' personal columns.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub owner_user: Option<String>,
}

fn col(key: &str, label: &str, kind: Kind, filter: FilterKind, default: bool) -> Column {
    col_attr(key, label, kind, Some(key), filter, default)
}

fn col_attr(
    key: &str,
    label: &str,
    kind: Kind,
    attr: Option<&str>,
    filter: FilterKind,
    default: bool,
) -> Column {
    Column {
        key: key.into(),
        label: label.into(),
        kind,
        attr: attr.map(Into::into),
        filter,
        default,
        team_key: None,
        owner_user: None,
    }
}

fn common_tail(entity: Entity) -> Vec<Column> {
    use FilterKind::{Contains, Multi, Range};
    use Kind::*;
    // Contact person (contract v1.7): shown by default in the proposal list, hidden in projects.
    let contact_default = entity == Entity::Proposals;
    vec![
        col_attr(
            "own_total_cost",
            "Our total cost",
            Money,
            None,
            Range,
            false,
        ),
        col_attr(
            "own_requested_ec",
            "Requested EU contribution (own)",
            Money,
            None,
            Range,
            false,
        ),
        col_attr(
            "granted_ec",
            "Granted EU contribution (own)",
            Money,
            None,
            Range,
            true,
        ),
        col_attr("call_year", "Call year", Year, None, Range, true),
        col_attr("own_role", "Role", Enum, None, Multi, true),
        col_attr(
            "contact_email",
            "Contact e-mail",
            Text,
            None,
            Contains,
            contact_default,
        ),
        col_attr(
            "contact_name",
            "Contact name",
            Text,
            None,
            Contains,
            contact_default,
        ),
        col_attr(
            "contact_role",
            "Contact role",
            Enum,
            None,
            Multi,
            contact_default,
        ),
        // Team of the record (contract v1.8): the key (visible), its label and whether a project
        // takes it from its linked proposal (hidden by default).
        col_attr("assigned_team", "Team", Enum, None, Multi, true),
        col_attr(
            "assigned_team_label",
            "Team name",
            Text,
            None,
            FilterKind::None,
            false,
        ),
        col_attr(
            "assigned_team_inherited",
            "Team inherited",
            Flag,
            None,
            Multi,
            false,
        ),
        col_attr(
            "in_latest_import",
            "In latest import",
            Flag,
            None,
            Multi,
            true,
        ),
        col("first_imported_at", "First imported", DateIso, Range, false),
        col(
            "source_changed_at",
            "Changed (imported)",
            DateIso,
            Range,
            false,
        ),
        col("record_version", "Version", Int, FilterKind::None, false),
        col("internal_id", "Internal ID", Text, FilterKind::None, false),
    ]
}

/// The static (portal) columns of an entity, in display order.
pub fn static_columns(entity: Entity) -> Vec<Column> {
    use FilterKind::{Contains, Multi, Range};
    use Kind::*;
    let none = FilterKind::None;
    let mut columns = vec![
        col("source_number", "Number", Text, none, true),
        col("acronym", "Acronym", Text, none, true),
        col("title", "Title", Text, none, true),
        col("status_code", "Status", Enum, Multi, true),
        col("phase", "Phase", Enum, Multi, true),
        col("program_code", "Programme", Enum, Multi, true),
        col_attr(
            "program_name",
            "Programme name",
            Text,
            Some("program_code"),
            Contains,
            false,
        ),
        col("funding_scheme", "Funding scheme", Enum, Multi, true),
        col_attr(
            "funding_scheme_name",
            "Funding scheme name",
            Text,
            Some("funding_scheme"),
            Contains,
            false,
        ),
        col("call_identifier", "Call", Text, Contains, true),
        col_attr(
            "call_title",
            "Call title",
            Text,
            Some("call_identifier"),
            Contains,
            false,
        ),
        col("topic", "Topic", Text, Contains, true),
        col_attr(
            "topic_title",
            "Topic title",
            Text,
            Some("topic"),
            Contains,
            false,
        ),
    ];
    match entity {
        Entity::Proposals => columns.extend([
            col("submission_date", "Submitted", DateMs, Range, true),
            col("call_closure_date", "Call closure", DateMs, Range, true),
            col(
                "requested_ec_contribution",
                "Requested EC contribution",
                Money,
                Range,
                true,
            ),
            col("total_cost", "Total cost", Money, Range, true),
            col("duration", "Duration", Int, Range, false),
            col("number_of_partners", "Partners", Int, Range, false),
        ]),
        Entity::Projects => columns.extend([
            col("start_date", "Start", DateMs, Range, true),
            col("end_date", "End", DateMs, Range, false),
            col(
                "effective_closure_date",
                "Effective closure",
                DateMs,
                Range,
                false,
            ),
            col(
                "requested_ec_contribution",
                "Requested EC contribution",
                Money,
                Range,
                true,
            ),
            col("total_cost", "Total cost", Money, Range, true),
            col("duration", "Duration", Int, Range, false),
            col_attr("partner_rows", "Partners (listed)", Int, None, Range, true),
        ]),
    }
    columns.extend(common_tail(entity));
    columns
}

/// Classification columns store a JSON object; each column shows one part of it.
fn classification_part(key: &str) -> Option<&'static str> {
    match key {
        "program_code" | "funding_scheme" | "call_identifier" | "topic" => Some("abbreviation"),
        "program_name" | "funding_scheme_name" | "call_title" | "topic_title" => {
            Some("description")
        }
        _ => None,
    }
}

const CONTACT_KEYS: [&str; 3] = ["contact_email", "contact_name", "contact_role"];

const CLASSIFICATION_KEYS: [&str; 8] = [
    "program_code",
    "program_name",
    "funding_scheme",
    "funding_scheme_name",
    "call_identifier",
    "call_title",
    "topic",
    "topic_title",
];

/// A non-archived user field (contract `field_definitions`), shown as an extra column.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct UserField {
    pub id: String,
    pub key: String,
    pub label: String,
    #[serde(rename = "type")]
    pub field_type: String,
    /// Contract v1.3: the owning team of a team field (left out of the JSON for a global field).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub team_key: Option<String>,
    /// Contract v1.4: the creator of a personal field (left out of the JSON otherwise).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub owner_user: Option<String>,
}

impl UserField {
    pub fn column(&self) -> Column {
        // number/date: sort and range-filter by value; choice/user/bool: multi-select.
        let (kind, filter) = match self.field_type.as_str() {
            "number" => (Kind::Number, FilterKind::Range),
            "date" => (Kind::Day, FilterKind::Range),
            "choice" | "user" | "bool" => (Kind::Enum, FilterKind::Multi),
            _ => (Kind::Text, FilterKind::Contains),
        };
        Column {
            key: format!("{USER_FIELD_PREFIX}{}", self.key),
            label: self.label.clone(),
            kind,
            attr: Some(self.id.clone()),
            filter,
            default: false,
            team_key: self.team_key.clone(),
            owner_user: self.owner_user.clone(),
        }
    }
}

fn table_exists(conn: &Connection, name: &str) -> Result<bool> {
    Ok(conn.query_row(
        "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = ?1",
        [name],
        |row| row.get::<_, i64>(0),
    )? > 0)
}

/// Non-archived user fields of the entity, ordered by key (none for a snapshot without them).
pub fn load_user_fields(conn: &Connection, entity: Entity) -> Result<Vec<UserField>> {
    if !table_exists(conn, "field_definitions")? {
        return Ok(Vec::new());
    }
    // snapshots before contract v1.3 / v1.4 have no `team_key` / `owner_user`: every field is
    // global and not personal then
    let team = if crate::fields::column_exists(conn, "field_definitions", "team_key")? {
        "team_key"
    } else {
        "NULL"
    };
    let owner = if crate::fields::column_exists(conn, "field_definitions", "owner_user")? {
        "owner_user"
    } else {
        "NULL"
    };
    let mut statement = conn.prepare(&format!(
        "SELECT id, key, label, type, {team}, {owner} FROM field_definitions \
         WHERE entity_type = ?1 AND archived_at IS NULL ORDER BY key"
    ))?;
    let rows = statement.query_map([entity.singular()], |row| {
        Ok(UserField {
            id: row.get(0)?,
            key: row.get(1)?,
            label: row.get(2)?,
            field_type: row.get(3)?,
            team_key: row.get(4)?,
            owner_user: row.get(5)?,
        })
    })?;
    Ok(rows.collect::<std::result::Result<_, _>>()?)
}

/// All columns (static + user fields) in display order.
pub fn columns_for(entity: Entity, user_fields: &[UserField]) -> Vec<Column> {
    let mut columns = static_columns(entity);
    columns.extend(user_fields.iter().map(UserField::column));
    columns
}

/// Everything that is fixed for one view of one snapshot.
#[derive(Debug, Clone)]
pub struct Context {
    pub entity: Entity,
    pub organisation_key: String,
    pub tz: Tz,
    pub latest_run_id: Option<String>,
    pub latest_finished_at: Option<String>,
    pub user_fields: Vec<UserField>,
    /// Snapshots without `acronym_history` (older schema) just skip that part of the search.
    pub has_acronym_history: bool,
    /// Snapshots before contract v1.7 have no `proposal_partners.contact_*`: the contact columns
    /// are then NULL (never "no such column").
    pub has_contact_columns: bool,
    /// Snapshots before contract v1.8 have no `record_teams` (or no `teams`): every record is
    /// unassigned then.
    pub has_record_teams: bool,
}

impl Context {
    pub fn load(
        conn: &Connection,
        entity: Entity,
        organisation_key: &str,
        timezone: &str,
    ) -> Result<Context> {
        register_functions(conn)?;
        let tz: Tz = match timezone.parse() {
            Ok(tz) => tz,
            Err(_) => return filter_error(format!("Unknown timezone {timezone:?}")),
        };
        let latest = if table_exists(conn, "import_runs")? {
            conn.query_row(
                "SELECT id, finished_at FROM import_runs \
                 WHERE entity_type = ?1 AND organisation_key = ?2 AND status = 'success' \
                 ORDER BY finished_at DESC LIMIT 1",
                [entity.as_str(), organisation_key],
                |row| Ok((row.get::<_, String>(0)?, row.get::<_, Option<String>>(1)?)),
            )
            .map(Some)
            .or_else(|error| match error {
                rusqlite::Error::QueryReturnedNoRows => Ok(None),
                other => Err(other),
            })?
        } else {
            None
        };
        Ok(Context {
            entity,
            organisation_key: organisation_key.to_string(),
            tz,
            latest_run_id: latest.as_ref().map(|(id, _)| id.clone()),
            latest_finished_at: latest.and_then(|(_, finished)| finished),
            user_fields: load_user_fields(conn, entity)?,
            has_acronym_history: table_exists(conn, "acronym_history")?,
            has_contact_columns: crate::fields::column_exists(
                conn,
                "proposal_partners",
                "contact_email",
            )?,
            has_record_teams: table_exists(conn, "record_teams")? && table_exists(conn, "teams")?,
        })
    }

    pub fn columns(&self) -> Vec<Column> {
        columns_for(self.entity, &self.user_fields)
    }

    pub fn parse_query(
        &self,
        params: &[(String, String)],
        default_page_size: u32,
    ) -> Result<Query> {
        Query::parse(self.entity, params, default_page_size, &self.user_fields)
    }
}

// ----------------------------------------------------------------------------- SQL building

/// Collects bound parameters; `bind` returns the numbered placeholder to put into the SQL.
#[derive(Default)]
struct Binder {
    values: Vec<Value>,
}

impl Binder {
    fn bind(&mut self, value: impl Into<Value>) -> String {
        self.values.push(value.into());
        format!("?{}", self.values.len())
    }
}

/// `LIKE` pattern value for a "contains" test with `/` as escape character (like SQLAlchemy's
/// `autoescape=True`): `/`, `%` and `_` are literal.
fn like_value(needle: &str) -> String {
    let mut out = String::with_capacity(needle.len());
    for c in needle.chars() {
        if matches!(c, '/' | '%' | '_') {
            out.push('/');
        }
        out.push(c);
    }
    out
}

fn contains_sql(b: &mut Binder, expr: &str, needle: &str) -> String {
    let placeholder = b.bind(like_value(needle));
    format!("{expr} LIKE '%' || {placeholder} || '%' ESCAPE '/'")
}

fn own_partner_value(ctx: &Context, b: &mut Binder, column: &str) -> String {
    let (table, fk) = ctx.entity.partner_table();
    let org = b.bind(ctx.organisation_key.clone());
    format!(
        "(SELECT p.{column} FROM {table} p WHERE p.{fk} = m.id AND p.source_key = {org} \
         ORDER BY p.id LIMIT 1)"
    )
}

/// Contact person column (`contact_email`/`contact_name`/`contact_role`, contract v1.7).
///
/// Proposal: the own partner row (smallest partner id, as for `own_role`). Project: the same value
/// of the own partner row of ONE linked proposal, chosen deterministically: only proposals that
/// are not merged (a merge re-points the links to the survivor, so a link to an absorbed proposal
/// is ignored), the latest `submission_date` first (NULL last), then the lowest proposal id. The
/// proposal is chosen first: without an own row or contact the result is NULL (no fallback).
/// Identical to `_contact_value` in `services/explore.py`.
fn contact_value(ctx: &Context, b: &mut Binder, column: &str) -> String {
    if !ctx.has_contact_columns {
        return "NULL".into();
    }
    if ctx.entity == Entity::Proposals {
        return own_partner_value(ctx, b, column);
    }
    let org = b.bind(ctx.organisation_key.clone());
    format!(
        "(SELECT pp.{column} FROM proposal_partners pp WHERE pp.source_key = {org} AND \
         pp.proposal_id = (SELECT l.proposal_id FROM proposal_project_links l \
         JOIN proposals pr ON pr.id = l.proposal_id \
         WHERE l.project_id = m.id AND pr.merged_into IS NULL \
         ORDER BY CAST(pr.submission_date AS INTEGER) DESC, pr.id LIMIT 1) \
         ORDER BY pp.id LIMIT 1)"
    )
}

/// Own team of a record if the row names an existing team (an unknown key = not assigned).
fn own_known_team(entity_type: &str, id_expr: &str) -> String {
    format!(
        "(SELECT rt.team_key FROM record_teams rt WHERE rt.entity_type = '{entity_type}' \
         AND rt.entity_id = {id_expr} AND rt.team_key IN (SELECT t.key FROM teams t) LIMIT 1)"
    )
}

/// `(effective team key, inherited 'yes'/'no')` of the record (contract v1.8): the own team, else
/// for a project the own team of ONE linked proposal (not merged, latest `submission_date`, lowest
/// id: the rule of `contact_value`). Identical to `_assigned_team` in `services/explore.py`.
fn assigned_team(ctx: &Context) -> (String, String) {
    if !ctx.has_record_teams {
        return ("NULL".into(), "'no'".into());
    }
    if ctx.entity == Entity::Proposals {
        return (own_known_team("proposal", "m.id"), "'no'".into());
    }
    let own = own_known_team("project", "m.id");
    let chosen = "(SELECT l.proposal_id FROM proposal_project_links l \
         JOIN proposals pr ON pr.id = l.proposal_id \
         WHERE l.project_id = m.id AND pr.merged_into IS NULL \
         ORDER BY CAST(pr.submission_date AS INTEGER) DESC, pr.id LIMIT 1)";
    let inherited = own_known_team("proposal", chosen);
    (
        format!("coalesce({own}, {inherited})"),
        format!("CASE WHEN {own} IS NULL AND {inherited} IS NOT NULL THEN 'yes' ELSE 'no' END"),
    )
}

/// Requested EC contribution of the own partner row of the project: the project itself, or for a
/// proposal the single linked project (several or no links: NULL).
fn granted_ec(ctx: &Context, b: &mut Binder) -> String {
    if ctx.entity == Entity::Projects {
        return own_partner_value(ctx, b, "requested_ec_contribution");
    }
    let org = b.bind(ctx.organisation_key.clone());
    format!(
        "(SELECT p.requested_ec_contribution FROM proposal_project_links l \
         JOIN project_partners p ON p.project_id = l.project_id AND p.source_key = {org} \
         WHERE l.proposal_id = m.id \
         AND (SELECT count(*) FROM proposal_project_links l2 WHERE l2.proposal_id = m.id) = 1 \
         ORDER BY p.id LIMIT 1)"
    )
}

/// Scalar subquery selecting `what` (`stored.value` or `link.proposal_id`) of the proposal value a
/// project inherits for its user field `field_ph` (a bound field id of the project). Applies only
/// when the project has exactly one link, that proposal is not merged and has a non-archived field
/// with the same key and type holding a non-blank value (carry-over rule, `contracts/schema.md`).
/// The project row is `m` (list) or given by `project_ref` (detail).
pub(crate) fn inherited_source(field_ph: &str, project_ref: &str, what: &str) -> String {
    format!(
        "(SELECT {what} FROM proposal_project_links link \
         JOIN proposals pr ON pr.id = link.proposal_id \
         JOIN field_definitions pd ON pd.id = {field_ph} \
         JOIN field_definitions fd ON fd.entity_type = 'proposal' AND fd.key = pd.key \
           AND fd.type = pd.type AND fd.archived_at IS NULL \
         JOIN entity_field_values stored ON stored.entity_type = 'proposal' \
           AND stored.entity_id = link.proposal_id AND stored.field_id = fd.id \
         WHERE link.project_id = {project_ref} AND pr.merged_into IS NULL \
           AND nullif(trim(stored.value), '') IS NOT NULL \
           AND (SELECT count(*) FROM proposal_project_links l2 WHERE l2.project_id = {project_ref}) = 1 \
         ORDER BY link.id LIMIT 1)"
    )
}

/// SQL twin of `domain.classification.classification_parts` for one part.
fn classification_expr(attr: &str, part: &str) -> String {
    let path = format!("'$.{part}'");
    let fallback = if part == "abbreviation" { attr } else { "NULL" };
    let scalar = format!("json_type({attr}, {path}) IN ('text', 'integer', 'real')");
    let extracted = format!("CASE WHEN {scalar} THEN json_extract({attr}, {path}) ELSE NULL END");
    let as_object =
        format!("CASE WHEN json_type({attr}) = 'object' THEN {extracted} ELSE {fallback} END");
    let inner = format!("CASE WHEN json_valid({attr}) = 1 THEN {as_object} ELSE {fallback} END");
    format!("nullif(trim({inner}), '')")
}

/// Display-level SQL expression (text stays text, numbers stay raw text).
fn raw_expr(column: &Column, ctx: &Context, b: &mut Binder) -> String {
    let key = column.key.as_str();
    match key {
        "own_role" => {
            // Portal roles are upper case (COORDINATOR); show and filter them as "Coordinator".
            let role = own_partner_value(ctx, b, "role");
            return format!("upper(substr({role}, 1, 1)) || lower(substr({role}, 2))");
        }
        "own_total_cost" => return own_partner_value(ctx, b, "total_cost"),
        "own_requested_ec" => return own_partner_value(ctx, b, "requested_ec_contribution"),
        "granted_ec" => return granted_ec(ctx, b),
        "contact_email" | "contact_name" | "contact_role" => {
            return format!("nullif(trim({}), '')", contact_value(ctx, b, key));
        }
        "assigned_team" => return assigned_team(ctx).0,
        "assigned_team_inherited" => return assigned_team(ctx).1,
        "assigned_team_label" => {
            if !ctx.has_record_teams {
                return "NULL".into();
            }
            return format!(
                "(SELECT t.label FROM teams t WHERE t.key = {} LIMIT 1)",
                assigned_team(ctx).0
            );
        }
        "call_year" => {
            return format!(
                "callyear({})",
                classification_expr("m.call_identifier", "abbreviation")
            );
        }
        "partner_rows" => {
            let (table, fk) = ctx.entity.partner_table();
            return format!("(SELECT count(*) FROM {table} p WHERE p.{fk} = m.id)");
        }
        "in_latest_import" => {
            let Some(run) = &ctx.latest_run_id else {
                return "'unknown'".into();
            };
            let run = b.bind(run.clone());
            let entity = b.bind(ctx.entity.as_str().to_string());
            return format!(
                "CASE WHEN EXISTS (SELECT rp.id FROM record_presence rp WHERE rp.run_id = {run} \
                 AND rp.entity_type = {entity} AND rp.entity_id = m.id AND rp.seen = 1) \
                 THEN 'yes' ELSE 'no' END"
            );
        }
        _ => {}
    }
    if key.starts_with(USER_FIELD_PREFIX) {
        let entity = b.bind(ctx.entity.singular().to_string());
        let field = b.bind(column.attr.clone().unwrap_or_default());
        let own = format!(
            "nullif(trim((SELECT v.value FROM entity_field_values v WHERE v.entity_type = {entity} \
             AND v.entity_id = m.id AND v.field_id = {field} LIMIT 1)), '')"
        );
        if ctx.entity == Entity::Projects {
            // effective value: own, else carried over from the single linked proposal
            let inherited = inherited_source(&field, "m.id", "stored.value");
            return format!("nullif(trim(coalesce({own}, {inherited})), '')");
        }
        return own;
    }
    let attr = format!("m.{}", column.attr.as_deref().unwrap_or(key));
    if let Some(part) = classification_part(key) {
        return classification_expr(&attr, part);
    }
    match column.kind {
        Kind::Text | Kind::Enum => format!("nullif(trim({attr}), '')"),
        _ => attr,
    }
}

fn sort_expr(column: &Column, ctx: &Context, b: &mut Binder) -> String {
    let base = raw_expr(column, ctx, b);
    match column.kind {
        Kind::DateMs | Kind::Int | Kind::Year => format!("CAST({base} AS INTEGER)"),
        Kind::Money => format!("CAST({base} AS REAL)"),
        Kind::Number => format!("unum({base})"),
        Kind::Day => format!("uday({base})"),
        Kind::Text | Kind::Enum | Kind::Flag => format!("lower({base})"),
        Kind::DateIso => base,
    }
}

fn filter_expr(column: &Column, ctx: &Context, b: &mut Binder) -> String {
    let base = raw_expr(column, ctx, b);
    match column.kind {
        Kind::DateMs | Kind::Int | Kind::Year => format!("CAST({base} AS INTEGER)"),
        Kind::Money => format!("CAST({base} AS REAL)"),
        Kind::Number => format!("unum({base})"),
        Kind::Day => format!("uday({base})"),
        _ => base,
    }
}

// ----------------------------------------------------------------------------- parsing

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Direction {
    Asc,
    Desc,
}

impl Direction {
    pub fn as_str(self) -> &'static str {
        match self {
            Direction::Asc => "asc",
            Direction::Desc => "desc",
        }
    }
}

/// Optional lower and upper bound (as typed by the user) of a range filter.
pub type RangeBounds = (Option<String>, Option<String>);

#[derive(Debug, Clone, PartialEq)]
pub struct Query {
    pub entity: Entity,
    pub search: String,
    /// Insertion-ordered like the Python dicts (the order shows in the Filter sheet).
    pub multi: Vec<(String, Vec<String>)>,
    pub contains: Vec<(String, String)>,
    pub ranges: Vec<(String, RangeBounds)>,
    pub sort: String,
    pub direction: Direction,
    pub page: u32,
    pub page_size: u32,
    pub columns: Vec<String>,
    pub user_fields: Vec<UserField>,
}

fn parse_int(name: &str, raw: &str, low: i64, high: i64) -> Result<i64> {
    let Ok(value) = raw.parse::<i64>() else {
        return filter_error(format!("{name} must be an integer"));
    };
    if !(low..=high).contains(&value) {
        return filter_error(format!("{name} must be between {low} and {high}"));
    }
    Ok(value)
}

fn truncate_chars(value: &str, limit: usize) -> String {
    value.chars().take(limit).collect()
}

impl Query {
    pub fn parse(
        entity: Entity,
        params: &[(String, String)],
        default_page_size: u32,
        user_fields: &[UserField],
    ) -> Result<Query> {
        let all = columns_for(entity, user_fields);
        let find = |key: &str| all.iter().find(|c| c.key == key);
        let (sort, direction) = entity.default_sort();
        let mut query = Query {
            entity,
            search: String::new(),
            multi: Vec::new(),
            contains: Vec::new(),
            ranges: Vec::new(),
            sort: sort.to_string(),
            direction,
            page: 1,
            page_size: default_page_size,
            columns: all
                .iter()
                .filter(|c| c.default)
                .map(|c| c.key.clone())
                .collect(),
            user_fields: user_fields.to_vec(),
        };
        for (key, raw) in params {
            let value = raw.trim();
            let key = key.as_str();
            if key == "q" {
                query.search = truncate_chars(value, 200);
            } else if key == "sort" {
                if find(value).is_none() {
                    return filter_error(format!("Unknown sort column {value:?}"));
                }
                query.sort = value.to_string();
            } else if key == "dir" {
                query.direction = match value {
                    "asc" => Direction::Asc,
                    "desc" => Direction::Desc,
                    _ => return filter_error("dir must be asc or desc"),
                };
            } else if key == "page" {
                query.page = parse_int("page", value, 1, 1_000_000)? as u32;
            } else if key == "page_size" {
                query.page_size = parse_int("page_size", value, 1, MAX_PAGE_SIZE as i64)? as u32;
            } else if key == "columns" {
                let requested: Vec<&str> = value.split(',').filter(|s| !s.is_empty()).collect();
                let unknown: Vec<&str> = requested
                    .iter()
                    .copied()
                    .filter(|item| find(item).is_none())
                    .collect();
                if !unknown.is_empty() || requested.is_empty() {
                    let shown = if unknown.is_empty() {
                        "(none)".to_string()
                    } else {
                        unknown.join(", ")
                    };
                    return filter_error(format!("Unknown or empty columns: {shown}"));
                }
                let mut unique: Vec<String> = Vec::new();
                for item in requested {
                    if !unique.iter().any(|u| u == item) {
                        unique.push(item.to_string());
                    }
                }
                query.columns = unique;
            } else if let Some(base) = key.strip_suffix("_contains").and_then(find) {
                if base.filter != FilterKind::Contains {
                    return filter_error(format!(
                        "Column {:?} does not support a contains filter",
                        base.key
                    ));
                }
                if !value.is_empty() {
                    let text = truncate_chars(value, 200);
                    match query.contains.iter_mut().find(|(k, _)| *k == base.key) {
                        Some(entry) => entry.1 = text,
                        None => query.contains.push((base.key.clone(), text)),
                    }
                }
            } else if let Some((base, is_min)) = key
                .strip_suffix("_min")
                .map(|b| (b, true))
                .or_else(|| key.strip_suffix("_max").map(|b| (b, false)))
                .and_then(|(b, is_min)| find(b).map(|c| (c, is_min)))
            {
                if base.filter != FilterKind::Range {
                    return filter_error(format!(
                        "Column {:?} does not support a range filter",
                        base.key
                    ));
                }
                if !query.ranges.iter().any(|(k, _)| *k == base.key) {
                    query.ranges.push((base.key.clone(), (None, None)));
                }
                let index = query
                    .ranges
                    .iter()
                    .position(|(k, _)| *k == base.key)
                    .expect("inserted above");
                if !value.is_empty() {
                    let bounds = &mut query.ranges[index].1;
                    if is_min {
                        bounds.0 = Some(value.to_string());
                    } else {
                        bounds.1 = Some(value.to_string());
                    }
                }
            } else if let Some(column) = find(key) {
                if column.filter != FilterKind::Multi {
                    return filter_error(format!("Column {key:?} cannot be filtered this way"));
                }
                if !value.is_empty() {
                    match query.multi.iter_mut().find(|(k, _)| k == key) {
                        Some(entry) => entry.1.push(value.to_string()),
                        None => query.multi.push((key.to_string(), vec![value.to_string()])),
                    }
                }
            } else {
                return filter_error(format!("Unknown parameter {key:?}"));
            }
        }
        Ok(query)
    }
}

// ----------------------------------------------------------------------------- filtering

fn parse_day(name: &str, raw: &str) -> Result<NaiveDate> {
    match parse_day_text(raw) {
        Some(day) => Ok(day),
        None => filter_error(format!(
            "{name}: expected a date as YYYY-MM-DD, got {raw:?}"
        )),
    }
}

/// Local midnight of `day` as a UTC instant. An ambiguous midnight takes the first occurrence
/// and a nonexistent one the offset from before the gap (Python `zoneinfo`, `fold=0`).
fn day_start_utc(day: NaiveDate, tz: &Tz) -> DateTime<Utc> {
    let midnight = day.and_hms_opt(0, 0, 0).expect("valid time");
    match tz.from_local_datetime(&midnight).earliest() {
        Some(local) => local.with_timezone(&Utc),
        None => {
            let before = tz
                .from_local_datetime(&(midnight - Duration::hours(3)))
                .earliest()
                .map(|t| t.offset().fix().local_minus_utc())
                .unwrap_or(0);
            DateTime::from_naive_utc_and_offset(midnight - Duration::seconds(before as i64), Utc)
        }
    }
}

fn day_start_ms(day: NaiveDate, tz: &Tz) -> i64 {
    day_start_utc(day, tz).timestamp_millis()
}

fn day_start_utc_iso(day: NaiveDate, tz: &Tz) -> String {
    day_start_utc(day, tz)
        .format("%Y-%m-%dT%H:%M:%S")
        .to_string()
}

fn next_day(day: NaiveDate) -> NaiveDate {
    day + Duration::days(1)
}

fn range_clauses(
    column: &Column,
    ctx: &Context,
    low: Option<&str>,
    high: Option<&str>,
    b: &mut Binder,
) -> Result<Vec<String>> {
    let mut clauses = Vec::new();
    let low = low.filter(|s| !s.is_empty());
    let high = high.filter(|s| !s.is_empty());
    match column.kind {
        Kind::DateMs => {
            let expr = filter_expr(column, ctx, b);
            if let Some(low) = low {
                let ms = day_start_ms(parse_day(&column.key, low)?, &ctx.tz);
                clauses.push(format!("{expr} >= {}", b.bind(ms)));
            }
            if let Some(high) = high {
                let ms = day_start_ms(next_day(parse_day(&column.key, high)?), &ctx.tz);
                clauses.push(format!("{expr} < {}", b.bind(ms)));
            }
        }
        Kind::DateIso => {
            let expr = format!("substr({}, 1, 19)", raw_expr(column, ctx, b));
            if let Some(low) = low {
                let text = day_start_utc_iso(parse_day(&column.key, low)?, &ctx.tz);
                clauses.push(format!("{expr} >= {}", b.bind(text)));
            }
            if let Some(high) = high {
                let text = day_start_utc_iso(next_day(parse_day(&column.key, high)?), &ctx.tz);
                clauses.push(format!("{expr} < {}", b.bind(text)));
            }
        }
        Kind::Money => {
            let expr = filter_expr(column, ctx, b);
            for (raw, op) in [(low, ">="), (high, "<=")] {
                let Some(raw) = raw else { continue };
                let number = match raw.trim().parse::<f64>() {
                    Ok(n) if n.is_finite() => n,
                    _ => return filter_error(format!("{}: not a number: {raw:?}", column.key)),
                };
                clauses.push(format!("{expr} {op} {}", b.bind(number)));
            }
        }
        Kind::Day => {
            // user date field: plain calendar day, no time zone, inclusive bounds
            let expr = filter_expr(column, ctx, b);
            for (raw, op) in [(low, ">="), (high, "<=")] {
                let Some(raw) = raw else { continue };
                let day = parse_day(&column.key, raw)?.format("%Y-%m-%d").to_string();
                clauses.push(format!("{expr} {op} {}", b.bind(day)));
            }
        }
        Kind::Number => {
            let expr = filter_expr(column, ctx, b);
            for (raw, op) in [(low, ">="), (high, "<=")] {
                let Some(raw) = raw else { continue };
                let Some(number) = parse_number(raw) else {
                    return filter_error(format!("{}: not a number: {raw:?}", column.key));
                };
                clauses.push(format!("{expr} {op} {}", b.bind(number)));
            }
        }
        _ => {
            let expr = filter_expr(column, ctx, b);
            for (raw, op) in [(low, ">="), (high, "<=")] {
                let Some(raw) = raw else { continue };
                let Ok(number) = raw.parse::<i64>() else {
                    return filter_error(format!("{}: not an integer: {raw:?}", column.key));
                };
                clauses.push(format!("{expr} {op} {}", b.bind(number)));
            }
        }
    }
    Ok(clauses)
}

fn search_clause(ctx: &Context, term: &str, b: &mut Binder) -> String {
    let needle = fold_text(term);
    let mut parts: Vec<String> = Vec::new();
    let mut attrs = vec![
        "acronym",
        "title",
        "source_number",
        "business_identifier",
        "internal_id",
    ];
    if ctx.entity.has_summary() {
        attrs.push("summary");
    }
    for attr in attrs {
        parts.push(contains_sql(b, &format!("ufold(m.{attr})"), &needle));
    }
    let statics = static_columns(ctx.entity);
    for key in CLASSIFICATION_KEYS {
        let column = statics.iter().find(|c| c.key == key).expect("column");
        let expr = raw_expr(column, ctx, b);
        parts.push(contains_sql(b, &format!("ufold({expr})"), &needle));
    }
    for key in CONTACT_KEYS {
        let column = statics.iter().find(|c| c.key == key).expect("column");
        let expr = raw_expr(column, ctx, b);
        parts.push(contains_sql(b, &format!("ufold({expr})"), &needle));
    }
    // User-field values (non-archived fields only).
    let entity = b.bind(ctx.entity.singular().to_string());
    let like = contains_sql(b, "ufold(v.value)", &needle);
    parts.push(format!(
        "EXISTS (SELECT v.field_id FROM entity_field_values v JOIN field_definitions d \
         ON d.id = v.field_id WHERE v.entity_type = {entity} AND v.entity_id = m.id \
         AND d.archived_at IS NULL AND {like})"
    ));
    // Earlier acronyms of the record (`acronym_history.entity_type` is the plural name).
    if ctx.has_acronym_history {
        let entity = b.bind(ctx.entity.as_str().to_string());
        let like = contains_sql(b, "ufold(h.acronym)", &needle);
        parts.push(format!(
            "EXISTS (SELECT h.id FROM acronym_history h WHERE h.entity_type = {entity} \
             AND h.entity_id = m.id AND {like})"
        ));
    }
    let (table, fk) = ctx.entity.partner_table();
    let name_like = contains_sql(b, "ufold(p.name)", &needle);
    let key_eq = b.bind(term.to_string());
    parts.push(format!(
        "EXISTS (SELECT p.id FROM {table} p WHERE p.{fk} = m.id AND ({name_like} OR p.source_key = {key_eq}))"
    ));
    format!("({})", parts.join(" OR "))
}

fn build_where(
    query: &Query,
    ctx: &Context,
    skip_multi: Option<&str>,
    b: &mut Binder,
) -> Result<Vec<String>> {
    let columns = columns_for(query.entity, &query.user_fields);
    let by_key = |key: &str| {
        columns
            .iter()
            .find(|c| c.key == key)
            .expect("parsed column")
    };
    let org = b.bind(ctx.organisation_key.clone());
    // Records merged into another one are hidden (contract schema.md).
    let mut clauses = vec![
        format!("m.organisation_key = {org}"),
        "m.merged_into IS NULL".to_string(),
    ];
    if !query.search.is_empty() {
        clauses.push(search_clause(ctx, &query.search, b));
    }
    for (key, values) in &query.multi {
        if Some(key.as_str()) == skip_multi {
            continue;
        }
        let expr = raw_expr(by_key(key), ctx, b);
        let concrete: Vec<&String> = values.iter().filter(|v| *v != BLANK).collect();
        let mut options = Vec::new();
        if !concrete.is_empty() {
            let marks: Vec<String> = concrete.iter().map(|v| b.bind((*v).clone())).collect();
            options.push(format!("{expr} IN ({})", marks.join(", ")));
        }
        if values.iter().any(|v| v == BLANK) {
            options.push(format!("{expr} IS NULL"));
        }
        clauses.push(format!("({})", options.join(" OR ")));
    }
    for (key, text) in &query.contains {
        let expr = raw_expr(by_key(key), ctx, b);
        clauses.push(contains_sql(b, &format!("ufold({expr})"), &fold_text(text)));
    }
    for (key, (low, high)) in &query.ranges {
        clauses.extend(range_clauses(
            by_key(key),
            ctx,
            low.as_deref(),
            high.as_deref(),
            b,
        )?);
    }
    Ok(clauses)
}

// ----------------------------------------------------------------------------- execution

/// A typed display value: dates as local text, money/int as numbers, the rest as text.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(untagged)]
pub enum Cell {
    Null,
    Text(String),
    Int(i64),
    Float(f64),
}

impl Cell {
    pub fn is_null(&self) -> bool {
        matches!(self, Cell::Null)
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Row {
    pub id: String,
    pub cells: Vec<Cell>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Page {
    pub total: u64,
    pub rows: Vec<Row>,
    pub page: u32,
    pub page_size: u32,
    pub columns: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct FacetItem {
    pub value: String,
    pub count: u64,
}

fn value_text(value: &Value) -> Option<String> {
    match value {
        Value::Null => None,
        Value::Integer(i) => Some(i.to_string()),
        Value::Real(r) => Some(r.to_string()),
        Value::Text(s) => Some(s.clone()),
        Value::Blob(_) => None,
    }
}

fn ms_to_local(raw: &str, tz: &Tz) -> String {
    match raw
        .trim()
        .parse::<i64>()
        .ok()
        .and_then(DateTime::<Utc>::from_timestamp_millis)
    {
        Some(moment) => moment.with_timezone(tz).format("%Y-%m-%d").to_string(),
        None => raw.to_string(),
    }
}

fn parse_iso(raw: &str) -> Option<DateTime<Utc>> {
    let text = raw.trim();
    if let Ok(moment) = DateTime::parse_from_rfc3339(text) {
        return Some(moment.with_timezone(&Utc));
    }
    let spaced = text.replacen(' ', "T", 1);
    for candidate in [text, spaced.as_str()] {
        if let Ok(moment) = DateTime::parse_from_rfc3339(candidate) {
            return Some(moment.with_timezone(&Utc));
        }
        if let Ok(moment) = DateTime::parse_from_str(candidate, "%Y-%m-%dT%H:%M:%S%.f%z") {
            return Some(moment.with_timezone(&Utc));
        }
        // Naive values are read as UTC (the importer always writes an offset).
        for format in ["%Y-%m-%dT%H:%M:%S%.f", "%Y-%m-%dT%H:%M"] {
            if let Ok(naive) = NaiveDateTime::parse_from_str(candidate, format) {
                return Some(naive.and_utc());
            }
        }
    }
    NaiveDate::parse_from_str(text, "%Y-%m-%d")
        .ok()
        .map(|d| d.and_hms_opt(0, 0, 0).expect("valid time").and_utc())
}

pub(crate) fn iso_to_local(raw: &str, tz: &Tz) -> String {
    match parse_iso(raw) {
        Some(moment) => moment
            .with_timezone(tz)
            .format("%Y-%m-%d %H:%M")
            .to_string(),
        None => raw.to_string(),
    }
}

/// Typed display value of one raw database value.
pub fn display_value(column: &Column, raw: &Value, tz: &Tz) -> Cell {
    let Some(text) = value_text(raw) else {
        return Cell::Null;
    };
    match column.kind {
        Kind::DateMs => Cell::Text(ms_to_local(&text, tz)),
        Kind::DateIso => Cell::Text(iso_to_local(&text, tz)),
        Kind::Money => match text.trim().parse::<f64>() {
            Ok(n) if n.is_finite() => Cell::Float(n),
            _ => Cell::Null,
        },
        // unparsable user numbers stay visible as text
        Kind::Number => parse_number(&text).map_or(Cell::Text(text), Cell::Float),
        Kind::Int | Kind::Year => match raw {
            Value::Real(r) => Cell::Int(*r as i64),
            _ => text.trim().parse::<i64>().map_or(Cell::Null, Cell::Int),
        },
        _ => Cell::Text(text),
    }
}

fn order_by(query: &Query, ctx: &Context, b: &mut Binder) -> String {
    let columns = columns_for(query.entity, &query.user_fields);
    let column = columns
        .iter()
        .find(|c| c.key == query.sort)
        .expect("parsed sort column");
    let expr = sort_expr(column, ctx, b);
    let direction = if query.direction == Direction::Desc {
        " DESC"
    } else {
        ""
    };
    // NULLs always last; ties broken by source key so pages are stable.
    format!("CASE WHEN {expr} IS NULL THEN 1 ELSE 0 END, {expr}{direction}, m.source_key, m.id")
}

pub fn run_query(conn: &Connection, query: &Query, ctx: &Context, limit_all: bool) -> Result<Page> {
    run_query_capped(conn, query, ctx, limit_all, MAX_EXPORT_ROWS)
}

/// `run_query` with an explicit export cap (`limit_all` refuses more than `max_rows` rows).
pub fn run_query_capped(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
    limit_all: bool,
    max_rows: u64,
) -> Result<Page> {
    let columns = columns_for(query.entity, &query.user_fields);
    let table = query.entity.as_str();

    let mut counter = Binder::default();
    let where_sql = build_where(query, ctx, None, &mut counter)?.join(" AND ");
    let total: i64 = conn.query_row(
        &format!("SELECT count(*) FROM {table} m WHERE {where_sql}"),
        params_from_iter(counter.values),
        |row| row.get(0),
    )?;
    let total = total as u64;
    if limit_all && total > max_rows {
        return filter_error(format!(
            "Too many rows to export ({total}); narrow the filter"
        ));
    }

    let mut b = Binder::default();
    let mut selected = vec!["m.id".to_string()];
    for key in &query.columns {
        let column = columns
            .iter()
            .find(|c| &c.key == key)
            .expect("parsed column");
        selected.push(raw_expr(column, ctx, &mut b));
    }
    let where_sql = build_where(query, ctx, None, &mut b)?.join(" AND ");
    let order = order_by(query, ctx, &mut b);
    let mut sql = format!(
        "SELECT {} FROM {table} m WHERE {where_sql} ORDER BY {order}",
        selected.join(", ")
    );
    if !limit_all {
        let limit = b.bind(query.page_size as i64);
        let offset = b.bind((query.page as i64 - 1) * query.page_size as i64);
        sql.push_str(&format!(" LIMIT {limit} OFFSET {offset}"));
    }
    let mut statement = conn.prepare(&sql)?;
    let mut rows = Vec::new();
    let mut cursor = statement.query(params_from_iter(b.values))?;
    while let Some(record) = cursor.next()? {
        let id: String = record.get(0)?;
        let mut cells = Vec::with_capacity(query.columns.len());
        for (index, key) in query.columns.iter().enumerate() {
            let column = columns.iter().find(|c| &c.key == key).expect("column");
            let raw: Value = record.get(index + 1)?;
            cells.push(display_value(column, &raw, &ctx.tz));
        }
        rows.push(Row { id, cells });
    }
    Ok(Page {
        total,
        rows,
        page: query.page,
        page_size: query.page_size,
        columns: query.columns.clone(),
    })
}

/// Value counts per multi-select column, respecting all *other* active filters.
pub fn facets(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
) -> Result<Vec<(String, Vec<FacetItem>)>> {
    let table = query.entity.as_str();
    let mut result = Vec::new();
    for column in columns_for(query.entity, &query.user_fields) {
        if column.filter != FilterKind::Multi {
            continue;
        }
        let mut b = Binder::default();
        let expr = raw_expr(&column, ctx, &mut b);
        let where_sql = build_where(query, ctx, Some(&column.key), &mut b)?.join(" AND ");
        let group = raw_expr(&column, ctx, &mut b);
        let sql = format!(
            "SELECT {expr} AS v, count(*) AS n FROM {table} m WHERE {where_sql} GROUP BY {group}"
        );
        let mut statement = conn.prepare(&sql)?;
        let mut items: Vec<FacetItem> = Vec::new();
        let mut cursor = statement.query(params_from_iter(b.values))?;
        while let Some(record) = cursor.next()? {
            let value: Value = record.get(0)?;
            let count: i64 = record.get(1)?;
            items.push(FacetItem {
                value: value_text(&value).unwrap_or_else(|| BLANK.to_string()),
                count: count as u64,
            });
        }
        items.sort_by(|a, b| {
            (
                a.value == BLANK,
                std::cmp::Reverse(a.count),
                a.value.to_lowercase(),
            )
                .cmp(&(
                    b.value == BLANK,
                    std::cmp::Reverse(b.count),
                    b.value.to_lowercase(),
                ))
        });
        result.push((column.key, items));
    }
    Ok(result)
}

/// Python's `repr()` of a string (quotes and escapes) so the filter text equals the Python one.
fn py_repr(text: &str) -> String {
    let quote = if text.contains('\'') && !text.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut out = String::from(quote);
    for c in text.chars() {
        match c {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if (c as u32) < 0x20 || c as u32 == 0x7f => {
                out.push_str(&format!("\\x{:02x}", c as u32))
            }
            c => out.push(c),
        }
    }
    out.push(quote);
    out
}

/// Human-readable filter list (used in the export's Filter sheet).
pub fn describe_filters(query: &Query) -> Vec<(String, String)> {
    let columns = columns_for(query.entity, &query.user_fields);
    let label = |key: &str| {
        columns
            .iter()
            .find(|c| c.key == key)
            .map(|c| c.label.clone())
            .unwrap_or_else(|| key.to_string())
    };
    let mut lines = Vec::new();
    if !query.search.is_empty() {
        lines.push(("Search".to_string(), query.search.clone()));
    }
    for (key, values) in &query.multi {
        lines.push((label(key), values.join(" | ")));
    }
    for (key, value) in &query.contains {
        lines.push((label(key), format!("contains {}", py_repr(value))));
    }
    for (key, (low, high)) in &query.ranges {
        if low.is_some() || high.is_some() {
            lines.push((
                label(key),
                format!(
                    "{} to {}",
                    low.as_deref().unwrap_or("…"),
                    high.as_deref().unwrap_or("…")
                ),
            ));
        }
    }
    lines
}

#[cfg(test)]
mod tests {
    use super::*;

    fn brussels() -> Tz {
        "Europe/Brussels".parse().unwrap()
    }

    #[test]
    fn local_midnight_follows_the_time_zone_including_dst_days() {
        let tz = brussels();
        let day = |s: &str| NaiveDate::parse_from_str(s, "%Y-%m-%d").unwrap();
        // winter: UTC+1, summer: UTC+2
        assert_eq!(
            day_start_utc_iso(day("2024-01-01"), &tz),
            "2023-12-31T23:00:00"
        );
        assert_eq!(
            day_start_utc_iso(day("2024-07-01"), &tz),
            "2024-06-30T22:00:00"
        );
        // the DST day is 23 hours long: the next midnight is only 23 h later
        let span = day_start_ms(day("2025-03-31"), &tz) - day_start_ms(day("2025-03-30"), &tz);
        assert_eq!(span, 23 * 3_600_000);
    }

    #[test]
    fn nonexistent_local_midnight_uses_the_offset_before_the_gap() {
        // America/Sao_Paulo skipped 00:00 on 2018-11-04 (UTC-3 -> UTC-2).
        let tz: Tz = "America/Sao_Paulo".parse().unwrap();
        let day = NaiveDate::from_ymd_opt(2018, 11, 4).unwrap();
        assert_eq!(day_start_utc_iso(day, &tz), "2018-11-04T03:00:00");
    }

    #[test]
    fn like_values_escape_wildcards_and_the_escape_character() {
        assert_eq!(like_value("50%_a/b"), "50/%/_a//b");
    }

    #[test]
    fn dates_must_be_iso_days() {
        assert!(parse_day("d", "2024-02-29").is_ok());
        for bad in ["31.12.2024", "2024-2-9", "20240229", "2023-02-29", ""] {
            assert!(parse_day("d", bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn python_style_repr_for_the_filter_sheet() {
        assert_eq!(py_repr("abc"), "'abc'");
        assert_eq!(py_repr("it's"), "\"it's\"");
        assert_eq!(py_repr("a\\b\n"), "'a\\\\b\\n'");
    }

    #[test]
    fn display_values_are_typed() {
        let tz = brussels();
        let money = col("total_cost", "x", Kind::Money, FilterKind::Range, true);
        let int = col("duration", "x", Kind::Int, FilterKind::Range, true);
        let date = col("start_date", "x", Kind::DateMs, FilterKind::Range, true);
        let text = |s: &str| Value::Text(s.into());
        assert_eq!(display_value(&money, &text("0.00"), &tz), Cell::Float(0.0));
        assert_eq!(display_value(&money, &text("abc"), &tz), Cell::Null);
        assert_eq!(display_value(&int, &text("36"), &tz), Cell::Int(36));
        assert_eq!(display_value(&int, &text("1.5"), &tz), Cell::Null);
        assert_eq!(display_value(&date, &Value::Null, &tz), Cell::Null);
        // 2024-12-31 23:30 UTC is already 2025-01-01 in Brussels
        assert_eq!(
            display_value(&date, &text("1735687800000"), &tz),
            Cell::Text("2025-01-01".into())
        );
        assert_eq!(
            display_value(&date, &text("garbage"), &tz),
            Cell::Text("garbage".into())
        );
    }
}
