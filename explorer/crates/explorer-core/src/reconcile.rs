//! After a new snapshot (plan B6, A5/A6): what became of the queue?
//!
//! `reconcile` reads `applied_changesets` (`status`, `results_json`) of the snapshot and
//!
//! * clears every entry whose operation the ingest applied (or found already in place),
//! * turns entries that the ingest marked `conflict` (or whose whole changeset was `rejected`)
//!   into conflict entries,
//! * keeps entries whose operation the ingest **held** for the operator (contract v1.5, result
//!   status `held`: a value-vs-value clash) as sent and counts them in `Reconciled::held`; they are
//!   not conflicts and not the author's to resolve. They are cleared once the snapshot's
//!   `held_operations` table says the operator resolved them (the outcome is in that table; see
//!   `held_status`). An app that predates this rule treats `held` like `applied`,
//! * checks entries that were not sent yet against the new snapshot and marks those that cannot
//!   apply any more (value changed by someone else, candidate decided elsewhere, merge already
//!   undone) as `Stale` conflicts instead of sending them into a certain conflict.
//!
//! `conflict_views` shows base / yours / current; `resolve_conflict` offers *re-apply on
//! current* (a new operation with the current base version) and *discard*. Nothing is ever
//! overwritten silently: a lost update needs the user's explicit action.

use rusqlite::{Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::changeset::{CandidateStatus, Decision, Operation};
use crate::edit::{cell_entries, lookup_field, queue_world};
use crate::error::{Error, Result};
use crate::fields::{encode_value, stored_text, stored_value, table_exists, FieldDef, StoredValue};
use crate::matches::{candidate, record_brief, resolve_record, CandidateView, RecordBrief};
use crate::pending::{
    now, ConflictInfo, ConflictOrigin, EntryState, HeldNote, HeldOutcome, PendingEntry,
    PendingQueue,
};
use crate::record_team::{TeamWorld, HELD_TEAM_MARKER};
use crate::teams::{edit_refusal_with, pending_team};

fn edit<T>(message: impl Into<String>) -> Result<T> {
    Err(Error::Edit(message.into()))
}

/// Summary of one `reconcile` run.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct Reconciled {
    /// Entries removed because the operation is in the snapshot now.
    pub cleared: usize,
    /// Entries newly marked as conflict by the ingest result.
    pub conflicts: usize,
    /// Entries newly marked as conflict because the snapshot shows they cannot apply.
    pub stale: usize,
    /// Sent entries whose changeset the operator has not ingested yet.
    pub waiting: usize,
    /// Sent entries the operator holds for a decision ("waiting for the operator", contract v1.5).
    pub held: usize,
}

#[derive(Deserialize)]
struct OpResult {
    op_index: usize,
    status: String,
    reason: Option<String>,
}

struct AppliedRow {
    status: String,
    reason: Option<String>,
    results: Vec<OpResult>,
}

fn applied_row(conn: &Connection, changeset_id: &str) -> Result<Option<AppliedRow>> {
    let found = conn
        .query_row(
            "SELECT status, reason, results_json FROM applied_changesets WHERE changeset_id = ?1",
            [changeset_id],
            |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, Option<String>>(1)?,
                    r.get::<_, Option<String>>(2)?,
                ))
            },
        )
        .optional()?;
    Ok(found.map(|(status, reason, results)| AppliedRow {
        status,
        reason,
        results: results
            .and_then(|j| serde_json::from_str(&j).ok())
            .unwrap_or_default(),
    }))
}

/// What the snapshot's `held_operations` row (contract v1.5) says about one held operation.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct HeldStatus {
    /// `open` (waiting for the operator) or `resolved`.
    pub status: String,
    /// `keep_held` (the author's value was applied), `keep_current` or `value` once resolved.
    pub decision: Option<String>,
    /// The value in the cell after the decision (stored text).
    pub resolved_value: Option<String>,
    pub decided_by: Option<String>,
    /// Who wrote the value now in the cell (`updated_by`), i.e. whose change the hold clashed
    /// with; `None` if unknown. May be `operator` after a decision.
    pub current_by: Option<String>,
}

/// The hold of operation `op_index` of `changeset_id`; `None` if the table is missing (older
/// snapshot) or has no such row.
pub fn held_status(
    conn: &Connection,
    changeset_id: &str,
    op_index: usize,
) -> Result<Option<HeldStatus>> {
    if !table_exists(conn, "held_operations")? {
        return Ok(None);
    }
    let found = conn
        .query_row(
            "SELECT status, decision, resolved_value, decided_by, entity_type, entity_id, \
             field_id FROM held_operations WHERE changeset_id = ?1 AND op_index = ?2",
            rusqlite::params![changeset_id, op_index as i64],
            |r| {
                Ok((
                    HeldStatus {
                        status: r.get(0)?,
                        decision: r.get(1)?,
                        resolved_value: r.get(2)?,
                        decided_by: r.get(3)?,
                        current_by: None,
                    },
                    [r.get::<_, String>(4)?, r.get(5)?, r.get(6)?],
                ))
            },
        )
        .optional()?;
    let Some((mut status, [entity_type, entity_id, field_id])) = found else {
        return Ok(None);
    };
    if field_id == HELD_TEAM_MARKER {
        // contract v1.8: a held team assignment; who set the team now is in `record_teams`
        status.current_by = TeamWorld::load(conn)?
            .stored(
                crate::fields::entity_type_from_db(&entity_type)
                    .unwrap_or(crate::changeset::EntityType::Proposal),
                &entity_id,
            )?
            .updated_by;
    } else if table_exists(conn, "entity_field_values")? {
        status.current_by = conn
            .query_row(
                "SELECT updated_by FROM entity_field_values \
                 WHERE entity_type = ?1 AND entity_id = ?2 AND field_id = ?3",
                [entity_type, entity_id, field_id],
                |r| r.get::<_, Option<String>>(0),
            )
            .optional()?
            .flatten();
    }
    Ok(Some(status))
}

enum Verdict {
    Cleared,
    /// Held for the operator (contract v1.5): not a conflict, not cleared until resolved.
    Held,
    Conflict(String, ConflictOrigin),
}

fn verdict_from_row(row: &AppliedRow, op_index: usize) -> Verdict {
    match row.status.as_str() {
        "applied" => Verdict::Cleared,
        "rejected" => Verdict::Conflict(
            row.reason
                .clone()
                .unwrap_or_else(|| "the operator rejected this changeset".into()),
            ConflictOrigin::Rejected,
        ),
        _ => match row.results.iter().find(|r| r.op_index == op_index) {
            Some(r) if r.status == "conflict" => Verdict::Conflict(
                r.reason.clone().unwrap_or_else(|| "conflict".into()),
                ConflictOrigin::Ingest,
            ),
            Some(r) if r.status == "held" => Verdict::Held,
            Some(_) => Verdict::Cleared, // applied / noop (and any status a later minor adds)
            None => Verdict::Conflict(
                "the operator recorded no result for this operation".into(),
                ConflictOrigin::Ingest,
            ),
        },
    }
}

fn conflict_state(
    reason: String,
    origin: ConflictOrigin,
    changeset_id: Option<&str>,
) -> EntryState {
    EntryState::Conflict(ConflictInfo {
        origin,
        reason,
        changeset_id: changeset_id.map(str::to_string),
        detected_at: now(),
    })
}

/// Apply what a (new) snapshot says to the queue; persists once. See the module docs.
pub fn reconcile(conn: &Connection, queue: &mut PendingQueue) -> Result<Reconciled> {
    let before = queue.entries().to_vec();
    let before_outcomes = queue.outcomes().to_vec();
    let result = reconcile_inner(conn, queue);
    match result {
        Ok(report) => {
            if queue.entries() != before.as_slice() || queue.outcomes() != before_outcomes {
                if let Err(error) = queue.save() {
                    *queue.entries_mut() = before;
                    *queue.outcomes_mut() = before_outcomes;
                    return Err(error);
                }
            }
            Ok(report)
        }
        Err(error) => {
            *queue.entries_mut() = before;
            *queue.outcomes_mut() = before_outcomes;
            Err(error)
        }
    }
}

fn reconcile_inner(conn: &Connection, queue: &mut PendingQueue) -> Result<Reconciled> {
    let mut report = Reconciled::default();
    let has_applied = table_exists(conn, "applied_changesets")?;

    // 1. results of changesets this queue wrote
    let mut remove: Vec<String> = Vec::new();
    let mut outcomes: Vec<HeldOutcome> = Vec::new();
    let user = queue.user().to_string();
    if has_applied {
        let mut rows: std::collections::HashMap<String, Option<AppliedRow>> = Default::default();
        let ids: Vec<String> = queue
            .entries()
            .iter()
            .filter_map(|e| e.state.changeset_id().map(str::to_string))
            .collect();
        for id in ids {
            if let std::collections::hash_map::Entry::Vacant(slot) = rows.entry(id.clone()) {
                slot.insert(applied_row(conn, &id)?);
            }
        }
        for entry in queue.entries_mut().iter_mut() {
            let (changeset_id, op_index) = match &entry.state {
                EntryState::Staged {
                    changeset_id,
                    op_index,
                    ..
                }
                | EntryState::Sent {
                    changeset_id,
                    op_index,
                    ..
                } => (changeset_id.clone(), *op_index),
                _ => continue,
            };
            match rows.get(&changeset_id).and_then(|r| r.as_ref()) {
                Some(row) => match verdict_from_row(row, op_index) {
                    Verdict::Cleared => {
                        remove.push(entry.id.clone());
                        report.cleared += 1;
                    }
                    Verdict::Held => {
                        let hold = held_status(conn, &changeset_id, op_index)?;
                        let other = hold
                            .as_ref()
                            .and_then(|h| h.current_by.clone())
                            .filter(|by| {
                                crate::teams::user_key(by) != crate::teams::user_key(&user)
                                    && by != "operator"
                            });
                        match hold {
                            Some(h) if h.status == "resolved" => {
                                outcomes.push(HeldOutcome {
                                    id: uuid::Uuid::now_v7().to_string(),
                                    operation: entry.operation.clone(),
                                    decision: h.decision.unwrap_or_else(|| "value".into()),
                                    resolved_value: h.resolved_value,
                                    decided_by: h.decided_by,
                                    other_author: other,
                                    noticed_at: now(),
                                });
                                remove.push(entry.id.clone());
                                report.cleared += 1;
                            }
                            // open, or a snapshot without the table: keep waiting
                            _ => {
                                if let EntryState::Sent { held, .. } = &mut entry.state {
                                    let since =
                                        held.as_ref().map(|h| h.since.clone()).unwrap_or_else(now);
                                    *held = Some(HeldNote {
                                        other_author: other,
                                        since,
                                    });
                                }
                                report.held += 1;
                            }
                        }
                    }
                    Verdict::Conflict(reason, origin) => {
                        entry.state = conflict_state(reason, origin, Some(&changeset_id));
                        report.conflicts += 1;
                    }
                },
                None => {
                    if matches!(entry.state, EntryState::Sent { .. }) {
                        report.waiting += 1;
                    }
                }
            }
        }
        queue.entries_mut().retain(|e| !remove.contains(&e.id));
        queue.outcomes_mut().extend(outcomes);
    } else {
        report.waiting = queue
            .entries()
            .iter()
            .filter(|e| matches!(e.state, EntryState::Sent { .. }))
            .count();
    }

    // 2. entries that were not sent yet: can they still apply to the new snapshot?
    let snapshot: Vec<PendingEntry> = queue.entries().to_vec();
    let mut drop_ids: Vec<String> = Vec::new();
    let mut new_states: Vec<(String, EntryState)> = Vec::new();
    for entry in snapshot.iter().filter(|e| e.state.is_unsent()) {
        match stale_check(conn, queue, entry)? {
            Stale::Fine => {}
            Stale::AlreadyDone => {
                drop_ids.push(entry.id.clone());
                report.cleared += 1;
            }
            Stale::Conflict(reason) => {
                new_states.push((
                    entry.id.clone(),
                    conflict_state(reason, ConflictOrigin::Stale, None),
                ));
                report.stale += 1;
            }
        }
    }
    for (id, state) in new_states {
        if let Some(entry) = queue.entries_mut().iter_mut().find(|e| e.id == id) {
            entry.state = state;
        }
    }
    queue.entries_mut().retain(|e| !drop_ids.contains(&e.id));
    Ok(report)
}

enum Stale {
    Fine,
    AlreadyDone,
    Conflict(String),
}

fn by_whom(who: &Option<String>) -> String {
    who.as_deref()
        .map(|w| format!(" by {w}"))
        .unwrap_or_default()
}

fn stale_check(conn: &Connection, queue: &PendingQueue, entry: &PendingEntry) -> Result<Stale> {
    match &entry.operation {
        Operation::SetValue {
            entity_type,
            entity_id,
            field_id,
            base_value_version,
            value,
        } => {
            // behind a sent change of the same cell the base is a prediction, not checkable yet
            if cell_entries(queue, entity_id, field_id)
                .iter()
                .any(|e| matches!(e.state, EntryState::Sent { .. }))
            {
                return Ok(Stale::Fine);
            }
            let Some(def) = lookup_field(conn, queue, field_id)? else {
                return Ok(Stale::Conflict("the field does not exist any more".into()));
            };
            if def.pending {
                return Ok(Stale::Fine);
            }
            if def.archived || def.owner != "user" {
                return Ok(Stale::Conflict("the field is archived".into()));
            }
            let Some(resolved) = resolve_record(conn, *entity_type, entity_id)? else {
                return Ok(Stale::Conflict("the record does not exist any more".into()));
            };
            let current = stored_value(conn, *entity_type, &resolved.id, field_id)?;
            if current.version == *base_value_version {
                return Ok(Stale::Fine);
            }
            let wanted = encode_value(def.field_type, def.choices.as_deref(), value)?;
            if current.value == wanted {
                return Ok(Stale::AlreadyDone);
            }
            Ok(Stale::Conflict(format!(
                "the value was changed{} since you edited it (version {} -> {})",
                by_whom(&current.updated_by),
                base_value_version,
                current.version
            )))
        }
        Operation::AssignTeam {
            entity_type,
            entity_id,
            team_key,
            base_version,
        } => {
            // behind a sent assignment of the same record the base is a prediction
            let sent_here = queue.entries().iter().any(|e| {
                matches!(e.state, EntryState::Sent { .. })
                    && matches!(&e.operation, Operation::AssignTeam { entity_id: i, .. }
                        if i == entity_id)
            });
            if sent_here {
                return Ok(Stale::Fine);
            }
            let Some(resolved) = resolve_record(conn, *entity_type, entity_id)? else {
                return Ok(Stale::Conflict("the record does not exist any more".into()));
            };
            let world = TeamWorld::load(conn)?;
            let own = world.stored(*entity_type, &resolved.id)?;
            if own.version == *base_version {
                return Ok(Stale::Fine);
            }
            if own.team_key == *team_key {
                return Ok(Stale::AlreadyDone);
            }
            if team_key.as_deref().is_some_and(|k| !world.is_known(k)) {
                return Ok(Stale::Conflict("the team does not exist any more".into()));
            }
            Ok(Stale::Conflict(format!(
                "the team of this record was changed{} since you assigned it (version {} -> {})",
                by_whom(&own.updated_by),
                base_version,
                own.version
            )))
        }
        Operation::DecideMatch { candidate_id, .. } => match candidate(conn, None, candidate_id)? {
            None => Ok(Stale::Conflict(
                "the candidate does not exist any more".into(),
            )),
            Some(c) if c.status == CandidateStatus::Open => Ok(Stale::Fine),
            Some(c) => Ok(Stale::Conflict(format!(
                "the candidate was already {}{}",
                format!("{:?}", c.status).to_lowercase(),
                by_whom(&c.decided_by)
            ))),
        },
        Operation::UndoMerge { merge_id } => {
            if !table_exists(conn, "merge_log")? {
                return Ok(Stale::Conflict("the merge does not exist".into()));
            }
            let undone: Option<Option<String>> = conn
                .query_row(
                    "SELECT undone_at FROM merge_log WHERE id = ?1",
                    [merge_id],
                    |r| r.get(0),
                )
                .optional()?;
            Ok(match undone {
                None => Stale::Conflict("the merge does not exist".into()),
                Some(Some(_)) => Stale::Conflict("the merge was already undone".into()),
                Some(None) => Stale::Fine,
            })
        }
        _ => Ok(Stale::Fine),
    }
}

// ----------------------------------------------------------------------------- the view

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ConflictKind {
    SetValue,
    DefineField,
    ArchiveField,
    AddChoices,
    DecideMatch,
    CreateMatch,
    UndoMerge,
    SetTeam,
    /// Contract v1.8: the team of a record (`record` and `yours` as the team key, `current`).
    AssignTeam,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ConflictAction {
    /// Queue the same value again, based on the current version (set_value only).
    ReapplyOnCurrent,
    /// Forget the change.
    Discard,
}

/// The value as it is in the newest snapshot.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct CurrentValue {
    pub value: Option<String>,
    pub version: u64,
    pub updated_by: Option<String>,
    pub updated_at: Option<String>,
}

impl From<StoredValue> for CurrentValue {
    fn from(v: StoredValue) -> Self {
        Self {
            value: v.value,
            version: v.version,
            updated_by: v.updated_by,
            updated_at: v.updated_at,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ConflictView {
    pub entry_id: String,
    pub kind: ConflictKind,
    pub origin: ConflictOrigin,
    pub reason: String,
    pub changeset_id: Option<String>,
    pub detected_at: String,
    /// set_value: the record and field.
    pub record: Option<RecordBrief>,
    pub field: Option<FieldDef>,
    /// set_value: what the user saw when editing.
    pub base: Option<String>,
    /// set_value: what the user wanted.
    pub yours: Option<String>,
    /// set_value: what the snapshot has now.
    pub current: Option<CurrentValue>,
    /// match operations: the candidate (with its current status) and the user's decision.
    pub candidate: Option<CandidateView>,
    pub decision: Option<Decision>,
    pub actions: Vec<ConflictAction>,
}

/// All conflicts of the queue with base / yours / current, for the Conflicts view.
pub fn conflict_views(conn: &Connection, queue: &PendingQueue) -> Result<Vec<ConflictView>> {
    let mut views = Vec::new();
    for entry in queue.conflicts() {
        let EntryState::Conflict(info) = &entry.state else {
            continue;
        };
        let mut view = ConflictView {
            entry_id: entry.id.clone(),
            kind: ConflictKind::SetValue,
            origin: info.origin,
            reason: info.reason.clone(),
            changeset_id: info.changeset_id.clone(),
            detected_at: info.detected_at.clone(),
            record: None,
            field: None,
            base: None,
            yours: None,
            current: None,
            candidate: None,
            decision: None,
            actions: vec![ConflictAction::Discard],
        };
        match &entry.operation {
            Operation::SetValue {
                entity_type,
                entity_id,
                field_id,
                value,
                ..
            } => {
                view.kind = ConflictKind::SetValue;
                let resolved = resolve_record(conn, *entity_type, entity_id)?
                    .map(|r| r.id)
                    .unwrap_or_else(|| entity_id.clone());
                view.record = record_brief(conn, *entity_type, &resolved)?;
                view.field = lookup_field(conn, queue, field_id)?;
                view.base = entry.base_value.clone();
                view.yours = stored_text(value);
                view.current = Some(stored_value(conn, *entity_type, &resolved, field_id)?.into());
                // not offered for a field of a team the user is not in (contract v1.3): the
                // re-applied edit would only conflict again
                let may_edit = match view.field.as_ref() {
                    Some(f) if f.is_editable() => {
                        edit_refusal_with(conn, f, queue.user(), pending_team(queue))?.is_none()
                    }
                    _ => false,
                };
                if may_edit {
                    view.actions.insert(0, ConflictAction::ReapplyOnCurrent);
                }
            }
            Operation::DecideMatch {
                candidate_id,
                decision,
                ..
            } => {
                view.kind = ConflictKind::DecideMatch;
                view.decision = Some(*decision);
                view.candidate = candidate(conn, Some(queue), candidate_id)?;
            }
            Operation::CreateMatch { .. } => view.kind = ConflictKind::CreateMatch,
            Operation::UndoMerge { .. } => view.kind = ConflictKind::UndoMerge,
            Operation::SetTeam { .. } => view.kind = ConflictKind::SetTeam,
            Operation::AssignTeam {
                entity_type,
                entity_id,
                team_key,
                ..
            } => {
                view.kind = ConflictKind::AssignTeam;
                let resolved = resolve_record(conn, *entity_type, entity_id)?
                    .map(|r| r.id)
                    .unwrap_or_else(|| entity_id.clone());
                view.record = record_brief(conn, *entity_type, &resolved)?;
                view.base = entry.base_value.clone();
                view.yours = team_key.clone();
                let world = TeamWorld::load(conn)?;
                let own = world.stored(*entity_type, &resolved)?;
                view.current = Some(CurrentValue {
                    value: own.team_key.clone(),
                    version: own.version,
                    updated_by: own.updated_by.clone(),
                    updated_at: own.updated_at.clone(),
                });
                // offered only when it would apply now (the user may change the team today)
                let world = queue_world(conn, queue, queue.len())?;
                let decision = world.decide(
                    *entity_type,
                    &resolved,
                    team_key.as_deref(),
                    own.version,
                    queue.user(),
                    pending_team(queue),
                )?;
                if decision.status == "applied" {
                    view.actions.insert(0, ConflictAction::ReapplyOnCurrent);
                }
            }
            Operation::DefineField { field_id, .. } => {
                view.kind = ConflictKind::DefineField;
                view.field = lookup_field(conn, queue, field_id)?;
            }
            Operation::ArchiveField { .. } => view.kind = ConflictKind::ArchiveField,
            Operation::AddChoices { field_id, .. } => {
                view.kind = ConflictKind::AddChoices;
                view.field = lookup_field(conn, queue, field_id)?;
            }
        }
        views.push(view);
    }
    Ok(views)
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Resolution {
    Discarded,
    /// The current value already is what the user wanted; nothing left to do.
    AlreadyCurrent,
    /// A new operation with the current base version is queued (same entry id).
    Requeued,
}

/// Resolve one conflict. `snapshot_seq` is the manifest seq of the snapshot on screen.
pub fn resolve_conflict(
    conn: &Connection,
    queue: &mut PendingQueue,
    entry_id: &str,
    action: ConflictAction,
    snapshot_seq: u64,
) -> Result<Resolution> {
    let Some(entry) = queue.get(entry_id).cloned() else {
        return edit("unknown pending entry");
    };
    if !matches!(entry.state, EntryState::Conflict(_)) {
        return edit("this entry is not a conflict");
    }
    if action == ConflictAction::Discard {
        // undoable for a moment (`undo_discard`): the entry is kept in memory, not in any file
        queue.remove_undoable(&[entry.id])?;
        return Ok(Resolution::Discarded);
    }
    if let Operation::AssignTeam {
        entity_type,
        entity_id,
        team_key,
        ..
    } = &entry.operation
    {
        let Some(resolved) = resolve_record(conn, *entity_type, entity_id)? else {
            return edit("the record does not exist any more");
        };
        let world = queue_world(conn, queue, queue.len())?;
        let own = world.own(*entity_type, &resolved.id)?;
        let decision = world.decide(
            *entity_type,
            &resolved.id,
            team_key.as_deref(),
            own.version,
            queue.user(),
            pending_team(queue),
        )?;
        match decision.status {
            "noop" => {
                queue.remove(&[entry.id])?;
                return Ok(Resolution::AlreadyCurrent);
            }
            "applied" => {}
            _ => return edit(decision.reason.unwrap_or_else(|| "cannot assign".into())),
        }
        let before = queue.entries().to_vec();
        if let Some(target) = queue.entries_mut().iter_mut().find(|e| e.id == entry.id) {
            target.operation = Operation::AssignTeam {
                entity_type: *entity_type,
                entity_id: resolved.id.clone(),
                team_key: team_key.clone(),
                base_version: own.version,
            };
            target.base_value = own.team_key.clone();
            target.base_snapshot_seq = snapshot_seq;
            target.state = EntryState::Queued;
            target.queued_at = now();
        }
        if let Err(error) = queue.save() {
            *queue.entries_mut() = before;
            return Err(error);
        }
        return Ok(Resolution::Requeued);
    }
    let Operation::SetValue {
        entity_type,
        entity_id,
        field_id,
        value,
        ..
    } = &entry.operation
    else {
        return edit("only edits of a value can be re-applied; discard this change instead");
    };
    let Some(def) = lookup_field(conn, queue, field_id)? else {
        return edit("the field does not exist any more");
    };
    if !def.is_editable() {
        return edit("the field is archived; discard this change");
    }
    if let Some(reason) = edit_refusal_with(conn, &def, queue.user(), pending_team(queue))? {
        return edit(reason);
    }
    let Some(resolved) = resolve_record(conn, *entity_type, entity_id)? else {
        return edit("the record does not exist any more");
    };
    let others = cell_entries(queue, &resolved.id, field_id)
        .into_iter()
        .any(|e| e.id != entry.id && !matches!(e.state, EntryState::Conflict(_)));
    if others {
        return edit("this value was edited again; discard the conflict");
    }
    let current = stored_value(conn, *entity_type, &resolved.id, field_id)?;
    let wanted = encode_value(def.field_type, def.choices.as_deref(), value)?;
    if current.value == wanted {
        queue.remove(&[entry.id])?;
        return Ok(Resolution::AlreadyCurrent);
    }
    let before = queue.entries().to_vec();
    if let Some(target) = queue.entries_mut().iter_mut().find(|e| e.id == entry.id) {
        target.operation = Operation::SetValue {
            entity_type: *entity_type,
            entity_id: resolved.id.clone(),
            field_id: field_id.clone(),
            base_value_version: current.version,
            value: value.clone(),
        };
        target.base_value = current.value.clone();
        target.base_snapshot_seq = snapshot_seq;
        target.state = EntryState::Queued;
        target.queued_at = now();
    }
    if let Err(error) = queue.save() {
        *queue.entries_mut() = before;
        return Err(error);
    }
    Ok(Resolution::Requeued)
}

/// Value of a conflict entry as JSON (for callers that want the typed value).
pub fn yours_json(entry: &PendingEntry) -> Option<&Value> {
    match &entry.operation {
        Operation::SetValue { value, .. } => Some(value),
        _ => None,
    }
}
