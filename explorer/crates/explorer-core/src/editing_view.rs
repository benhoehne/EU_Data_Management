//! UI-facing assembly of the editing layer (plan B6/B6a, step B6-ui).
//!
//! The Tauri commands stay thin: everything that needs crate-private helpers of `edit`
//! (pending choices, pending field definitions, cell entries) or that combines several core
//! modules lives here, with tests. Nothing in this module writes anywhere; the only writers are
//! `Editor`, `PendingQueue` and `flush`.
//!
//! * [`pending_summary`]: the queue as a list a person can read (one line per change).
//! * [`edit_record`]: user fields of a record with pending value, choices (pending `add_choices`
//!   included), inherited value (projects) and suggestions for `user` fields.
//! * [`pi_missing_page`]: the "PI missing" filter. Unlike [`crate::pi::run_query_pi_missing`] a
//!   project that INHERITS a PI from its proposal is not listed (the table shows that PI).
//! * [`candidate_list`], [`overlaps_for_pair`]: open candidates with the other open candidates
//!   that an accepted merge would supersede (B6-core open point 1).
//! * [`create_fields`]: one field for one or both entity types, all or nothing.

use std::collections::HashSet;

use rusqlite::Connection;
use serde::Serialize;

use crate::changeset::{Decision, EntityType, FieldType, MatchKind, Operation};
use crate::edit::{apply_pending_choices, pending_field_defs, queue_world, Editor, NewField};
use crate::error::{Error, Result};
use crate::fields::{load_field_defs, pi_field, stored_text, table_exists, FieldDef};
use crate::matches::{
    kind_merges, list_open_candidates, record_brief, resolve_record, CandidateGroup, CandidateView,
    RecordBrief,
};
use crate::overlay::{overlay_page, record_detail, FieldValue, MarkState};
use crate::peer::{PeerCell, PeerOverlay, PeerTeam, PeerTeamCell, PeerValue};
use crate::pending::{EntryState, HeldOutcome, PendingEntry, PendingQueue};
use crate::query::view::{run_view, QueryRequest, ViewResult, DISPLAY_TIMEZONE};
use crate::query::{
    display_value, inherited_source, Context, Entity, Page, Query, USER_FIELD_PREFIX,
};
use crate::teams::{field_access_with, is_member_with, load_teams, pending_team, FieldScope};

fn fail<T>(message: impl Into<String>) -> Result<T> {
    Err(Error::Edit(message.into()))
}

// ----------------------------------------------------------------------------- pending list

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ItemState {
    /// Waiting for "Send changes" (also staged: assigned to a changeset not written yet).
    Unsent,
    /// In `inbox/<user>/`, waiting for the operator.
    Sent,
    /// Sent and held by the operator after a clash with another user's change (contract v1.5):
    /// read only, not the author's conflict.
    Held,
    Conflict,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct PendingItem {
    pub id: String,
    pub state: ItemState,
    /// Operation name of the contract (`set_value`, `decide_match`, ...).
    pub op: String,
    /// One plain sentence: "PI of ALPHA: (blank) -> Aaron Example".
    pub text: String,
    pub record: Option<RecordBrief>,
    pub queued_at: String,
    pub changeset_id: Option<String>,
    /// `Held` only: whose change the value clashed with (unknown = `None`).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub held_other: Option<String>,
    /// Unsent changes can be discarded here; sent ones are with the operator, conflicts are
    /// resolved in the Conflicts view.
    pub can_discard: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct PendingSummary {
    pub unsent: usize,
    /// Sent and waiting for the ingest (held ones are counted in `held`).
    pub sent: usize,
    /// Sent changes the operator holds for a decision (not conflicts, not in `conflicts`).
    pub held: usize,
    pub conflicts: usize,
    pub items: Vec<PendingItem>,
    /// Decisions on held changes the user has not dismissed yet; shown once.
    pub outcomes: Vec<HeldOutcomeView>,
    /// The queue file could not be read (damaged): nothing is lost, nothing can be edited until
    /// the owner looked at it. Empty when fine.
    pub queue_error: Option<String>,
}

fn shown(value: &Option<String>) -> String {
    match value {
        Some(v) if !v.trim().is_empty() => v.clone(),
        _ => "(blank)".to_string(),
    }
}

fn brief_name(brief: &Option<RecordBrief>, fallback: &str) -> String {
    brief
        .as_ref()
        .and_then(|b| b.acronym.clone().or_else(|| b.source_number.clone()))
        .unwrap_or_else(|| fallback.to_string())
}

fn field_label(conn: &Connection, queue: &PendingQueue, field_id: &str) -> String {
    crate::edit::lookup_field(conn, queue, field_id)
        .ok()
        .flatten()
        .map(|d| d.label)
        .unwrap_or_else(|| "a field".to_string())
}

fn describe(conn: &Connection, queue: &PendingQueue, entry: &PendingEntry) -> PendingItem {
    let mut record = None;
    let text = match &entry.operation {
        Operation::SetValue {
            entity_type,
            entity_id,
            field_id,
            value,
            ..
        } => {
            record = record_brief(conn, *entity_type, entity_id).ok().flatten();
            format!(
                "{} of {}: {} \u{2192} {}",
                field_label(conn, queue, field_id),
                brief_name(&record, entity_id),
                shown(&entry.base_value),
                shown(&stored_text(value)),
            )
        }
        Operation::DefineField {
            label,
            field_type,
            entity_type,
            ..
        } => format!(
            "New field \u{201c}{label}\u{201d} ({}, {})",
            type_name(*field_type),
            entity_name(*entity_type)
        ),
        Operation::ArchiveField { field_id } => {
            format!("Archive field {}", field_label(conn, queue, field_id))
        }
        Operation::AddChoices { field_id, choices } => format!(
            "Add to {}: {}",
            field_label(conn, queue, field_id),
            choices.join(", ")
        ),
        Operation::DecideMatch {
            candidate_id,
            decision,
            ..
        } => {
            let pair = crate::matches::candidate(conn, None, candidate_id)
                .ok()
                .flatten();
            let names = pair
                .map(|c| {
                    format!(
                        "{} and {}",
                        brief_name(&c.left, "?"),
                        brief_name(&c.right, "?")
                    )
                })
                .unwrap_or_else(|| "a suggestion".to_string());
            match decision {
                Decision::Accept => format!("Accept match of {names}"),
                Decision::Reject => format!("Reject match of {names}"),
            }
        }
        Operation::CreateMatch {
            kind,
            left_id,
            right_id,
            ..
        } => {
            let (left_type, right_type) = crate::matches::kind_entities(*kind);
            let left = record_brief(conn, left_type, left_id).ok().flatten();
            let right = record_brief(conn, right_type, right_id).ok().flatten();
            let names = format!(
                "{} and {}",
                brief_name(&left, left_id),
                brief_name(&right, right_id)
            );
            record = left;
            format!("{}: {names}", kind_effect(*kind))
        }
        Operation::SetTeam { team_key } => match team_key {
            Some(key) => format!(
                "Join team {}",
                crate::teams::team_label(conn, key)
                    .ok()
                    .flatten()
                    .unwrap_or_else(|| key.clone())
            ),
            None => "Leave your team".to_string(),
        },
        Operation::AssignTeam {
            entity_type,
            entity_id,
            team_key,
            ..
        } => {
            record = record_brief(conn, *entity_type, entity_id).ok().flatten();
            let label = |key: &Option<String>| match key {
                Some(key) => crate::teams::team_label(conn, key)
                    .ok()
                    .flatten()
                    .unwrap_or_else(|| key.clone()),
                None => "no team".to_string(),
            };
            format!(
                "Team of {}: {} \u{2192} {}",
                brief_name(&record, entity_id),
                label(&entry.base_value),
                label(team_key),
            )
        }
        Operation::UndoMerge { merge_id } => {
            let merge = crate::matches::list_merges(conn, true)
                .ok()
                .and_then(|all| all.into_iter().find(|m| &m.id == merge_id));
            match merge {
                Some(m) => format!(
                    "Undo merge of {} into {}",
                    brief_name(&m.merged, "?"),
                    brief_name(&m.survivor, "?")
                ),
                None => "Undo a merge".to_string(),
            }
        }
    };
    let (state, changeset_id) = match &entry.state {
        EntryState::Queued => (ItemState::Unsent, None),
        EntryState::Staged { changeset_id, .. } => (ItemState::Unsent, Some(changeset_id.clone())),
        EntryState::Sent {
            changeset_id,
            held: Some(_),
            ..
        } => (ItemState::Held, Some(changeset_id.clone())),
        EntryState::Sent { changeset_id, .. } => (ItemState::Sent, Some(changeset_id.clone())),
        EntryState::Conflict(info) => (ItemState::Conflict, info.changeset_id.clone()),
    };
    PendingItem {
        id: entry.id.clone(),
        state,
        op: op_name(&entry.operation).to_string(),
        text,
        record,
        queued_at: entry.queued_at.clone(),
        changeset_id,
        held_other: match &entry.state {
            EntryState::Sent {
                held: Some(note), ..
            } => note.other_author.clone(),
            _ => None,
        },
        can_discard: state == ItemState::Unsent,
    }
}

fn op_name(op: &Operation) -> &'static str {
    match op {
        Operation::SetValue { .. } => "set_value",
        Operation::DefineField { .. } => "define_field",
        Operation::ArchiveField { .. } => "archive_field",
        Operation::AddChoices { .. } => "add_choices",
        Operation::DecideMatch { .. } => "decide_match",
        Operation::CreateMatch { .. } => "create_match",
        Operation::UndoMerge { .. } => "undo_merge",
        Operation::SetTeam { .. } => "set_team",
        Operation::AssignTeam { .. } => "assign_team",
    }
}

pub fn type_name(t: FieldType) -> &'static str {
    match t {
        FieldType::Text => "text",
        FieldType::Number => "number",
        FieldType::Date => "date",
        FieldType::Bool => "yes/no",
        FieldType::Choice => "choice",
        FieldType::User => "person",
    }
}

fn entity_name(e: EntityType) -> &'static str {
    match e {
        EntityType::Proposal => "proposals",
        EntityType::Project => "projects",
    }
}

/// What accepting a candidate of this kind does, in words.
pub fn kind_effect(kind: MatchKind) -> &'static str {
    match kind {
        MatchKind::SameProposal | MatchKind::Duplicate => "Merge into one record",
        MatchKind::Resubmission => "Link as resubmission",
        MatchKind::ProposalProject => "Link proposal and project",
    }
}

/// The queue as a list, oldest first. Names are resolved against the snapshot.
pub fn pending_summary(conn: &Connection, queue: &PendingQueue) -> PendingSummary {
    let items: Vec<PendingItem> = queue
        .entries()
        .iter()
        .map(|e| describe(conn, queue, e))
        .collect();
    let count = |s: ItemState| items.iter().filter(|i| i.state == s).count();
    let outcomes = queue
        .outcomes()
        .iter()
        .map(|o| outcome_view(conn, queue, o))
        .collect();
    PendingSummary {
        unsent: count(ItemState::Unsent),
        sent: count(ItemState::Sent),
        held: count(ItemState::Held),
        conflicts: count(ItemState::Conflict),
        items,
        outcomes,
        queue_error: None,
    }
}

/// The operator's decision on one held change, for the one-time notice.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct HeldOutcomeView {
    pub id: String,
    /// The user's change in one sentence ("Notes of ALPHA: (blank) -> x").
    pub text: String,
    /// `keep_held` (your value was applied), `keep_current` (the other value stays) or `value`.
    pub decision: String,
    /// What the cell holds now (`None` = blank).
    pub resolved_value: Option<String>,
    pub other_author: Option<String>,
    pub noticed_at: String,
}

fn outcome_view(conn: &Connection, queue: &PendingQueue, o: &HeldOutcome) -> HeldOutcomeView {
    let entry = PendingEntry {
        id: o.id.clone(),
        queued_at: o.noticed_at.clone(),
        base_snapshot_seq: 0,
        base_value: None,
        operation: o.operation.clone(),
        state: EntryState::Queued,
    };
    HeldOutcomeView {
        id: o.id.clone(),
        text: describe(conn, queue, &entry).text,
        decision: o.decision.clone(),
        resolved_value: o.resolved_value.clone(),
        other_author: o.other_author.clone(),
        noticed_at: o.noticed_at.clone(),
    }
}

// ----------------------------------------------------------------------------- record editing

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct EditField {
    #[serde(flatten)]
    pub value: FieldValue,
    /// Projects: no own value, `inherited_value` is the one of this proposal (shown greyed;
    /// editing writes the project's own value).
    pub inherited_from: Option<String>,
    pub inherited_value: Option<String>,
    /// `user` fields: the names already used in this field, most frequent first.
    pub suggestions: Vec<String>,
    /// Team fields only (contract v1.3; left out for a global field): the team's label and
    /// whether the current user is a member, i.e. may change the field.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub team_label: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub editable_by_me: Option<bool>,
    /// Team and personal fields (contract v1.4; left out for a shared field): who the field
    /// belongs to from the current user's point of view. The creator of a personal field is
    /// `field.owner_user`.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub scope: Option<FieldScope>,
    /// D19: what other users sent that is not published yet (left out when there is none and
    /// when the user's own pending change on the field wins).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub peer: Option<PeerMark>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct EditState {
    pub id: String,
    pub entity_type: EntityType,
    pub redirected_from: Option<String>,
    pub fields: Vec<EditField>,
    /// Contract v1.8: the team of the record and whether the user may change it (inspector header).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub team: Option<RecordTeamInfo>,
}

/// What peers did to the team of a record, for the UI.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PeerTeamMark {
    pub applied: Option<PeerTeam>,
    pub held: Vec<PeerTeam>,
}

impl From<&PeerTeamCell> for PeerTeamMark {
    fn from(cell: &PeerTeamCell) -> Self {
        Self {
            applied: cell.applied.clone(),
            held: cell.held.clone(),
        }
    }
}

/// The user's own pending team change on a record (queued, sent, held for the operator, or a
/// conflict that still shows the published team).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PendingTeamMark {
    pub entry_id: String,
    pub state: MarkState,
    /// The team the user asked for (`None` = release).
    pub team_key: Option<String>,
}

/// The team of one record and what the user may do with it (contract v1.8). `team_key` is the
/// *predicted* effective team: the snapshot plus the user's own live pending assignments.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct RecordTeamInfo {
    /// The record (the survivor if a merged id was asked for).
    pub id: String,
    pub entity_type: EntityType,
    pub team_key: Option<String>,
    pub team_label: Option<String>,
    /// A project that takes the team of its linked proposal (shown greyed).
    pub inherited: bool,
    pub inherited_from: Option<String>,
    /// The record's own team (incl. pending); `None` for a project means "inherits".
    pub own_team_key: Option<String>,
    pub pending: Option<PendingTeamMark>,
    pub peer: Option<PeerTeamMark>,
    /// Whether the user may assign this record to some team now.
    pub may_change: bool,
    /// Why not (`may_change` false).
    pub reason: Option<String>,
    /// Unassigned: only the user's own team can be chosen (a claim).
    pub claim_only: bool,
    /// The team keys the user may pick now (their own team for a claim, every team otherwise).
    pub allowed_teams: Vec<String>,
    pub can_release: bool,
}

/// [`RecordTeamInfo`] of records (`ids` may contain merged ids; duplicates are listed once).
/// Unknown ids are left out. `peer` adds what peers sent that is not published yet.
pub fn record_team_infos(
    conn: &Connection,
    queue: &PendingQueue,
    peer: Option<&PeerOverlay>,
    entity: EntityType,
    ids: &[String],
) -> Result<Vec<RecordTeamInfo>> {
    let world = queue_world(conn, queue, queue.len())?;
    let teams = load_teams(conn)?;
    let pending = pending_team(queue);
    let user = queue.user();
    // the team the user will be in (a queued join counts)
    let mut mine: Option<String> = None;
    for team in &teams {
        if is_member_with(conn, &team.key, user, pending)? {
            mine = Some(team.key.clone());
            break;
        }
    }
    let mut seen = HashSet::new();
    let mut out = Vec::new();
    for given in ids {
        let Some(resolved) = resolve_record(conn, entity, given)? else {
            continue;
        };
        if !seen.insert(resolved.id.clone()) {
            continue;
        }
        let id = resolved.id;
        let effective = world.effective(entity, &id)?;
        let own = world.own(entity, &id)?;
        let mark = queue
            .entries()
            .iter()
            .filter(|e| {
                matches!(&e.operation, Operation::AssignTeam { entity_id, .. } if *entity_id == id)
            })
            .rfind(|e| !matches!(e.state, EntryState::Conflict(_)))
            .or_else(|| {
                queue.entries().iter().rfind(|e| {
                    matches!(&e.operation, Operation::AssignTeam { entity_id, .. } if *entity_id == id)
                })
            })
            .map(|e| PendingTeamMark {
                entry_id: e.id.clone(),
                state: match e.state {
                    EntryState::Queued | EntryState::Staged { .. } => MarkState::Queued,
                    EntryState::Sent { held: Some(_), .. } => MarkState::Held,
                    EntryState::Sent { .. } => MarkState::Sent,
                    EntryState::Conflict(_) => MarkState::Conflict,
                },
                team_key: match &e.operation {
                    Operation::AssignTeam { team_key, .. } => team_key.clone(),
                    _ => None,
                },
            });
        let (may_change, reason, claim_only, allowed, can_release) = match &effective.team_key {
            None => match &mine {
                Some(team) => (true, None, true, vec![team.clone()], false),
                None => (
                    false,
                    Some("Join a team in Settings to assign records to it".to_string()),
                    true,
                    Vec::new(),
                    false,
                ),
            },
            Some(current) => {
                if is_member_with(conn, current, user, pending)? {
                    let others = teams
                        .iter()
                        .filter(|t| &t.key != current)
                        .map(|t| t.key.clone())
                        .collect();
                    (true, None, false, others, true)
                } else {
                    (
                        false,
                        Some(format!(
                            "Only members of {} can reassign or release this record",
                            world.label(current)
                        )),
                        false,
                        Vec::new(),
                        false,
                    )
                }
            }
        };
        out.push(RecordTeamInfo {
            team_label: effective.team_key.as_deref().map(|k| world.label(k)),
            team_key: effective.team_key,
            inherited: effective.inherited,
            inherited_from: effective.from,
            own_team_key: own.team_key.filter(|k| world.is_known(k)),
            pending: mark,
            peer: peer
                .and_then(|p| p.get_team(entity, &id))
                .map(PeerTeamMark::from),
            may_change,
            reason,
            claim_only,
            allowed_teams: allowed,
            can_release,
            id,
            entity_type: entity,
        });
    }
    Ok(out)
}

fn user_suggestions(conn: &Connection, field_id: &str) -> Result<Vec<String>> {
    if !table_exists(conn, "entity_field_values")? {
        return Ok(Vec::new());
    }
    let mut statement = conn.prepare(
        "SELECT value FROM entity_field_values WHERE field_id = ?1 \
         AND nullif(trim(value), '') IS NOT NULL \
         GROUP BY value ORDER BY count(*) DESC, value LIMIT 50",
    )?;
    let rows = statement.query_map([field_id], |r| r.get::<_, String>(0))?;
    Ok(rows.collect::<std::result::Result<Vec<_>, _>>()?)
}

fn inherited(
    conn: &Connection,
    entity: EntityType,
    record_id: &str,
    field: &FieldValue,
) -> Option<(String, String)> {
    if entity != EntityType::Project
        || field.field.pending
        || field.value.as_deref().is_some_and(|v| !v.trim().is_empty())
        || !table_exists(conn, "proposal_project_links").unwrap_or(false)
    {
        return None;
    }
    let sql = format!(
        "SELECT {}, {}",
        inherited_source("?1", "?2", "stored.value"),
        inherited_source("?1", "?2", "link.proposal_id"),
    );
    let found: Option<(Option<String>, Option<String>)> = conn
        .query_row(&sql, [field.field.id.as_str(), record_id], |r| {
            Ok((r.get(0)?, r.get(1)?))
        })
        .ok();
    match found {
        Some((Some(value), Some(from))) => Some((value, from)),
        _ => None,
    }
}

/// User fields of one record, ready for the inspector. `None` for an unknown id.
pub fn edit_record(
    conn: &Connection,
    entity: EntityType,
    id: &str,
    queue: &PendingQueue,
) -> Result<Option<EditState>> {
    let Some(detail) = record_detail(conn, entity, id, Some(queue))? else {
        return Ok(None);
    };
    let mut fields = Vec::new();
    for value in detail.fields {
        let inherit = inherited(conn, entity, &detail.id, &value);
        let suggestions = if value.field.field_type == FieldType::User {
            user_suggestions(conn, &value.field.id)?
        } else {
            Vec::new()
        };
        let (inherited_value, inherited_from) = match inherit {
            Some((v, f)) => (Some(v), Some(f)),
            None => (None, None),
        };
        // a queued join counts: the team's fields are editable once it is sent (contract v1.6)
        let access = field_access_with(
            conn,
            value.field.team_key.as_deref(),
            value.field.owner_user.as_deref(),
            Some(queue.user()),
            pending_team(queue),
        )?;
        fields.push(EditField {
            value,
            inherited_from,
            inherited_value,
            suggestions,
            team_label: access.team_label,
            editable_by_me: access.editable_by_me,
            scope: access.scope,
            peer: None,
        });
    }
    let team = record_team_infos(conn, queue, None, entity, std::slice::from_ref(&detail.id))?
        .into_iter()
        .next();
    Ok(Some(EditState {
        id: detail.id,
        entity_type: entity,
        redirected_from: detail.redirected_from,
        fields,
        team,
    }))
}

/// Every non-archived user field with pending choices applied, per entity type (for the
/// "Add choice" action and the add-field sheet's duplicate check).
pub fn field_catalogue(conn: &Connection, queue: &PendingQueue) -> Result<Vec<FieldDef>> {
    let mut defs: Vec<FieldDef> = load_field_defs(conn)?
        .into_iter()
        .filter(|d| d.owner == "user" && !d.archived)
        .collect();
    for def in &mut defs {
        apply_pending_choices(def, queue);
    }
    defs.extend(pending_field_defs(queue));
    // who each field belongs to, for the current user (left out for shared fields)
    for def in &mut defs {
        def.scope = field_access_with(
            conn,
            def.team_key.as_deref(),
            def.owner_user.as_deref(),
            Some(queue.user()),
            pending_team(queue),
        )?
        .scope;
    }
    Ok(defs)
}

// ----------------------------------------------------------------------------- new fields

/// Define a field for one or both entity types. All or nothing: when the second definition is
/// refused (key taken, ...), the first one is taken back out of the queue.
/// Returns the new field ids. `is_match_key` is always false (reserved for operator fields).
pub fn create_fields(
    editor: &mut Editor<'_>,
    entities: &[EntityType],
    key: &str,
    label: &str,
    field_type: FieldType,
    choices: Option<Vec<String>>,
) -> Result<Vec<String>> {
    create_fields_owned(
        editor,
        entities,
        key,
        label,
        field_type,
        choices,
        Ownership::Shared,
    )
}

/// Like [`create_fields`], for a team field (contract v1.3): the user must be a member of
/// `team` (checked here and again by the ingest).
pub fn create_fields_for_team(
    editor: &mut Editor<'_>,
    entities: &[EntityType],
    key: &str,
    label: &str,
    field_type: FieldType,
    choices: Option<Vec<String>>,
    team: Option<&str>,
) -> Result<Vec<String>> {
    let ownership = team.map_or(Ownership::Shared, Ownership::Team);
    create_fields_owned(editor, entities, key, label, field_type, choices, ownership)
}

/// Who a new field belongs to.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Ownership<'a> {
    /// No team, not personal: everybody may change it.
    Shared,
    /// A team field (contract v1.3); the user must be a member.
    Team(&'a str),
    /// A personal field (contract v1.4): the owner is the current user (the changeset author).
    Personal,
}

/// [`create_fields`] with an explicit [`Ownership`].
pub fn create_fields_owned(
    editor: &mut Editor<'_>,
    entities: &[EntityType],
    key: &str,
    label: &str,
    field_type: FieldType,
    choices: Option<Vec<String>>,
    ownership: Ownership<'_>,
) -> Result<Vec<String>> {
    let (team, personal) = match ownership {
        Ownership::Shared => (None, false),
        Ownership::Team(team) => (Some(team), false),
        Ownership::Personal => (None, true),
    };
    if entities.is_empty() {
        return fail("choose proposals, projects or both");
    }
    let choices = if field_type == FieldType::Choice {
        let list: Vec<String> = choices
            .unwrap_or_default()
            .into_iter()
            .map(|c| c.trim().to_string())
            .filter(|c| !c.is_empty())
            .collect();
        if list.is_empty() {
            return fail("a choice field needs at least one value");
        }
        Some(list)
    } else {
        None
    };
    let mut made: Vec<String> = Vec::new();
    for entity in entities {
        let result = editor.define_field(NewField {
            entity_type: *entity,
            key: key.to_string(),
            label: label.to_string(),
            field_type,
            is_match_key: false,
            choices: choices.clone(),
            team: team.map(str::to_string),
            personal,
        });
        match result {
            Ok(id) => made.push(id),
            Err(error) => {
                let ids: Vec<String> = editor
                    .queue
                    .entries()
                    .iter()
                    .filter(|e| {
                        matches!(&e.operation, Operation::DefineField { field_id, .. }
                            if made.contains(field_id))
                    })
                    .map(|e| e.id.clone())
                    .collect();
                editor.queue.remove(&ids)?;
                return Err(error);
            }
        }
    }
    Ok(made)
}

// ----------------------------------------------------------------------------- PI missing

/// Ids of records without a PI: [`crate::pi::pi_missing_ids`] minus projects that inherit one.
pub fn pi_missing_effective(
    conn: &Connection,
    entity: EntityType,
    organisation_key: &str,
    queue: Option<&PendingQueue>,
) -> Result<Vec<String>> {
    let ids = crate::pi::pi_missing_ids(conn, entity, organisation_key, queue)?;
    let Some(def) = pi_field(conn, entity)? else {
        return Ok(ids);
    };
    if entity != EntityType::Project || !table_exists(conn, "proposal_project_links")? {
        return Ok(ids);
    }
    let sql = format!(
        "SELECT {} IS NOT NULL",
        inherited_source("?1", "?2", "stored.value")
    );
    let mut out = Vec::new();
    for id in ids {
        let inherits: bool = conn
            .query_row(&sql, [def.id.as_str(), id.as_str()], |r| r.get(0))
            .unwrap_or(false);
        if !inherits {
            out.push(id);
        }
    }
    Ok(out)
}

/// The "PI missing" filter as a page: the normal query (search, filters, sort, columns) reduced
/// to the rows of [`pi_missing_effective`], then paginated.
pub fn pi_missing_page(
    conn: &Connection,
    query: &Query,
    ctx: &Context,
    queue: Option<&PendingQueue>,
) -> Result<Page> {
    let entity = crate::fields::entity_type_of(ctx.entity);
    let missing: HashSet<String> =
        pi_missing_effective(conn, entity, &ctx.organisation_key, queue)?
            .into_iter()
            .collect();
    let all = crate::query::run_query(conn, query, ctx, true)?;
    let rows: Vec<_> = all
        .rows
        .into_iter()
        .filter(|row| missing.contains(&row.id))
        .collect();
    let total = rows.len() as u64;
    let start = (query.page as usize - 1) * query.page_size as usize;
    Ok(Page {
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

/// What the Filter sheet / CSV summary says about the "PI missing" mode.
pub const PI_MISSING_MODE: &str =
    "PI missing (only records without a PI; pending PI edits counted, inherited PIs excluded)";

/// Export of the "PI missing" view: exactly the rows of [`pi_missing_page`] (same query, visible
/// columns and sort order, no paging), written like the normal table export.
#[allow(clippy::too_many_arguments)]
pub fn build_export_pi_missing(
    conn: &Connection,
    request: &QueryRequest,
    organisation_key: &str,
    format: crate::query::view::ExportFormat,
    csv: &crate::export::CsvOptions,
    meta: &crate::export::ExportMeta,
    headers: &crate::export::Headers,
    queue: Option<&PendingQueue>,
) -> Result<crate::query::view::ExportFile> {
    let entity = request.entity()?;
    let missing: HashSet<String> = pi_missing_effective(
        conn,
        crate::fields::entity_type_of(entity),
        organisation_key,
        queue,
    )?
    .into_iter()
    .collect();
    let scope = crate::export::ExportScope {
        ids: &missing,
        mode: PI_MISSING_MODE,
    };
    crate::query::view::build_export_scoped(
        conn,
        request,
        organisation_key,
        format,
        csv,
        meta,
        headers,
        Some(&scope),
    )
}

// ----------------------------------------------------------------------------- candidates

/// Another open candidate that touches one of the records of this decision.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Overlap {
    pub candidate_id: String,
    pub kind: MatchKind,
    pub score: f64,
    /// The record both candidates have in common.
    pub shared: Option<RecordBrief>,
    /// The record of the other candidate that is not shared.
    pub other: Option<RecordBrief>,
    /// This user already queued an accept for it: both accepts cannot be applied.
    pub accept_queued: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct CandidateEntry {
    #[serde(flatten)]
    pub view: CandidateView,
    /// Accepting merges the two records (so it supersedes the overlapping candidates).
    pub merges: bool,
    pub effect: String,
    pub overlaps: Vec<Overlap>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct CandidateGroupEntry {
    pub kind: MatchKind,
    pub candidates: Vec<CandidateEntry>,
}

fn overlaps_among(
    all: &[&CandidateView],
    own_id: Option<&str>,
    left: &str,
    right: &str,
) -> Vec<Overlap> {
    let mut out = Vec::new();
    for other in all {
        if Some(other.id.as_str()) == own_id {
            continue;
        }
        let (Some(ol), Some(or)) = (&other.left, &other.right) else {
            continue;
        };
        let shared_left = ol.id == left || ol.id == right;
        let shared_right = or.id == left || or.id == right;
        if !shared_left && !shared_right {
            continue;
        }
        let (shared, rest) = if shared_left {
            (ol.clone(), or.clone())
        } else {
            (or.clone(), ol.clone())
        };
        out.push(Overlap {
            candidate_id: other.id.clone(),
            kind: other.kind,
            score: other.score,
            shared: Some(shared),
            other: Some(rest),
            accept_queued: other
                .pending
                .as_ref()
                .is_some_and(|p| p.decision == Decision::Accept),
        });
    }
    out
}

/// Open candidates by kind with the overlaps that accepting them would cause. Only kinds that
/// merge (`same_proposal`, `duplicate`) supersede other candidates; linking kinds have none.
pub fn candidate_list(
    conn: &Connection,
    queue: Option<&PendingQueue>,
) -> Result<Vec<CandidateGroupEntry>> {
    let groups: Vec<CandidateGroup> = list_open_candidates(conn, queue)?;
    let flat: Vec<&CandidateView> = groups.iter().flat_map(|g| &g.candidates).collect();
    let mut out = Vec::new();
    for group in &groups {
        let merges = kind_merges(group.kind);
        let candidates = group
            .candidates
            .iter()
            .map(|view| {
                let overlaps = match (&view.left, &view.right, merges) {
                    (Some(l), Some(r), true) => overlaps_among(&flat, Some(&view.id), &l.id, &r.id),
                    _ => Vec::new(),
                };
                CandidateEntry {
                    view: view.clone(),
                    merges,
                    effect: kind_effect(view.kind).to_string(),
                    overlaps,
                }
            })
            .collect();
        out.push(CandidateGroupEntry {
            kind: group.kind,
            candidates,
        });
    }
    Ok(out)
}

/// Overlaps of a manual match ("Match with...") before it is queued.
pub fn overlaps_for_pair(
    conn: &Connection,
    queue: Option<&PendingQueue>,
    kind: MatchKind,
    left_id: &str,
    right_id: &str,
) -> Result<Vec<Overlap>> {
    if !kind_merges(kind) {
        return Ok(Vec::new());
    }
    let (lt, rt) = crate::matches::kind_entities(kind);
    let left = resolve_record(conn, lt, left_id)?.map(|r| r.id);
    let right = resolve_record(conn, rt, right_id)?.map(|r| r.id);
    let (Some(left), Some(right)) = (left, right) else {
        return Ok(Vec::new());
    };
    let groups = list_open_candidates(conn, queue)?;
    let flat: Vec<&CandidateView> = groups.iter().flat_map(|g| &g.candidates).collect();
    Ok(overlaps_among(&flat, None, &left, &right))
}

/// True when the field exists in the snapshot or the queue and is a choice field.
pub fn is_choice_field(conn: &Connection, queue: &PendingQueue, field_id: &str) -> Result<bool> {
    Ok(crate::edit::lookup_field(conn, queue, field_id)?
        .is_some_and(|d| d.field_type == FieldType::Choice))
}

/// Bulk edit from the text of an input box: one parse, one queue save (all or nothing).
pub fn set_input_bulk(
    editor: &mut Editor<'_>,
    entity: EntityType,
    entity_ids: &[String],
    field_id: &str,
    input: &str,
) -> Result<crate::edit::BulkOutcome> {
    let Some(def) = crate::edit::lookup_field(editor.conn, editor.queue, field_id)? else {
        return fail("unknown field");
    };
    if !def.is_editable() {
        return fail("this field cannot be edited");
    }
    let value = crate::fields::parse_input(def.field_type, def.choices.as_deref(), input)?;
    editor.set_values(entity, entity_ids, field_id, value)
}

// ----------------------------------------------------------------------------- the list

/// A pending value shown in a cell of the list (`state`: queued, sent or conflict).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PendingCellMark {
    pub row: String,
    pub column: String,
    pub entry_id: String,
    pub state: MarkState,
    pub value: Option<String>,
}

/// `ViewResult` plus the pending marks of the rows. Rows already carry the pending values.
#[derive(Debug, Serialize)]
pub struct QueryAnswer {
    #[serde(flatten)]
    pub view: ViewResult,
    pub pending: Vec<PendingCellMark>,
    /// D19: cells that carry (or wait for the operator with) other users' unpublished changes.
    #[serde(default)]
    pub peer: Vec<PeerListMark>,
    /// Contract v1.8: rows whose team cell shows the user's own pending assignment.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub team_pending: Vec<TeamListMark>,
    /// Contract v1.8: rows whose team cell shows (or waits for the operator with) a peer's
    /// unpublished assignment.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub team_peer: Vec<TeamListPeerMark>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct TeamListMark {
    pub row: String,
    #[serde(flatten)]
    pub mark: PendingTeamMark,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct TeamListPeerMark {
    pub row: String,
    #[serde(flatten)]
    pub mark: PeerTeamMark,
}

const TEAM_COLUMNS: [&str; 3] = [
    "assigned_team",
    "assigned_team_label",
    "assigned_team_inherited",
];

/// Show `effective` in the team cells of a row (those of the three team columns that are visible).
fn set_team_cells(
    columns: &[String],
    cells: &mut [crate::query::Cell],
    team: Option<(&str, &str)>,
    inherited: bool,
) {
    use crate::query::Cell;
    for (index, key) in columns.iter().enumerate() {
        cells[index] = match (key.as_str(), team) {
            ("assigned_team", Some((k, _))) => Cell::Text(k.to_string()),
            ("assigned_team_label", Some((_, l))) => Cell::Text(l.to_string()),
            ("assigned_team_inherited", _) => {
                Cell::Text(if inherited { "yes" } else { "no" }.to_string())
            }
            ("assigned_team" | "assigned_team_label", None) => Cell::Null,
            _ => continue,
        };
    }
}

/// Lay the user's own live team assignments over a list (contract v1.8): the team cells of the
/// affected rows show the predicted effective team; every row with an assignment of the user gets
/// a mark (also a conflict, which keeps the published team in the cell).
fn overlay_team_own(
    conn: &Connection,
    entity: Entity,
    view: &mut ViewResult,
    queue: &PendingQueue,
) -> Result<Vec<TeamListMark>> {
    let entity_type = crate::fields::entity_type_of(entity);
    let relevant: Vec<&PendingEntry> = queue
        .entries()
        .iter()
        .filter(|e| matches!(&e.operation, Operation::AssignTeam { entity_type: t, .. } if *t == entity_type))
        .collect();
    if relevant.is_empty()
        || !view
            .columns
            .iter()
            .any(|c| TEAM_COLUMNS.contains(&c.as_str()))
    {
        return Ok(Vec::new());
    }
    let world = queue_world(conn, queue, queue.len())?;
    let columns = view.columns.clone();
    let mut marks = Vec::new();
    for row in &mut view.rows {
        let mine: Vec<&&PendingEntry> = relevant
            .iter()
            .filter(|e| matches!(&e.operation, Operation::AssignTeam { entity_id, .. } if *entity_id == row.id))
            .collect();
        let Some(last) = mine
            .iter()
            .rfind(|e| !matches!(e.state, EntryState::Conflict(_)))
            .or(mine.last())
        else {
            continue;
        };
        let live = !matches!(last.state, EntryState::Conflict(_));
        if live {
            let effective = world.effective(entity_type, &row.id)?;
            let label = effective.team_key.as_deref().map(|k| world.label(k));
            let team = effective.team_key.as_deref().zip(label.as_deref());
            set_team_cells(&columns, &mut row.cells, team, effective.inherited);
        }
        marks.push(TeamListMark {
            row: row.id.clone(),
            mark: PendingTeamMark {
                entry_id: last.id.clone(),
                state: match last.state {
                    EntryState::Queued | EntryState::Staged { .. } => MarkState::Queued,
                    EntryState::Sent { held: Some(_), .. } => MarkState::Held,
                    EntryState::Sent { .. } => MarkState::Sent,
                    EntryState::Conflict(_) => MarkState::Conflict,
                },
                team_key: match &last.operation {
                    Operation::AssignTeam { team_key, .. } => team_key.clone(),
                    _ => None,
                },
            },
        });
    }
    Ok(marks)
}

/// What peers did to a value, for the UI (`applied` is shown on top of the published value).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PeerMark {
    pub applied: Option<PeerValue>,
    pub held: Vec<PeerValue>,
}

impl From<&PeerCell> for PeerMark {
    fn from(cell: &PeerCell) -> Self {
        Self {
            applied: cell.applied.clone(),
            held: cell.held.clone(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PeerListMark {
    pub row: String,
    pub column: String,
    #[serde(flatten)]
    pub mark: PeerMark,
}

/// Lay the peer overlay over a list: cells with an applied peer value show it (unless the user's
/// own pending change is on the cell), and every touched cell gets a mark. Only the cells of the
/// rows on the page are looked at.
pub fn overlay_peers(
    conn: &Connection,
    organisation_key: &str,
    entity: Entity,
    answer: &mut QueryAnswer,
    peer: &PeerOverlay,
) -> Result<()> {
    if peer.is_empty() {
        return Ok(());
    }
    let ctx = Context::load(conn, entity, organisation_key, DISPLAY_TIMEZONE)?;
    let columns = ctx.columns();
    let entity_type = crate::fields::entity_type_of(entity);
    // contract v1.8: peers' team assignments (a cell with the user's own pending team keeps it)
    if answer
        .view
        .columns
        .iter()
        .any(|c| TEAM_COLUMNS.contains(&c.as_str()))
    {
        let world = crate::record_team::TeamWorld::load(conn)?;
        let view_columns = answer.view.columns.clone();
        let own_rows: HashSet<String> = answer
            .team_pending
            .iter()
            .filter(|m| m.mark.state != MarkState::Conflict)
            .map(|m| m.row.clone())
            .collect();
        for row in &mut answer.view.rows {
            let Some(cell) = peer.get_team(entity_type, &row.id) else {
                continue;
            };
            if let (Some(applied), false) = (&cell.applied, own_rows.contains(&row.id)) {
                let label = applied.team_key.as_deref().map(|k| world.label(k));
                let team = applied.team_key.as_deref().zip(label.as_deref());
                set_team_cells(&view_columns, &mut row.cells, team, false);
            }
            answer.team_peer.push(TeamListPeerMark {
                row: row.id.clone(),
                mark: PeerTeamMark::from(cell),
            });
        }
    }
    let own: std::collections::HashSet<(String, String)> = answer
        .pending
        .iter()
        .filter(|m| m.state != MarkState::Conflict)
        .map(|m| (m.row.clone(), m.column.clone()))
        .collect();
    for (index, key) in answer.view.columns.clone().iter().enumerate() {
        let Some(name) = key.strip_prefix(USER_FIELD_PREFIX) else {
            continue;
        };
        let Some(field) = ctx.user_fields.iter().find(|f| f.key == name) else {
            continue;
        };
        let Some(column) = columns.iter().find(|c| &c.key == key) else {
            continue;
        };
        for row in &mut answer.view.rows {
            let Some(cell) = peer.get(entity_type, &row.id, &field.id) else {
                continue;
            };
            if !own.contains(&(row.id.clone(), key.clone())) {
                if let Some(applied) = &cell.applied {
                    row.cells[index] = match &applied.value {
                        Some(text) => display_value(
                            column,
                            &rusqlite::types::Value::Text(text.clone()),
                            &ctx.tz,
                        ),
                        None => crate::query::Cell::Null,
                    };
                }
            }
            answer.peer.push(PeerListMark {
                row: row.id.clone(),
                column: key.clone(),
                mark: PeerMark::from(cell),
            });
        }
    }
    Ok(())
}

/// Add the peer marks to the fields of the inspector. A field whose own pending change is live
/// keeps showing that; the peer mark is left off there.
pub fn attach_peers(state: &mut EditState, peer: &PeerOverlay) {
    if let Some(team) = state.team.as_mut() {
        team.peer = peer
            .get_team(state.entity_type, &state.id)
            .map(PeerTeamMark::from);
    }
    for field in &mut state.fields {
        let live_own = field
            .value
            .pending
            .as_ref()
            .is_some_and(|m| m.state != MarkState::Conflict);
        if live_own || field.value.field.pending {
            continue;
        }
        if let Some(cell) = peer.get(state.entity_type, &state.id, &field.value.field.id) {
            field.peer = Some(PeerMark::from(cell));
        }
    }
}

/// One page of a list. With `pi_missing`, only records without a PI (pending PI edits counted,
/// inherited PIs of projects counted) are listed; facets, chips and the summary still describe
/// the plain filter. Pending values are laid over the rows.
pub fn answer_query(
    conn: &Connection,
    request: &QueryRequest,
    organisation_key: &str,
    with_facets: bool,
    pi_missing: bool,
    queue: Option<&PendingQueue>,
) -> Result<QueryAnswer> {
    let mut view = run_view(conn, request, organisation_key, with_facets)?;
    let entity = request.entity()?;
    let ctx = Context::load(conn, entity, organisation_key, DISPLAY_TIMEZONE)?;
    if pi_missing {
        let query = ctx.parse_query(&request.params(), 200)?;
        let page = pi_missing_page(conn, &query, &ctx, queue)?;
        view.total = page.total;
        view.rows = page.rows;
    }
    let mut pending = Vec::new();
    let mut team_pending = Vec::new();
    if let Some(queue) = queue {
        let page = Page {
            total: view.total,
            rows: std::mem::take(&mut view.rows),
            page: view.page,
            page_size: view.page_size,
            columns: view.columns.clone(),
        };
        for row in overlay_page(&ctx, &page, queue).rows {
            for cell in row.pending {
                pending.push(PendingCellMark {
                    row: row.id.clone(),
                    column: cell.column,
                    entry_id: cell.mark.entry_id,
                    state: cell.mark.state,
                    value: cell.mark.value,
                });
            }
            view.rows.push(crate::query::Row {
                id: row.id,
                cells: row.cells,
            });
        }
        team_pending = overlay_team_own(conn, entity, &mut view, queue)?;
    }
    Ok(QueryAnswer {
        view,
        pending,
        peer: Vec::new(),
        team_pending,
        team_peer: Vec::new(),
    })
}
