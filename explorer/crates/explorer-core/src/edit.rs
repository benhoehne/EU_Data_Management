//! Building operations (plan B6): typed edits, new fields, bulk PI entry.
//!
//! Everything is validated before it is queued (field ownership, type, choices, record exists),
//! `base_value_version` comes from the snapshot the user is looking at, and nothing here writes
//! outside the local queue file. Match operations are added in `matches.rs` (same `Editor`).

use std::collections::HashSet;

use rusqlite::Connection;
use serde::Serialize;
use serde_json::Value;
use uuid::Uuid;

use crate::changeset::{EntityType, FieldType, Operation};
use crate::error::{Error, Result};
use crate::fields::{
    encode_value, find_field, load_field_defs, parse_input, pi_field, stored_value, table_of,
    FieldDef,
};
use crate::matches::resolve_record;
use crate::pending::{EntryState, PendingEntry, PendingQueue};
use crate::record_team::TeamWorld;
use crate::teams::{edit_refusal_with, is_member_with, pending_team, team_label, teams_of};

fn edit<T>(message: impl Into<String>) -> Result<T> {
    Err(Error::Edit(message.into()))
}

/// What an edit did to the queue.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(tag = "outcome", rename_all = "snake_case")]
pub enum EditOutcome {
    Queued {
        entry_id: String,
    },
    /// Replaced the value of a pending, unsent change of the same cell.
    Replaced {
        entry_id: String,
    },
    /// The new value equals the current one: the pending change was dropped.
    Reverted,
    /// Nothing to do: the value already is what the user entered.
    Unchanged,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct BulkOutcome {
    pub queued: usize,
    pub replaced: usize,
    pub reverted: usize,
    pub unchanged: usize,
}

/// A row an `assign_team` was refused for (bulk assignment skips it and reports it).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct TeamRefusal {
    pub entity_id: String,
    pub reason: String,
}

/// What a (bulk) team assignment did to the queue (contract v1.8). Rows the user may not change
/// are skipped and listed in `refused`; the others are queued with ONE save.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct AssignOutcome {
    pub queued: usize,
    pub replaced: usize,
    pub reverted: usize,
    pub unchanged: usize,
    pub refused: Vec<TeamRefusal>,
}

/// Parameters of a new user field (plan D13).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct NewField {
    pub entity_type: EntityType,
    pub key: String,
    pub label: String,
    pub field_type: FieldType,
    pub is_match_key: bool,
    pub choices: Option<Vec<String>>,
    /// Contract v1.3: key of a team the user belongs to (`None` = global field).
    pub team: Option<String>,
    /// Contract v1.4: a personal field of the current user (exclusive with `team`).
    pub personal: bool,
}

/// One cell plan (pure; applied in one batch).
enum Plan {
    Add(Operation, Option<String>),
    Replace(String, Operation),
    Revert(String),
    Unchanged,
}

/// Editing session: a snapshot connection, the user's queue and the manifest seq of the
/// snapshot that is on screen.
pub struct Editor<'a> {
    pub conn: &'a Connection,
    pub queue: &'a mut PendingQueue,
    pub snapshot_seq: u64,
}

/// Field definitions of the snapshot plus those of pending `define_field` entries.
pub(crate) fn pending_field_defs(queue: &PendingQueue) -> Vec<FieldDef> {
    let mut defs: Vec<FieldDef> = queue
        .entries()
        .iter()
        .filter(|e| !matches!(e.state, EntryState::Conflict(_)))
        .filter_map(|e| match &e.operation {
            Operation::DefineField {
                field_id,
                entity_type,
                key,
                label,
                field_type,
                is_match_key,
                choices,
                team,
                personal,
            } => Some(FieldDef {
                id: field_id.clone(),
                entity_type: *entity_type,
                key: key.clone(),
                label: label.clone(),
                field_type: *field_type,
                is_match_key: *is_match_key,
                choices: choices.clone(),
                owner: "user".into(),
                archived: false,
                pending: true,
                team_key: team.clone(),
                // the owner of a pending personal field is the author of the queue
                owner_user: personal.then(|| crate::fsutil::sanitize_user(queue.user())),
                scope: None,
            }),
            _ => None,
        })
        .collect();
    for def in &mut defs {
        apply_pending_choices(def, queue);
    }
    defs
}

/// Values of pending `add_choices` entries (not in conflict) for one field, in queue order.
fn pending_added_choices<'q>(queue: &'q PendingQueue, field_id: &str) -> Vec<&'q String> {
    queue
        .entries()
        .iter()
        .filter(|e| !matches!(e.state, EntryState::Conflict(_)))
        .filter_map(|e| match &e.operation {
            Operation::AddChoices {
                field_id: f,
                choices,
            } if f == field_id => Some(choices.iter()),
            _ => None,
        })
        .flatten()
        .collect()
}

/// A choice field as it will be once the queued `add_choices` entries are ingested, so values
/// added in the same queue can be used by edits before the operator has ingested them.
pub(crate) fn apply_pending_choices(def: &mut FieldDef, queue: &PendingQueue) {
    if def.field_type != FieldType::Choice {
        return;
    }
    let mut choices = def.choices.take().unwrap_or_default();
    for added in pending_added_choices(queue, &def.id) {
        if !choices.contains(added) {
            choices.push(added.clone());
        }
    }
    def.choices = Some(choices);
}

pub(crate) fn lookup_field(
    conn: &Connection,
    queue: &PendingQueue,
    field_id: &str,
) -> Result<Option<FieldDef>> {
    if let Some(mut def) = find_field(conn, field_id)? {
        apply_pending_choices(&mut def, queue);
        return Ok(Some(def));
    }
    Ok(pending_field_defs(queue)
        .into_iter()
        .find(|d| d.id == field_id))
}

/// Pending `set_value` entries of one cell, in queue order.
pub(crate) fn cell_entries<'q>(
    queue: &'q PendingQueue,
    entity_id: &str,
    field_id: &str,
) -> Vec<&'q PendingEntry> {
    queue
        .entries()
        .iter()
        .filter(|e| {
            matches!(&e.operation, Operation::SetValue { entity_id: i, field_id: f, .. }
                if i == entity_id && f == field_id)
        })
        .collect()
}

fn set_value_parts(entry: &PendingEntry) -> Option<(u64, &Value)> {
    match &entry.operation {
        Operation::SetValue {
            base_value_version,
            value,
            ..
        } => Some((*base_value_version, value)),
        _ => None,
    }
}

impl<'a> Editor<'a> {
    pub fn new(conn: &'a Connection, queue: &'a mut PendingQueue, snapshot_seq: u64) -> Self {
        Self {
            conn,
            queue,
            snapshot_seq,
        }
    }

    /// Edit one value from the text of an input box (blank clears the value).
    pub fn set_value_from_input(
        &mut self,
        entity: EntityType,
        entity_id: &str,
        field_id: &str,
        input: &str,
    ) -> Result<EditOutcome> {
        let def = self.editable_field(entity, field_id)?;
        let value = parse_input(def.field_type, def.choices.as_deref(), input)?;
        self.set_value(entity, entity_id, field_id, value)
    }

    /// Edit one value (`Value::Null` clears it). Validated like the ingest validates.
    pub fn set_value(
        &mut self,
        entity: EntityType,
        entity_id: &str,
        field_id: &str,
        value: Value,
    ) -> Result<EditOutcome> {
        let outcome = self.set_values(entity, &[entity_id.to_string()], field_id, value)?;
        Ok(match (outcome.queued, outcome.replaced, outcome.reverted) {
            (1, _, _) => EditOutcome::Queued {
                entry_id: self
                    .queue
                    .entries()
                    .last()
                    .map(|e| e.id.clone())
                    .unwrap_or_default(),
            },
            (_, 1, _) => EditOutcome::Replaced {
                entry_id: self
                    .last_cell_entry(entity, entity_id, field_id)
                    .unwrap_or_default(),
            },
            (_, _, 1) => EditOutcome::Reverted,
            _ => EditOutcome::Unchanged,
        })
    }

    fn last_cell_entry(
        &self,
        entity: EntityType,
        entity_id: &str,
        field_id: &str,
    ) -> Option<String> {
        let id = resolve_record(self.conn, entity, entity_id).ok()??.id;
        cell_entries(self.queue, &id, field_id)
            .last()
            .map(|e| e.id.clone())
    }

    /// Bulk edit: the same value for many records, ONE queue save and (later) ONE changeset with
    /// one `set_value` per row. All or nothing: a row that cannot be edited fails the whole call
    /// and nothing is queued.
    pub fn set_values(
        &mut self,
        entity: EntityType,
        entity_ids: &[String],
        field_id: &str,
        value: Value,
    ) -> Result<BulkOutcome> {
        let def = self.editable_field(entity, field_id)?;
        let encoded = encode_value(def.field_type, def.choices.as_deref(), &value)?;
        let mut seen = HashSet::new();
        let mut remove = Vec::new();
        let mut replace = Vec::new();
        let mut add = Vec::new();
        let mut outcome = BulkOutcome::default();
        for given in entity_ids {
            let Some(resolved) = resolve_record(self.conn, entity, given)? else {
                return edit(format!("unknown {} {given}", table_of(entity)));
            };
            if !seen.insert(resolved.id.clone()) {
                continue;
            }
            // a user who edits a cell again supersedes an earlier conflict of that cell
            for entry in cell_entries(self.queue, &resolved.id, field_id) {
                if matches!(entry.state, EntryState::Conflict(_)) {
                    remove.push(entry.id.clone());
                }
            }
            match self.plan_cell(&def, &resolved.id, &value, encoded.as_deref())? {
                Plan::Add(op, base) => {
                    outcome.queued += 1;
                    add.push((op, base));
                }
                Plan::Replace(id, op) => {
                    outcome.replaced += 1;
                    replace.push((id, op));
                }
                Plan::Revert(id) => {
                    outcome.reverted += 1;
                    remove.push(id);
                }
                Plan::Unchanged => outcome.unchanged += 1,
            }
        }
        if !(remove.is_empty() && replace.is_empty() && add.is_empty()) {
            self.queue
                .apply_batch(&remove, replace, add, self.snapshot_seq)?;
        }
        Ok(outcome)
    }

    fn plan_cell(
        &self,
        def: &FieldDef,
        entity_id: &str,
        value: &Value,
        encoded: Option<&str>,
    ) -> Result<Plan> {
        let snap = if def.pending {
            crate::fields::StoredValue::none()
        } else {
            stored_value(self.conn, def.entity_type, entity_id, &def.id)?
        };
        let cell = cell_entries(self.queue, entity_id, &def.id);
        let live: Vec<&&PendingEntry> = cell
            .iter()
            .filter(|e| !matches!(e.state, EntryState::Conflict(_)))
            .collect();
        let unsent = live.iter().find(|e| e.state.is_unsent());
        // what is (about to be) stored before the user's new change
        let last_sent = live
            .iter()
            .rev()
            .find(|e| matches!(e.state, EntryState::Sent { .. }));
        let (base_version, current_text) = match last_sent.and_then(|e| set_value_parts(e)) {
            Some((base, sent_value)) => (
                base + 1,
                encode_value(def.field_type, def.choices.as_deref(), sent_value)?,
            ),
            None => (snap.version, snap.value.clone()),
        };
        let current_norm = current_text
            .as_deref()
            .map(str::trim)
            .filter(|t| !t.is_empty());
        let new_norm = encoded.map(str::trim).filter(|t| !t.is_empty());
        let same = current_norm == new_norm;
        let operation = |base: u64| Operation::SetValue {
            entity_type: def.entity_type,
            entity_id: entity_id.to_string(),
            field_id: def.id.clone(),
            base_value_version: base,
            value: value.clone(),
        };
        Ok(match unsent {
            Some(entry) if same => Plan::Revert(entry.id.clone()),
            Some(entry) => {
                let (base, _) = set_value_parts(entry).expect("set_value entry");
                Plan::Replace(entry.id.clone(), operation(base))
            }
            None if same => Plan::Unchanged,
            None => Plan::Add(operation(base_version), current_text),
        })
    }

    /// Team fields can only be changed by the members of the team (contract v1.3). A guard
    /// against mistakes: the ingest repeats the check with the author of the changeset.
    fn guard_team(&self, def: &FieldDef) -> Result<()> {
        match edit_refusal_with(self.conn, def, self.queue.user(), pending_team(self.queue))? {
            Some(reason) => edit(reason),
            None => Ok(()),
        }
    }

    /// The field must exist, be a non-archived user field of this entity type.
    fn editable_field(&self, entity: EntityType, field_id: &str) -> Result<FieldDef> {
        let Some(def) = lookup_field(self.conn, self.queue, field_id)? else {
            return edit("unknown field");
        };
        if def.owner != "user" {
            return edit("this is a portal field; it is read-only in the app");
        }
        if def.archived {
            return edit("this field is archived");
        }
        if def.entity_type != entity {
            return edit("this field belongs to another record type");
        }
        self.guard_team(&def)?;
        Ok(def)
    }

    /// Set the PI of many rows (bulk entry). Blank clears. One changeset, one `set_value` per row.
    pub fn set_pi(
        &mut self,
        entity: EntityType,
        entity_ids: &[String],
        pi_text: &str,
    ) -> Result<BulkOutcome> {
        let Some(def) = pi_field(self.conn, entity)? else {
            return edit("this snapshot has no PI field");
        };
        let value = parse_input(def.field_type, def.choices.as_deref(), pi_text)?;
        self.set_values(entity, entity_ids, &def.id, value)
    }

    /// Define a new field (plan D13). The field becomes active when the operator ingests it;
    /// until then it is usable for edits of the same queue (`FieldDef::pending`).
    pub fn define_field(&mut self, new: NewField) -> Result<String> {
        let key = new.key.trim().to_string();
        let label = new.label.trim().to_string();
        let choices = new
            .choices
            .map(|list| list.into_iter().map(|c| c.trim().to_string()).collect());
        let field_id = Uuid::now_v7().to_string();
        let operation = Operation::DefineField {
            field_id: field_id.clone(),
            entity_type: new.entity_type,
            key: key.clone(),
            label,
            field_type: new.field_type,
            is_match_key: new.is_match_key,
            choices,
            team: new.team.clone(),
            personal: new.personal,
        };
        operation.validate(0)?;
        if let Some(team) = new.team.as_deref() {
            let Some(label) = team_label(self.conn, team)? else {
                return edit(format!("unknown team '{team}'"));
            };
            if !is_member_with(self.conn, team, self.queue.user(), pending_team(self.queue))? {
                return edit(format!("only members of {label} can define fields for it"));
            }
        }
        if portal_columns(self.conn, new.entity_type)?.contains(&key) {
            return edit(format!(
                "'{key}' is the name of a portal column; pick another key"
            ));
        }
        let taken = load_field_defs(self.conn)?
            .into_iter()
            .chain(pending_field_defs(self.queue))
            .find(|d| d.entity_type == new.entity_type && d.key == key);
        if let Some(existing) = taken {
            return edit(if existing.archived {
                format!("the key '{key}' belongs to an archived field; ask the operator")
            } else {
                format!("a field with the key '{key}' already exists")
            });
        }
        self.queue
            .apply_batch(&[], Vec::new(), vec![(operation, None)], self.snapshot_seq)?;
        Ok(field_id)
    }

    /// Append dropdown values to a choice field (contract v1.2). Values the field has already
    /// (including pending ones) are skipped; returns the values that were queued (empty = there
    /// was nothing to add). Never removes or renames a value.
    pub fn add_choices(&mut self, field_id: &str, values: &[String]) -> Result<Vec<String>> {
        let Some(def) = lookup_field(self.conn, self.queue, field_id)? else {
            return edit("unknown field");
        };
        if def.owner != "user" {
            return edit("portal fields cannot get choices");
        }
        if def.archived {
            return edit("this field is archived");
        }
        if def.field_type != FieldType::Choice {
            return edit("only choice fields have choices");
        }
        self.guard_team(&def)?;
        let have: HashSet<&String> = def.choices.iter().flatten().collect();
        let mut seen: HashSet<String> = HashSet::new();
        let mut new = Vec::new();
        for value in values {
            let value = value.trim().to_string();
            if !have.contains(&value) && seen.insert(value.clone()) {
                new.push(value);
            }
        }
        if values.iter().all(|v| v.trim().is_empty()) {
            return edit("enter at least one value");
        }
        if new.is_empty() {
            return Ok(new);
        }
        let operation = Operation::AddChoices {
            field_id: def.id.clone(),
            choices: new.clone(),
        };
        operation.validate(0)?;
        self.queue
            .apply_batch(&[], Vec::new(), vec![(operation, None)], self.snapshot_seq)?;
        Ok(new)
    }

    /// Join a team (`Some(key)`, leaving any other) or leave every team (`None`); contract v1.6.
    /// Only teams of the snapshot (created by the operator) can be joined. The change is queued
    /// like any other and counts for the guard of the user's own edits at once (a queued join
    /// makes the team's fields editable, marked pending in the UI). Asking for the state the
    /// user is in already queues nothing; going back to the snapshot's state drops the queued
    /// change; a second choice before sending replaces the first.
    pub fn set_team(&mut self, team_key: Option<&str>) -> Result<EditOutcome> {
        if let Some(key) = team_key {
            if team_label(self.conn, key)?.is_none() {
                return edit(format!("unknown team '{key}'"));
            }
        }
        let operation = Operation::SetTeam {
            team_key: team_key.map(str::to_string),
        };
        operation.validate(0)?;
        let in_snapshot: Vec<String> = teams_of(self.conn, self.queue.user())?
            .into_iter()
            .map(|t| t.key)
            .collect();
        let snapshot_is_target = match team_key {
            Some(key) => in_snapshot == [key],
            None => in_snapshot.is_empty(),
        };
        let is_set_team = |e: &PendingEntry| matches!(e.operation, Operation::SetTeam { .. });
        let live: Vec<&PendingEntry> = self
            .queue
            .entries()
            .iter()
            .filter(|e| is_set_team(e) && !matches!(e.state, EntryState::Conflict(_)))
            .collect();
        match pending_team(self.queue) {
            Some(pending) if pending == team_key => return Ok(EditOutcome::Unchanged),
            None if snapshot_is_target => return Ok(EditOutcome::Unchanged),
            _ => {}
        }
        // a conflicting earlier attempt (unknown team) is superseded
        let stale: Vec<String> = self
            .queue
            .entries()
            .iter()
            .filter(|e| is_set_team(e) && matches!(e.state, EntryState::Conflict(_)))
            .map(|e| e.id.clone())
            .collect();
        // the newest queued entry can still be changed (nothing after it depends on it)
        let last_unsent = self
            .queue
            .entries()
            .last()
            .filter(|e| is_set_team(e) && e.state.is_unsent())
            .map(|e| e.id.clone());
        let only_one = live.len() == 1;
        let (mut remove, mut replace, mut add) = (stale, Vec::new(), Vec::new());
        let outcome = match last_unsent {
            Some(id) if only_one && snapshot_is_target => {
                remove.push(id);
                EditOutcome::Reverted
            }
            Some(id) => {
                replace.push((id.clone(), operation));
                EditOutcome::Replaced { entry_id: id }
            }
            None => {
                add.push((operation, None));
                EditOutcome::Queued {
                    entry_id: String::new(),
                }
            }
        };
        let ids = self
            .queue
            .apply_batch(&remove, replace, add, self.snapshot_seq)?;
        Ok(match (outcome, ids.into_iter().next()) {
            (EditOutcome::Queued { .. }, Some(entry_id)) => EditOutcome::Queued { entry_id },
            (other, _) => other,
        })
    }

    /// Assign records to a team (`Some(key)`) or release them (`None`), contract v1.8: ONE queue
    /// save and (later) ONE changeset file with one `assign_team` per row. The rules are the
    /// prediction rule of `contracts/schema.md` ([`TeamWorld::decide`]), judged on the state the
    /// operator will see: the snapshot plus the user's earlier queued assignments, with the
    /// user's own pending `set_team` counted as membership. A row the user may not change is
    /// skipped and reported in `refused` (nothing is queued for it); an unknown record or team
    /// fails the whole call. Asking for the state a record has already queues nothing (and drops
    /// a queued, unsent change back to it); a second choice before sending replaces the first.
    pub fn assign_teams(
        &mut self,
        entity: EntityType,
        entity_ids: &[String],
        team_key: Option<&str>,
    ) -> Result<AssignOutcome> {
        let probe = TeamWorld::load(self.conn)?;
        if let Some(key) = team_key {
            if !probe.is_known(key) {
                return edit(format!("unknown team '{key}'"));
            }
        }
        let pending = pending_team(self.queue);
        let user = self.queue.user().to_string();
        let mut seen = HashSet::new();
        let (mut remove, mut replace, mut add) = (Vec::new(), Vec::new(), Vec::new());
        let mut outcome = AssignOutcome::default();
        for given in entity_ids {
            let Some(resolved) = resolve_record(self.conn, entity, given)? else {
                return edit(format!("unknown {} {given}", table_of(entity)));
            };
            if !seen.insert(resolved.id.clone()) {
                continue;
            }
            let is_here = |e: &PendingEntry| {
                matches!(&e.operation, Operation::AssignTeam { entity_id, .. }
                    if *entity_id == resolved.id)
            };
            // a user who assigns a record again supersedes an earlier conflict of it
            for entry in self.queue.entries().iter().filter(|e| is_here(e)) {
                if matches!(entry.state, EntryState::Conflict(_)) {
                    remove.push(entry.id.clone());
                }
            }
            let unsent = self
                .queue
                .entries()
                .iter()
                .enumerate()
                .rfind(|(_, e)| is_here(e) && e.state.is_unsent());
            // the state the operator sees when this operation arrives: everything queued before it
            let limit = unsent.map_or(self.queue.len(), |(index, _)| index);
            let world = queue_world(self.conn, self.queue, limit)?;
            let own = world.own(entity, &resolved.id)?;
            let decision = world.decide(
                entity,
                &resolved.id,
                team_key,
                own.version,
                &user,
                pending,
            )?;
            match decision.status {
                "conflict" => outcome.refused.push(TeamRefusal {
                    entity_id: resolved.id.clone(),
                    reason: decision.reason.unwrap_or_default(),
                }),
                "applied" => {
                    let operation = Operation::AssignTeam {
                        entity_type: entity,
                        entity_id: resolved.id.clone(),
                        team_key: team_key.map(str::to_string),
                        base_version: own.version,
                    };
                    match unsent {
                        Some((_, entry)) => {
                            outcome.replaced += 1;
                            replace.push((entry.id.clone(), operation));
                        }
                        None => {
                            outcome.queued += 1;
                            add.push((operation, own.team_key.clone()));
                        }
                    }
                }
                // noop (and a stale base, which cannot happen here): the record already is so
                _ => match unsent {
                    Some((_, entry)) => {
                        outcome.reverted += 1;
                        remove.push(entry.id.clone());
                    }
                    None => outcome.unchanged += 1,
                },
            }
        }
        if !(remove.is_empty() && replace.is_empty() && add.is_empty()) {
            self.queue
                .apply_batch(&remove, replace, add, self.snapshot_seq)?;
        }
        Ok(outcome)
    }

    /// Archive a user field (hidden, values kept). The predefined `pi` cannot be archived.
    pub fn archive_field(&mut self, field_id: &str) -> Result<()> {
        let Some(def) = find_field(self.conn, field_id)? else {
            return edit("unknown field (only fields of the snapshot can be archived)");
        };
        if def.owner != "user" {
            return edit("portal fields cannot be archived");
        }
        if def.archived {
            return edit("this field is already archived");
        }
        if def.is_match_key && def.key == "pi" {
            return edit("the PI field cannot be archived");
        }
        self.guard_team(&def)?;
        let created_by_system = self
            .conn
            .query_row(
                "SELECT created_by FROM field_definitions WHERE id = ?1",
                [field_id],
                |r| r.get::<_, Option<String>>(0),
            )?
            .as_deref()
            == Some("system");
        if created_by_system {
            return edit("predefined fields cannot be archived");
        }
        self.queue.apply_batch(
            &[],
            Vec::new(),
            vec![(
                Operation::ArchiveField {
                    field_id: field_id.to_string(),
                },
                None,
            )],
            self.snapshot_seq,
        )?;
        Ok(())
    }
}

/// The team state the operator will see after the first `limit` entries of the queue: the
/// snapshot plus every live (not conflict, not held for the operator) queued `assign_team`.
pub(crate) fn queue_world<'c>(
    conn: &'c Connection,
    queue: &PendingQueue,
    limit: usize,
) -> Result<TeamWorld<'c>> {
    let mut world = TeamWorld::load(conn)?;
    for entry in queue.entries().iter().take(limit) {
        let live = match &entry.state {
            EntryState::Conflict(_) => false,
            EntryState::Sent { held, .. } => held.is_none(),
            _ => true,
        };
        if let (
            true,
            Operation::AssignTeam {
                entity_type,
                entity_id,
                team_key,
                ..
            },
        ) = (live, &entry.operation)
        {
            let version = world.own(*entity_type, entity_id)?.version + 1;
            world.set(*entity_type, entity_id, team_key.clone(), version);
        }
    }
    Ok(world)
}

/// Whether the entries `ids` may leave the queue (contract v1.6): a queued `set_team` cannot be dropped
/// while unsent edits behind it depend on the membership it gives (the ingest would answer them with a
/// conflict). The remaining entries are walked in queue order with the membership they will have, as
/// the ingest applies them. Other discards are never refused here.
pub fn check_discard(conn: &Connection, queue: &PendingQueue, ids: &[String]) -> Result<()> {
    let drops_team = queue
        .entries()
        .iter()
        .any(|e| ids.contains(&e.id) && matches!(e.operation, Operation::SetTeam { .. }));
    if !drops_team {
        return Ok(());
    }
    let user = queue.user();
    let mut pending: crate::teams::PendingTeam<'_> = None;
    let mut world = TeamWorld::load(conn)?;
    for entry in queue
        .entries()
        .iter()
        .filter(|e| !ids.contains(&e.id) && !matches!(e.state, EntryState::Conflict(_)))
    {
        let refusal = match &entry.operation {
            Operation::SetTeam { team_key } => {
                pending = Some(team_key.as_deref());
                None
            }
            Operation::SetValue { field_id, .. }
            | Operation::AddChoices { field_id, .. }
            | Operation::ArchiveField { field_id }
                if entry.state.is_unsent() =>
            {
                match lookup_field(conn, queue, field_id)? {
                    Some(def) => edit_refusal_with(conn, &def, user, pending)?,
                    None => None,
                }
            }
            Operation::DefineField {
                team: Some(team), ..
            } if entry.state.is_unsent() && !is_member_with(conn, team, user, pending)? => {
                Some(format!("only members of {team} can define fields for it"))
            }
            Operation::AssignTeam {
                entity_type,
                entity_id,
                team_key,
                ..
            } => {
                // walk the assignments with the membership they will have (contract v1.8)
                let version = world.own(*entity_type, entity_id)?.version;
                let decision = world.decide(
                    *entity_type,
                    entity_id,
                    team_key.as_deref(),
                    version,
                    user,
                    pending,
                )?;
                if decision.status == "applied" {
                    world.set(*entity_type, entity_id, team_key.clone(), version + 1);
                }
                match decision.status {
                    "conflict" if entry.state.is_unsent() => decision.reason,
                    _ => None,
                }
            }
            _ => None,
        };
        if let Some(reason) = refusal {
            return edit(format!(
                "This team change cannot be discarded while changes that depend on it are \
                 queued ({reason}). Discard those changes first."
            ));
        }
    }
    Ok(())
}

/// Column names of a record table (portal fields): user field keys may not collide with them.
fn portal_columns(conn: &Connection, entity: EntityType) -> Result<HashSet<String>> {
    let mut statement = conn.prepare(&format!("PRAGMA table_info({})", table_of(entity)))?;
    let names = statement.query_map([], |row| row.get::<_, String>(1))?;
    Ok(names.collect::<std::result::Result<_, _>>()?)
}
