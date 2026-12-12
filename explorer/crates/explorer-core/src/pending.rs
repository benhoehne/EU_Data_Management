//! The local pending queue (plan B6): edits and match decisions of one user that have not been
//! applied by the operator yet.
//!
//! Life of an entry: `Queued` -> (flush) `Staged` -> `Sent` -> cleared by `reconcile` when the
//! next snapshot lists the changeset in `applied_changesets`, or turned into a `Conflict`.
//!
//! * The queue file lives in the app data directory (path passed in) and is replaced
//!   atomically (temp + rename) after every change, so it survives crashes and restarts.
//! * `flush` is retry-safe. Before anything is written the batch gets its changeset id and
//!   creation time and the queue is saved (`Staged`); a failed write (folder unreachable) leaves
//!   the entries staged, and the retry writes the same changeset id again (the file name is the
//!   id, ingest is idempotent on it).
//! * The only thing ever written into the shared folder is the changeset file below
//!   `inbox/<user>/` (`changeset::write_to_inbox`).

use std::path::{Path, PathBuf};

use chrono::{SecondsFormat, Utc};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::changeset::{
    inbox_dir, write_to_inbox, Changeset, Operation, MAX_AUTHOR_LEN, MAX_OPERATIONS,
};
use crate::error::{Error, IoContext, Result};
use crate::fsutil::{atomic_write, sanitize_user};

pub const QUEUE_FORMAT: u32 = 1;

pub(crate) fn now() -> String {
    Utc::now().to_rfc3339_opts(SecondsFormat::Secs, true)
}

/// Why an entry could not be applied.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ConflictOrigin {
    /// The ingest answered `conflict` for this operation.
    Ingest,
    /// The whole changeset was `rejected` by the ingest.
    Rejected,
    /// A newer snapshot shows that the operation cannot apply; it was never sent.
    Stale,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ConflictInfo {
    pub origin: ConflictOrigin,
    pub reason: String,
    pub changeset_id: Option<String>,
    pub detected_at: String,
}

/// A sent change the operator holds for a decision (contract v1.5).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct HeldNote {
    /// Whose value it clashed with, when the snapshot says (never the user themself).
    #[serde(default)]
    pub other_author: Option<String>,
    /// The snapshot first showing the hold was reconciled at this time.
    pub since: String,
}

/// What the operator decided about a held change of this user; shown once, then dismissed.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct HeldOutcome {
    /// Local id (UUIDv7).
    pub id: String,
    /// The change the user made.
    pub operation: Operation,
    /// `keep_held` (the user's value was applied), `keep_current` or `value`.
    pub decision: String,
    /// What the cell holds now (stored text, `None` = blank).
    pub resolved_value: Option<String>,
    pub decided_by: Option<String>,
    pub other_author: Option<String>,
    /// When the app noticed the decision.
    pub noticed_at: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum EntryState {
    /// Waiting for the next flush.
    Queued,
    /// Assigned to a changeset that is not (known to be) written yet.
    Staged {
        changeset_id: String,
        op_index: usize,
        created_at: String,
    },
    /// Written to `inbox/<user>/`; waiting for the operator's ingest.
    Sent {
        changeset_id: String,
        op_index: usize,
        sent_at: String,
        /// Contract v1.5: the ingest held this operation for the operator (value clash). The entry
        /// stays `Sent`; this is a display note set and cleared by `reconcile`.
        #[serde(default, skip_serializing_if = "Option::is_none")]
        held: Option<HeldNote>,
    },
    Conflict(ConflictInfo),
}

impl EntryState {
    pub fn is_unsent(&self) -> bool {
        matches!(self, EntryState::Queued | EntryState::Staged { .. })
    }
    pub fn changeset_id(&self) -> Option<&str> {
        match self {
            EntryState::Staged { changeset_id, .. } | EntryState::Sent { changeset_id, .. } => {
                Some(changeset_id)
            }
            _ => None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PendingEntry {
    /// Local id (UUIDv7); not part of the contract.
    pub id: String,
    pub queued_at: String,
    /// Manifest seq of the snapshot the user saw when making the change.
    pub base_snapshot_seq: u64,
    /// For `set_value`: the stored text the user saw (the "base" of a conflict).
    #[serde(default)]
    pub base_value: Option<String>,
    pub operation: Operation,
    pub state: EntryState,
}

/// What `flush` wrote.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct WrittenChangeset {
    pub changeset_id: String,
    pub path: PathBuf,
    pub operations: usize,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct FlushReport {
    pub written: Vec<WrittenChangeset>,
}

#[derive(Serialize, Deserialize)]
struct QueueFile {
    format: u32,
    user: String,
    entries: Vec<PendingEntry>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    outcomes: Vec<HeldOutcome>,
}

pub struct PendingQueue {
    path: PathBuf,
    user: String,
    entries: Vec<PendingEntry>,
    outcomes: Vec<HeldOutcome>,
    /// The entries of the last `remove_undoable` with their queue positions: a short-lived undo
    /// buffer in memory only (never written to the queue file, never to the shared folder).
    last_removed: Option<Vec<(usize, PendingEntry)>>,
}

impl PendingQueue {
    /// File of one user below the app data directory.
    pub fn file_for(dir: &Path, user: &str) -> PathBuf {
        dir.join(format!("pending-{}.json", sanitize_user(user)))
    }

    /// Open (or start) the queue of `user`. A damaged file is an error, never silently replaced.
    pub fn open(dir: &Path, user: &str) -> Result<Self> {
        // the user name becomes the changeset `author`; refuse one the contract would refuse at
        // every flush (settings.rs already reduces names to short ASCII)
        let author_len = user.chars().count();
        if author_len == 0
            || author_len > MAX_AUTHOR_LEN
            || user
                .chars()
                .any(|c| c.is_control() || "\\/:*?\"<>|".contains(c))
        {
            return Err(Error::Edit(
                "the user name must have 1 to 40 characters without / \\ : * ? \" < > | \
                 or control characters"
                    .into(),
            ));
        }
        let path = Self::file_for(dir, user);
        let (entries, outcomes) = match std::fs::read(&path) {
            Ok(bytes) => {
                let file: QueueFile =
                    serde_json::from_slice(&bytes).map_err(|source| Error::Json {
                        what: format!("pending queue {}", path.display()),
                        source,
                    })?;
                if file.format != QUEUE_FORMAT {
                    return Err(Error::UnsupportedFormat {
                        what: "pending queue".into(),
                        found: file.format,
                    });
                }
                (file.entries, file.outcomes)
            }
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => (Vec::new(), Vec::new()),
            Err(error) => {
                return Err(Error::Io {
                    context: format!("read {}", path.display()),
                    source: error,
                })
            }
        };
        Ok(Self {
            path,
            user: user.to_string(),
            entries,
            outcomes,
            last_removed: None,
        })
    }

    pub fn user(&self) -> &str {
        &self.user
    }
    pub fn path(&self) -> &Path {
        &self.path
    }
    pub fn entries(&self) -> &[PendingEntry] {
        &self.entries
    }
    pub fn len(&self) -> usize {
        self.entries.len()
    }
    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }
    pub fn get(&self, id: &str) -> Option<&PendingEntry> {
        self.entries.iter().find(|e| e.id == id)
    }
    /// Entries that still have to be written (`Queued` or `Staged`).
    pub fn unsent(&self) -> impl Iterator<Item = &PendingEntry> {
        self.entries.iter().filter(|e| e.state.is_unsent())
    }
    pub fn conflicts(&self) -> impl Iterator<Item = &PendingEntry> {
        self.entries
            .iter()
            .filter(|e| matches!(e.state, EntryState::Conflict(_)))
    }

    /// Decisions on held changes not yet dismissed by the user (shown once).
    pub fn outcomes(&self) -> &[HeldOutcome] {
        &self.outcomes
    }

    pub(crate) fn outcomes_mut(&mut self) -> &mut Vec<HeldOutcome> {
        &mut self.outcomes
    }

    /// The user has seen the decisions: forget them. Returns how many were cleared.
    pub fn dismiss_outcomes(&mut self) -> Result<usize> {
        let before = std::mem::take(&mut self.outcomes);
        if !before.is_empty() {
            if let Err(error) = self.save() {
                self.outcomes = before;
                return Err(error);
            }
        }
        Ok(before.len())
    }

    pub(crate) fn entries_mut(&mut self) -> &mut Vec<PendingEntry> {
        &mut self.entries
    }

    pub(crate) fn save(&self) -> Result<()> {
        let file = QueueFile {
            format: QUEUE_FORMAT,
            user: self.user.clone(),
            entries: self.entries.clone(),
            outcomes: self.outcomes.clone(),
        };
        let json = serde_json::to_vec_pretty(&file).map_err(|source| Error::Json {
            what: "pending queue".into(),
            source,
        })?;
        atomic_write(&self.path, &json)
    }

    fn new_entry(
        operation: Operation,
        base_snapshot_seq: u64,
        base_value: Option<String>,
    ) -> PendingEntry {
        PendingEntry {
            id: Uuid::now_v7().to_string(),
            queued_at: now(),
            base_snapshot_seq,
            base_value,
            operation,
            state: EntryState::Queued,
        }
    }

    /// Validate the operation against the contract and append it; returns the entry id.
    pub fn add(
        &mut self,
        operation: Operation,
        base_snapshot_seq: u64,
        base_value: Option<String>,
    ) -> Result<String> {
        let ids = self.add_many(vec![(operation, base_value)], base_snapshot_seq)?;
        Ok(ids.into_iter().next().expect("one id"))
    }

    /// Append several operations with one save (all or nothing).
    pub fn add_many(
        &mut self,
        operations: Vec<(Operation, Option<String>)>,
        base_snapshot_seq: u64,
    ) -> Result<Vec<String>> {
        for (index, (operation, _)) in operations.iter().enumerate() {
            operation.validate(index)?;
        }
        let before = self.entries.len();
        let mut ids = Vec::new();
        for (operation, base_value) in operations {
            let entry = Self::new_entry(operation, base_snapshot_seq, base_value);
            ids.push(entry.id.clone());
            self.entries.push(entry);
        }
        if let Err(error) = self.save() {
            self.entries.truncate(before);
            return Err(error);
        }
        Ok(ids)
    }

    /// Remove entries by id (conflict discard, undo of an edit). Returns how many were removed.
    pub fn remove(&mut self, ids: &[String]) -> Result<usize> {
        let before = self.entries.clone();
        let touched = self.staged_batches_of(ids);
        self.entries.retain(|e| !ids.contains(&e.id));
        self.unstage(&touched);
        let removed = before.len() - self.entries.len();
        if removed > 0 {
            if let Err(error) = self.save() {
                self.entries = before;
                return Err(error);
            }
        }
        Ok(removed)
    }

    /// Like `remove`, and remembers the removed entries (exact copies and their positions) so that
    /// `undo_remove` can bring them back. Only the latest removal is kept. Local queue only.
    pub fn remove_undoable(&mut self, ids: &[String]) -> Result<usize> {
        let taken: Vec<(usize, PendingEntry)> = self
            .entries
            .iter()
            .enumerate()
            .filter(|(_, e)| ids.contains(&e.id))
            .map(|(i, e)| (i, e.clone()))
            .collect();
        let removed = self.remove(ids)?;
        if removed > 0 {
            self.last_removed = Some(taken);
        }
        Ok(removed)
    }

    /// Put the entries of the last `remove_undoable` back, with the same ids, states and base
    /// values, at their old positions (clamped to the queue length). Returns their ids.
    /// Refuses (and keeps the buffer) if an id is back in the queue meanwhile.
    pub fn undo_remove(&mut self) -> Result<Vec<String>> {
        let Some(taken) = self.last_removed.take() else {
            return Err(Error::Edit("there is nothing to undo".into()));
        };
        if taken
            .iter()
            .any(|(_, e)| self.entries.iter().any(|x| x.id == e.id))
        {
            self.last_removed = Some(taken);
            return Err(Error::Edit("this change is already in the queue".into()));
        }
        let before = self.entries.clone();
        for (index, entry) in &taken {
            let at = (*index).min(self.entries.len());
            self.entries.insert(at, entry.clone());
        }
        if let Err(error) = self.save() {
            self.entries = before;
            self.last_removed = Some(taken);
            return Err(error);
        }
        Ok(taken.into_iter().map(|(_, e)| e.id).collect())
    }

    /// Apply a planned change set with ONE save, all or nothing: remove entries, replace the
    /// operation of unsent entries (the user edited the same cell again), append new ones.
    /// Returns the ids of the appended entries.
    pub(crate) fn apply_batch(
        &mut self,
        remove: &[String],
        replace: Vec<(String, Operation)>,
        add: Vec<(Operation, Option<String>)>,
        base_snapshot_seq: u64,
    ) -> Result<Vec<String>> {
        for (index, op) in replace
            .iter()
            .map(|(_, o)| o)
            .chain(add.iter().map(|(o, _)| o))
            .enumerate()
        {
            op.validate(index)?;
        }
        let before = self.entries.clone();
        let mut touched_ids: Vec<String> = remove.to_vec();
        touched_ids.extend(replace.iter().map(|(id, _)| id.clone()));
        let touched = self.staged_batches_of(&touched_ids);
        self.entries.retain(|e| !remove.contains(&e.id));
        for (id, operation) in replace {
            match self.entries.iter_mut().find(|e| e.id == id) {
                Some(entry) if entry.state.is_unsent() => entry.operation = operation,
                _ => {
                    self.entries = before;
                    return Err(Error::Edit("this change was already sent".into()));
                }
            }
        }
        self.unstage(&touched);
        let mut ids = Vec::new();
        for (operation, base_value) in add {
            let entry = Self::new_entry(operation, base_snapshot_seq, base_value);
            ids.push(entry.id.clone());
            self.entries.push(entry);
        }
        if let Err(error) = self.save() {
            self.entries = before;
            return Err(error);
        }
        Ok(ids)
    }

    /// Changeset ids of the staged batches that contain one of `ids`.
    fn staged_batches_of(&self, ids: &[String]) -> Vec<String> {
        let mut batches: Vec<String> = Vec::new();
        for entry in self.entries.iter().filter(|e| ids.contains(&e.id)) {
            if let EntryState::Staged { changeset_id, .. } = &entry.state {
                if !batches.contains(changeset_id) {
                    batches.push(changeset_id.clone());
                }
            }
        }
        batches
    }

    /// A staged batch whose content changes must not be written under its old id any more:
    /// its remaining entries go back to `Queued` and get a fresh batch at the next flush.
    fn unstage(&mut self, batches: &[String]) {
        for entry in self.entries.iter_mut() {
            if matches!(&entry.state, EntryState::Staged { changeset_id, .. } if batches.contains(changeset_id))
            {
                entry.state = EntryState::Queued;
            }
        }
    }

    /// Write everything unsent as changesets (normally exactly one) to `inbox/<user>/`.
    ///
    /// Folder unreachable (or any write error): returns the error, keeps every entry (as
    /// `Staged`), and a later call writes the same changeset ids. Nothing is written outside
    /// `inbox/<user>/`.
    pub fn flush(&mut self, shared_root: &Path, app_version: &str) -> Result<FlushReport> {
        self.stage()?;
        let mut ids: Vec<String> = Vec::new();
        for entry in self.unsent() {
            if let EntryState::Staged { changeset_id, .. } = &entry.state {
                if !ids.contains(changeset_id) {
                    ids.push(changeset_id.clone());
                }
            }
        }
        let mut report = FlushReport::default();
        for changeset_id in ids {
            let mut members: Vec<&PendingEntry> = self
                .entries
                .iter()
                .filter(|e| matches!(&e.state, EntryState::Staged { changeset_id: c, .. } if *c == changeset_id))
                .collect();
            members.sort_by_key(|e| match &e.state {
                EntryState::Staged { op_index, .. } => *op_index,
                _ => usize::MAX,
            });
            let created_at = match &members[0].state {
                EntryState::Staged { created_at, .. } => created_at.clone(),
                _ => now(),
            };
            let base_seq = members
                .iter()
                .map(|e| e.base_snapshot_seq)
                .min()
                .unwrap_or(0);
            let mut changeset = Changeset::new(
                &self.user,
                app_version,
                base_seq,
                members.iter().map(|e| e.operation.clone()).collect(),
            );
            changeset.changeset_id = changeset_id.clone();
            changeset.created_at = created_at;
            let operations = changeset.operations.len();
            // crash window: written earlier, but the `Sent` mark was never saved
            let existing = inbox_dir(shared_root, &self.user).join(format!("{changeset_id}.json"));
            let path = if existing.is_file() {
                existing
            } else {
                write_to_inbox(shared_root, &self.user, &changeset)?
            };
            // renumber to the order of the file that was just written
            let sent_at = now();
            let order: Vec<String> = members.iter().map(|e| e.id.clone()).collect();
            for (index, id) in order.iter().enumerate() {
                if let Some(entry) = self.entries.iter_mut().find(|e| &e.id == id) {
                    entry.state = EntryState::Sent {
                        changeset_id: changeset_id.clone(),
                        op_index: index,
                        sent_at: sent_at.clone(),
                        held: None,
                    };
                }
            }
            self.save()?;
            report.written.push(WrittenChangeset {
                changeset_id,
                path,
                operations,
            });
        }
        Ok(report)
    }

    /// Give every `Queued` entry a changeset id and persist, so a failed write can be retried
    /// with the same id.
    fn stage(&mut self) -> Result<()> {
        let queued: Vec<usize> = self
            .entries
            .iter()
            .enumerate()
            .filter(|(_, e)| e.state == EntryState::Queued)
            .map(|(i, _)| i)
            .collect();
        if queued.is_empty() {
            return Ok(());
        }
        let before = self.entries.clone();
        let created_at = now();
        // Contract v1.8: apps before it cannot parse a changeset that contains `assign_team` and
        // would skip the WHOLE file, so these operations get changesets of their own. Runs of the
        // same kind stay together in queue order, and the ids are generated in that order, so the
        // ingest order (`created_at`, `changeset_id`) is the queue order.
        let is_assign =
            |index: &usize| matches!(self.entries[*index].operation, Operation::AssignTeam { .. });
        let mut runs: Vec<Vec<usize>> = Vec::new();
        for index in queued {
            match runs.last_mut() {
                Some(run) if is_assign(&run[0]) == is_assign(&index) => run.push(index),
                _ => runs.push(vec![index]),
            }
        }
        for run in runs {
            for chunk in run.chunks(MAX_OPERATIONS) {
                let changeset_id = Uuid::now_v7().to_string();
                for (op_index, index) in chunk.iter().enumerate() {
                    self.entries[*index].state = EntryState::Staged {
                        changeset_id: changeset_id.clone(),
                        op_index,
                        created_at: created_at.clone(),
                    };
                }
            }
        }
        if let Err(error) = self.save() {
            self.entries = before;
            return Err(error);
        }
        Ok(())
    }

    /// Delete the queue file (sign-out / reset). Never touches the shared folder.
    pub fn delete_file(self) -> Result<()> {
        match std::fs::remove_file(&self.path) {
            Ok(()) => Ok(()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
            Err(e) => Err(e).ctx(|| format!("delete {}", self.path.display())),
        }
    }
}

#[cfg(test)]
mod undo_tests {
    use super::*;

    fn set(value: &str) -> Operation {
        Operation::SetValue {
            entity_type: crate::changeset::EntityType::Proposal,
            entity_id: "0198a000-0000-7000-8000-000000000001".into(),
            field_id: "0198a000-0000-7000-8000-000000000002".into(),
            base_value_version: 3,
            value: serde_json::json!(value),
        }
    }

    fn conflict() -> EntryState {
        EntryState::Conflict(ConflictInfo {
            origin: ConflictOrigin::Ingest,
            reason: "the value changed".into(),
            changeset_id: Some("cs-1".into()),
            detected_at: "2026-01-01T00:00:00Z".into(),
        })
    }

    #[test]
    fn undo_restores_the_exact_entry_at_its_position() {
        let dir = tempfile::tempdir().unwrap();
        let mut queue = PendingQueue::open(dir.path(), "alice").unwrap();
        let a = queue.add(set("a"), 7, Some("old-a".into())).unwrap();
        let b = queue.add(set("b"), 7, Some("old-b".into())).unwrap();
        let c = queue.add(set("c"), 7, None).unwrap();
        queue.entries_mut()[1].state = conflict();
        let original = queue.get(&b).unwrap().clone();

        assert_eq!(queue.remove_undoable(std::slice::from_ref(&b)).unwrap(), 1);
        assert!(queue.get(&b).is_none());
        assert_eq!(queue.undo_remove().unwrap(), vec![b.clone()]);

        let ids: Vec<&str> = queue.entries().iter().map(|e| e.id.as_str()).collect();
        assert_eq!(ids, [a.as_str(), b.as_str(), c.as_str()]);
        assert_eq!(
            queue.get(&b).unwrap(),
            &original,
            "same id, state, base value"
        );
        // persisted: a fresh open sees the restored entry too
        let again = PendingQueue::open(dir.path(), "alice").unwrap();
        assert_eq!(again.get(&b).unwrap(), &original);
        assert!(queue.undo_remove().is_err(), "the buffer is used up");
    }

    #[test]
    fn undo_refuses_a_duplicate_and_a_plain_remove_is_not_undoable() {
        let dir = tempfile::tempdir().unwrap();
        let mut queue = PendingQueue::open(dir.path(), "alice").unwrap();
        let a = queue.add(set("a"), 1, None).unwrap();
        queue.remove(std::slice::from_ref(&a)).unwrap();
        assert!(queue.undo_remove().is_err(), "plain remove keeps nothing");
        assert!(queue.entries().is_empty());

        let b = queue.add(set("b"), 1, None).unwrap();
        queue.remove_undoable(std::slice::from_ref(&b)).unwrap();
        // the same id cannot come back twice
        let kept = queue.last_removed.clone().unwrap();
        queue.entries_mut().push(kept[0].1.clone());
        assert!(queue.undo_remove().is_err());
        assert_eq!(queue.entries().len(), 1);
    }
}
