//! Peer overlay (plan D19 / B10): other users' sent changes, shown before the weekly update.
//!
//! The app reads the changeset files of all users below `inbox/*/` (read only; it still writes
//! only to its own `inbox/<user>/`), drops what the snapshot lists in `applied_changesets`, what
//! the current user wrote, what cannot be parsed or is too big, and predicts, for the
//! `set_value` operations on fields that exist in the snapshot, what the operator's `cycle`
//! would do. The result is display only: sorting, filtering and export keep using the published
//! values, exactly as for the user's own pending edits.
//!
//! **Prediction rule** (twin of `sync/src/portal_sync/ops/changesets.py`): changesets are taken
//! in ingest order (`created_at`, then `changeset_id`; a duplicate id, e.g. an OneDrive conflict
//! copy `...-PCNAME.json`, counts once), operations in file order. A `set_value` is
//!   * `conflict` (author's problem, not shown) if the field is unknown, not a user field,
//!     archived, of another entity type, refused by the team / personal-field guard for the
//!     author, the record is unknown, or the value is invalid for the field type;
//!   * `noop` if the new value equals the cell's stored value (an absent row equals only a
//!     clear), whatever the base (nothing to show);
//!   * `applied` if `base_value_version` equals the cell's version: the value is shown and the
//!     version moves on (a missing row has version 0), later operations see it;
//!   * otherwise `held` (contract v1.5, value clash): the cell does not change; it is shown as
//!     "waiting for the operator".
//!
//! `assign_team` operations (contract v1.8) are predicted by `record_team::TeamWorld::decide`
//! (rule in `contracts/schema.md`, cases in `assign_team_cases.json`) and shown as team marks.
//!
//! This is exactly the rule of `contracts/schema.md` ("Prediction rule"); the shared cases in
//! `contracts/fixtures/set_value_cases.json` run against [`predict_traced`] in `tests/peer_parity.rs`.
//!
//! The scan is cached by `(path, mtime, size)`: with nothing changed a refresh costs one
//! directory listing and one `stat` per file.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::SystemTime;

use rusqlite::Connection;
use serde::Serialize;

use crate::changeset::{Changeset, EntityType, Operation};
use crate::error::Result;
use crate::fields::{encode_value, find_field, stored_value, table_exists, FieldDef};
use crate::fsutil::sanitize_user;
use crate::matches::resolve_record;
use crate::record_team::TeamWorld;
use crate::snapshot::data_root;
use crate::teams::{edit_refusal_with, load_teams, user_key};

/// Files above this size are ignored (the operator's cap is 10 MiB; the app is stricter).
pub const MAX_PEER_FILE_BYTES: u64 = 1024 * 1024;
/// At most this many files are read per scan (newest names win nothing: the cap is a safety net).
pub const MAX_PEER_FILES: usize = 2000;

/// One value a peer sent.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PeerValue {
    /// Stored text, `None` = the peer cleared the value.
    pub value: Option<String>,
    pub author: String,
    pub at: String,
}

fn is_zero(n: &usize) -> bool {
    *n == 0
}

/// One team assignment a peer sent (contract v1.8).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PeerTeam {
    /// The team key, `None` = the peer released the record.
    pub team_key: Option<String>,
    pub author: String,
    pub at: String,
}

/// What peers did to the team of one record.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PeerTeamCell {
    pub entity_type: EntityType,
    pub entity_id: String,
    /// The newest assignment the next `cycle` would apply.
    pub applied: Option<PeerTeam>,
    /// The `record_teams.version` after the applied assignments (0 = none applied).
    pub version: u64,
    /// Assignments that would be held for the operator (stale base, different team).
    pub held: Vec<PeerTeam>,
}

/// What peers did to one cell, in the words of the prediction.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PeerCell {
    pub entity_type: EntityType,
    pub entity_id: String,
    pub field_id: String,
    /// The newest value that would be applied by the next `cycle` (shown on top of the snapshot).
    pub applied: Option<PeerValue>,
    /// Values that would be held for the operator (value clashes); non-empty = conflict marker.
    pub held: Vec<PeerValue>,
}

impl PeerCell {
    pub fn conflict(&self) -> bool {
        !self.held.is_empty()
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct PeerSummary {
    /// Cells with a peer change that is not published yet.
    pub changes: usize,
    /// Of these, cells waiting for the operator.
    pub conflicts: usize,
    /// Records with a peer team assignment that is not published yet (contract v1.8).
    #[serde(default, skip_serializing_if = "is_zero")]
    pub team_changes: usize,
    /// Of these, records waiting for the operator.
    #[serde(default, skip_serializing_if = "is_zero")]
    pub team_conflicts: usize,
    /// Distinct authors (sorted).
    pub authors: Vec<String>,
    /// Changeset files taken into account.
    pub files: usize,
    /// Files left out: unreadable, too big, damaged, over the count cap.
    pub skipped: usize,
}

/// The overlay of one scan.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct PeerOverlay {
    /// File name of the snapshot it was computed against; a different snapshot invalidates it.
    pub snapshot: String,
    cells: HashMap<(&'static str, String, String), PeerCell>,
    team_cells: HashMap<(&'static str, String), PeerTeamCell>,
    pub summary: PeerSummary,
}

impl PeerOverlay {
    pub fn get(&self, entity: EntityType, entity_id: &str, field_id: &str) -> Option<&PeerCell> {
        self.cells.get(&(
            crate::fields::table_of(entity),
            entity_id.to_string(),
            field_id.to_string(),
        ))
    }

    pub fn cells(&self) -> impl Iterator<Item = &PeerCell> {
        self.cells.values()
    }

    /// What peers did to the team of a record (contract v1.8).
    pub fn get_team(&self, entity: EntityType, entity_id: &str) -> Option<&PeerTeamCell> {
        self.team_cells
            .get(&(crate::fields::table_of(entity), entity_id.to_string()))
    }

    pub fn team_cells(&self) -> impl Iterator<Item = &PeerTeamCell> {
        self.team_cells.values()
    }

    pub fn is_empty(&self) -> bool {
        self.cells.is_empty() && self.team_cells.is_empty()
    }

    /// The overlay if it was computed for `snapshot`, else `None` (never show stale values on a
    /// newer snapshot).
    pub fn for_snapshot(&self, snapshot: &str) -> Option<&PeerOverlay> {
        (self.snapshot == snapshot).then_some(self)
    }
}

// ------------------------------------------------------------------------------ the scan

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
struct FileKey {
    path: PathBuf,
    modified: Option<SystemTime>,
    size: u64,
}

#[derive(Debug, Clone)]
enum Parsed {
    Ok(Box<Changeset>),
    /// Damaged or violating the contract; remembered so it is not parsed again every time.
    Unusable,
}

/// State kept between refreshes: parsed files by `(path, mtime, size)` and the last result.
#[derive(Debug, Default, Clone)]
pub struct PeerScanner {
    parsed: HashMap<FileKey, Parsed>,
    signature: Option<Signature>,
    pub overlay: PeerOverlay,
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct Signature {
    snapshot: String,
    user: String,
    files: Vec<FileKey>,
}

/// Candidate files of `inbox/*/`: JSON files of the other users, sorted by path. Missing or
/// unreadable folders give an empty list (online-only folders, no network).
fn list_files(shared_root: &Path, user: &str) -> (Vec<FileKey>, usize) {
    let inbox = data_root(shared_root).join("inbox");
    let own = sanitize_user(user);
    let mut out = Vec::new();
    let mut skipped = 0usize;
    let Ok(users) = fs::read_dir(&inbox) else {
        return (out, 0);
    };
    for entry in users.flatten() {
        let path = entry.path();
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.starts_with('.') || !path.is_dir() || name == own {
            continue;
        }
        let Ok(files) = fs::read_dir(&path) else {
            continue;
        };
        for file in files.flatten() {
            let file_name = file.file_name().to_string_lossy().into_owned();
            if file_name.starts_with('.') || !file_name.to_lowercase().ends_with(".json") {
                continue;
            }
            let Ok(meta) = file.metadata() else {
                skipped += 1;
                continue;
            };
            if !meta.is_file() {
                continue;
            }
            if meta.len() > MAX_PEER_FILE_BYTES {
                skipped += 1;
                continue;
            }
            out.push(FileKey {
                path: file.path(),
                modified: meta.modified().ok(),
                size: meta.len(),
            });
        }
    }
    out.sort_by(|a, b| a.path.cmp(&b.path));
    if out.len() > MAX_PEER_FILES {
        skipped += out.len() - MAX_PEER_FILES;
        out.truncate(MAX_PEER_FILES);
    }
    (out, skipped)
}

fn applied_ids(conn: &Connection) -> Result<HashSet<String>> {
    let mut ids = HashSet::new();
    // a changeset with a hold (`held_operations`, v1.5) was ingested, so its clash is the
    // operator's to decide (or decided) and must not be predicted again from the file
    for (table, sql) in [
        (
            "applied_changesets",
            "SELECT changeset_id FROM applied_changesets",
        ),
        (
            "held_operations",
            "SELECT changeset_id FROM held_operations",
        ),
    ] {
        if !table_exists(conn, table)? {
            continue;
        }
        let mut statement = conn.prepare(sql)?;
        let rows = statement.query_map([], |r| r.get::<_, String>(0))?;
        for id in rows {
            ids.insert(id?);
        }
    }
    Ok(ids)
}

/// A file named `<changeset id>[-suffix].json` whose id the snapshot lists is skipped without
/// reading it.
fn already_applied(path: &Path, applied: &HashSet<String>) -> bool {
    path.file_name()
        .and_then(|n| n.to_str())
        .and_then(|n| n.get(..36))
        .is_some_and(|id| applied.contains(id))
}

impl PeerScanner {
    /// Forget the signature: the next `refresh` recomputes (the "check now" case). Parsed files
    /// stay cached by `(path, mtime, size)`.
    pub fn invalidate(&mut self) {
        self.signature = None;
    }

    /// Rescan and recompute; `true` when the overlay changed. Cheap when nothing changed: the
    /// file signature, snapshot and user are compared before anything is read.
    pub fn refresh(
        &mut self,
        conn: &Connection,
        shared_root: &Path,
        snapshot: &str,
        user: &str,
    ) -> Result<bool> {
        let (files, over_cap) = list_files(shared_root, user);
        let signature = Signature {
            snapshot: snapshot.to_string(),
            user: user.to_string(),
            files,
        };
        if self.signature.as_ref() == Some(&signature) {
            return Ok(false);
        }
        let applied = applied_ids(conn)?;
        let mut readable: HashMap<FileKey, Parsed> = HashMap::new();
        let mut skipped = over_cap;
        let mut changesets: Vec<Changeset> = Vec::new();
        for key in &signature.files {
            if already_applied(&key.path, &applied) {
                continue;
            }
            let parsed = match self.parsed.get(key) {
                Some(p) => p.clone(),
                None => match fs::read(&key.path) {
                    Ok(bytes) => match Changeset::parse(&bytes) {
                        Ok(cs) => Parsed::Ok(Box::new(cs)),
                        Err(_) => Parsed::Unusable,
                    },
                    Err(_) => {
                        // not readable now (still syncing, online only): try again next time
                        skipped += 1;
                        continue;
                    }
                },
            };
            readable.insert(key.clone(), parsed.clone());
            match parsed {
                Parsed::Ok(cs) => changesets.push(*cs),
                Parsed::Unusable => skipped += 1,
            }
        }
        self.parsed = readable;
        let mut overlay = predict(conn, changesets, &applied, user)?;
        overlay.snapshot = snapshot.to_string();
        overlay.summary.skipped = skipped;
        self.signature = Some(signature);
        let changed = self.overlay != overlay;
        self.overlay = overlay;
        Ok(changed)
    }
}

// -------------------------------------------------------------------------- the prediction

struct CellState {
    value: Option<String>,
    version: u64,
    /// the cell had a row (or an applied peer change)
    exists: bool,
    cell: PeerCell,
}

/// The predicted result of one operation (parity with the contract fixtures).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OpTrace {
    pub changeset_id: String,
    pub op_index: usize,
    /// `applied` | `noop` | `held` | `conflict`
    pub status: &'static str,
}

/// Predict the effect of `changesets` on top of the snapshot in `conn`. Pure given its inputs.
pub fn predict(
    conn: &Connection,
    changesets: Vec<Changeset>,
    applied: &HashSet<String>,
    user: &str,
) -> Result<PeerOverlay> {
    predict_traced(conn, changesets, applied, user, &mut Vec::new())
}

/// [`predict`] that also records the status of every `set_value` operation in ingest order.
pub fn predict_traced(
    conn: &Connection,
    mut changesets: Vec<Changeset>,
    applied: &HashSet<String>,
    user: &str,
    trace: &mut Vec<OpTrace>,
) -> Result<PeerOverlay> {
    changesets.sort_by(|a, b| {
        (a.created_at.as_str(), a.changeset_id.as_str())
            .cmp(&(b.created_at.as_str(), b.changeset_id.as_str()))
    });
    let mut seen: HashSet<String> = HashSet::new();
    let mut fields: HashMap<String, Option<FieldDef>> = HashMap::new();
    let mut records: HashMap<(EntityType, String), Option<String>> = HashMap::new();
    let mut cells: HashMap<(&'static str, String, String), CellState> = HashMap::new();
    let mut authors: HashSet<String> = HashSet::new();
    // contract v1.6: a peer's `set_team` (in ingest order) is that peer's membership for the
    // peer's later operations; an unknown team changes nothing (a conflict at ingest)
    let known_teams: HashSet<String> = load_teams(conn)?.into_iter().map(|t| t.key).collect();
    let mut joined: HashMap<String, Option<String>> = HashMap::new();
    // contract v1.8: the team of records, with the peers' earlier assignments applied
    let mut world = TeamWorld::load(conn)?;
    let mut team_cells: HashMap<(&'static str, String), PeerTeamCell> = HashMap::new();
    let mut files = 0usize;
    // sort by id as well so the "own" skip below never depends on the file system order
    for cs in changesets {
        if applied.contains(&cs.changeset_id) || !seen.insert(cs.changeset_id.clone()) {
            continue;
        }
        // the current user's own changesets are in the local queue (a copy elsewhere is the same)
        if crate::teams::user_key(&cs.author) == crate::teams::user_key(user) {
            continue;
        }
        files += 1;
        for (op_index, operation) in cs.operations.iter().enumerate() {
            let mut note = |status: &'static str| {
                trace.push(OpTrace {
                    changeset_id: cs.changeset_id.clone(),
                    op_index,
                    status,
                })
            };
            if let Operation::SetTeam { team_key } = operation {
                if team_key.as_ref().is_none_or(|k| known_teams.contains(k)) {
                    joined.insert(user_key(&cs.author), team_key.clone());
                }
                continue;
            }
            if let Operation::AssignTeam {
                entity_type,
                entity_id,
                team_key,
                base_version,
            } = operation
            {
                let target = match records.get(&(*entity_type, entity_id.clone())) {
                    Some(t) => t.clone(),
                    None => {
                        let t = resolve_record(conn, *entity_type, entity_id)?.map(|r| r.id);
                        records.insert((*entity_type, entity_id.clone()), t.clone());
                        t
                    }
                };
                let Some(target) = target else {
                    note("conflict");
                    continue;
                };
                let decision = world.decide(
                    *entity_type,
                    &target,
                    team_key.as_deref(),
                    *base_version,
                    &cs.author,
                    joined.get(&user_key(&cs.author)).map(Option::as_deref),
                )?;
                note(decision.status);
                let sent = PeerTeam {
                    team_key: team_key.clone(),
                    author: cs.author.clone(),
                    at: cs.created_at.clone(),
                };
                let cell = || PeerTeamCell {
                    entity_type: *entity_type,
                    entity_id: target.clone(),
                    applied: None,
                    version: 0,
                    held: Vec::new(),
                };
                let key = (crate::fields::table_of(*entity_type), target.clone());
                match decision.status {
                    "applied" => {
                        let version = world.own(*entity_type, &target)?.version + 1;
                        world.set(*entity_type, &target, team_key.clone(), version);
                        authors.insert(cs.author.clone());
                        let entry = team_cells.entry(key).or_insert_with(cell);
                        entry.applied = Some(sent);
                        entry.version = version;
                    }
                    "held" => {
                        authors.insert(cs.author.clone());
                        team_cells.entry(key).or_insert_with(cell).held.push(sent);
                    }
                    _ => {}
                }
                continue;
            }
            let Operation::SetValue {
                entity_type,
                entity_id,
                field_id,
                base_value_version,
                value,
            } = operation
            else {
                continue;
            };
            let field = match fields.get(field_id) {
                Some(f) => f.clone(),
                None => {
                    let f = find_field(conn, field_id)?;
                    fields.insert(field_id.clone(), f.clone());
                    f
                }
            };
            let Some(field) = field else {
                note("conflict");
                continue;
            };
            if !field.is_editable()
                || field.entity_type != *entity_type
                || edit_refusal_with(
                    conn,
                    &field,
                    &cs.author,
                    joined.get(&user_key(&cs.author)).map(Option::as_deref),
                )?
                .is_some()
            {
                note("conflict");
                continue;
            }
            let target = match records.get(&(*entity_type, entity_id.clone())) {
                Some(t) => t.clone(),
                None => {
                    let t = resolve_record(conn, *entity_type, entity_id)?.map(|r| r.id);
                    records.insert((*entity_type, entity_id.clone()), t.clone());
                    t
                }
            };
            let Some(target) = target else {
                note("conflict");
                continue;
            };
            let Ok(new) = encode_value(field.field_type, field.choices.as_deref(), value) else {
                note("conflict");
                continue;
            };
            let key = (
                crate::fields::table_of(*entity_type),
                target.clone(),
                field.id.clone(),
            );
            if !cells.contains_key(&key) {
                let stored = stored_value(conn, *entity_type, &target, &field.id)?;
                cells.insert(
                    key.clone(),
                    CellState {
                        exists: stored.version > 0,
                        value: stored.value,
                        version: stored.version,
                        cell: PeerCell {
                            entity_type: *entity_type,
                            entity_id: target.clone(),
                            field_id: field.id.clone(),
                            applied: None,
                            held: Vec::new(),
                        },
                    },
                );
            }
            let state = cells.get_mut(&key).expect("just inserted");
            if (!state.exists && new.is_none()) || (state.exists && state.value == new) {
                note("noop");
                continue;
            }
            let sent = PeerValue {
                value: new.clone(),
                author: cs.author.clone(),
                at: cs.created_at.clone(),
            };
            authors.insert(cs.author.clone());
            if *base_value_version != state.version {
                note("held");
                state.cell.held.push(sent);
            } else {
                note("applied");
                state.value = new;
                state.version += 1;
                state.exists = true;
                state.cell.applied = Some(sent);
            }
        }
    }
    let cells: HashMap<_, _> = cells
        .into_iter()
        .filter(|(_, s)| s.cell.applied.is_some() || !s.cell.held.is_empty())
        .map(|(k, s)| (k, s.cell))
        .collect();
    let mut authors: Vec<String> = authors.into_iter().collect();
    authors.sort();
    let team_cells: HashMap<_, _> = team_cells
        .into_iter()
        .filter(|(_, c)| c.applied.is_some() || !c.held.is_empty())
        .collect();
    let summary = PeerSummary {
        changes: cells.len(),
        conflicts: cells.values().filter(|c| c.conflict()).count(),
        team_changes: team_cells.len(),
        team_conflicts: team_cells.values().filter(|c| !c.held.is_empty()).count(),
        authors,
        files,
        skipped: 0,
    };
    Ok(PeerOverlay {
        snapshot: String::new(),
        cells,
        team_cells,
        summary,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::changeset::write_to_inbox;
    use crate::testkit::{ids::*, mini_snapshot};
    use serde_json::json;

    fn set(entity: &str, field: &str, base: u64, value: serde_json::Value) -> Operation {
        Operation::SetValue {
            entity_type: EntityType::Proposal,
            entity_id: entity.into(),
            field_id: field.into(),
            base_value_version: base,
            value,
        }
    }

    fn cs(author: &str, at: &str, ops: Vec<Operation>) -> Changeset {
        let mut c = Changeset::new(author, "0.0.6", 1, ops);
        c.created_at = at.into();
        c
    }

    struct Env {
        tmp: tempfile::TempDir,
        conn: Connection,
    }

    fn env() -> Env {
        let tmp = tempfile::tempdir().unwrap();
        let conn = mini_snapshot(&tmp.path().join("snap.db"));
        Env { tmp, conn }
    }

    fn send(env: &Env, c: &Changeset) -> PathBuf {
        write_to_inbox(env.tmp.path(), &c.author, c).unwrap()
    }

    fn refresh(env: &Env, scanner: &mut PeerScanner, user: &str) -> bool {
        scanner
            .refresh(&env.conn, env.tmp.path(), "snap.db", user)
            .unwrap()
    }

    #[test]
    fn a_peer_value_is_overlaid_with_author_and_time() {
        let env = env();
        send(
            &env,
            &cs(
                "bob",
                "2026-12-01T10:00:00Z",
                vec![set(P4, F_NOTES, 0, json!("hello"))],
            ),
        );
        let mut scanner = PeerScanner::default();
        assert!(refresh(&env, &mut scanner, "alice"));
        let cell = scanner
            .overlay
            .get(EntityType::Proposal, P4, F_NOTES)
            .unwrap();
        let applied = cell.applied.as_ref().unwrap();
        assert_eq!(applied.value.as_deref(), Some("hello"));
        assert_eq!(applied.author, "bob");
        assert_eq!(applied.at, "2026-12-01T10:00:00Z");
        assert!(!cell.conflict());
        assert_eq!(scanner.overlay.summary.changes, 1);
        assert_eq!(scanner.overlay.summary.authors, ["bob"]);
        // nothing changed: nothing is read again and nothing is reported
        assert!(!refresh(&env, &mut scanner, "alice"));
    }

    #[test]
    fn a_changeset_with_a_hold_in_the_snapshot_is_not_predicted_again() {
        let env = env();
        // stale base against the published version 1: would be shown as a clash ...
        let held = cs(
            "bob",
            "2026-12-01T10:00:00Z",
            vec![set(P1, F_NOTES, 0, json!("late"))],
        );
        send(&env, &held);
        let mut scanner = PeerScanner::default();
        refresh(&env, &mut scanner, "alice");
        assert!(scanner
            .overlay
            .get(EntityType::Proposal, P1, F_NOTES)
            .unwrap()
            .conflict());
        // ... but once the snapshot lists the hold (open or decided) the operator owns it
        env.conn
            .execute_batch(&format!(
                "CREATE TABLE held_operations(changeset_id TEXT, op_index INTEGER, status TEXT);
                 INSERT INTO held_operations VALUES ('{}', 0, 'resolved');",
                held.changeset_id
            ))
            .unwrap();
        scanner.invalidate();
        refresh(&env, &mut scanner, "alice");
        assert!(scanner.overlay.is_empty());
        assert_eq!(scanner.overlay.summary.conflicts, 0);
    }

    #[test]
    fn own_files_applied_ids_and_conflict_copies_are_skipped() {
        let env = env();
        // the current user's own file (own inbox folder)
        send(
            &env,
            &cs(
                "alice",
                "2026-12-01T10:00:00Z",
                vec![set(P1, F_NOTES, 0, json!("mine"))],
            ),
        );
        // listed in applied_changesets
        let done = cs(
            "bob",
            "2026-12-01T10:01:00Z",
            vec![set(P2, F_NOTES, 0, json!("done"))],
        );
        env.conn
            .execute(
                "INSERT INTO applied_changesets VALUES (?1,'applied',NULL,'2026-12-02T00:00:00Z','bob',NULL,'0.0.6',1)",
                [&done.changeset_id],
            )
            .unwrap();
        send(&env, &done);
        // a value and its OneDrive conflict copy count once
        let live = cs(
            "carol",
            "2026-12-01T10:02:00Z",
            vec![set(P4, F_NOTES, 0, json!("once"))],
        );
        let path = send(&env, &live);
        let copy = path.with_file_name(format!("{}-PC-NAME.json", live.changeset_id));
        fs::copy(&path, copy).unwrap();
        let mut scanner = PeerScanner::default();
        refresh(&env, &mut scanner, "alice");
        assert!(scanner
            .overlay
            .get(EntityType::Proposal, P1, F_NOTES)
            .is_none());
        assert!(scanner
            .overlay
            .get(EntityType::Proposal, P2, F_NOTES)
            .is_none());
        let cell = scanner
            .overlay
            .get(EntityType::Proposal, P4, F_NOTES)
            .unwrap();
        assert!(
            !cell.conflict(),
            "the copy must not clash with the original"
        );
        assert_eq!(scanner.overlay.summary.files, 1);
    }

    #[test]
    fn peers_clash_when_they_differ_from_the_same_base() {
        let env = env();
        send(
            &env,
            &cs(
                "bob",
                "2026-12-01T10:00:00Z",
                vec![set(P4, F_NOTES, 0, json!("bob's"))],
            ),
        );
        send(
            &env,
            &cs(
                "carol",
                "2026-12-01T11:00:00Z",
                vec![set(P4, F_NOTES, 0, json!("carol's"))],
            ),
        );
        // same value as bob's from the same base: a noop, no clash
        send(
            &env,
            &cs(
                "dave",
                "2026-12-01T12:00:00Z",
                vec![set(P4, F_NOTES, 0, json!("bob's"))],
            ),
        );
        let mut scanner = PeerScanner::default();
        refresh(&env, &mut scanner, "alice");
        let cell = scanner
            .overlay
            .get(EntityType::Proposal, P4, F_NOTES)
            .unwrap();
        assert_eq!(cell.applied.as_ref().unwrap().author, "bob");
        assert_eq!(cell.held.len(), 1);
        assert_eq!(cell.held[0].author, "carol");
        assert!(cell.conflict());
        assert_eq!(scanner.overlay.summary.conflicts, 1);
        assert_eq!(scanner.overlay.summary.changes, 1);
    }

    #[test]
    fn a_peer_who_saw_the_earlier_value_does_not_clash() {
        let env = env();
        send(
            &env,
            &cs(
                "bob",
                "2026-12-01T10:00:00Z",
                vec![set(P4, F_NOTES, 0, json!("first"))],
            ),
        );
        send(
            &env,
            &cs(
                "carol",
                "2026-12-01T11:00:00Z",
                vec![set(P4, F_NOTES, 1, json!("second"))],
            ),
        );
        let mut scanner = PeerScanner::default();
        refresh(&env, &mut scanner, "alice");
        let cell = scanner
            .overlay
            .get(EntityType::Proposal, P4, F_NOTES)
            .unwrap();
        assert_eq!(
            cell.applied.as_ref().unwrap().value.as_deref(),
            Some("second")
        );
        assert!(!cell.conflict());
    }

    #[test]
    fn a_stale_base_against_the_published_value_is_held() {
        let env = env();
        env.conn
            .execute(
                "UPDATE entity_field_values SET value='published', value_version=3 WHERE entity_id=?1 AND field_id=?2",
                [P1, F_NOTES],
            )
            .unwrap();
        send(
            &env,
            &cs(
                "bob",
                "2026-12-01T10:00:00Z",
                vec![set(P1, F_NOTES, 2, json!("late"))],
            ),
        );
        // the same value as the published one is a noop, whatever the base
        send(
            &env,
            &cs(
                "carol",
                "2026-12-01T11:00:00Z",
                vec![set(P1, F_NOTES, 0, json!("published"))],
            ),
        );
        let mut scanner = PeerScanner::default();
        refresh(&env, &mut scanner, "alice");
        let cell = scanner
            .overlay
            .get(EntityType::Proposal, P1, F_NOTES)
            .unwrap();
        assert!(cell.applied.is_none());
        assert_eq!(cell.held.len(), 1);
        assert_eq!(scanner.overlay.summary.conflicts, 1);
    }

    #[test]
    fn guards_unknown_fields_and_other_operations_are_not_overlaid() {
        let env = env();
        // a team field alice's author is not a member of, a personal field of someone else
        env.conn
            .execute_batch(&format!(
                "ALTER TABLE field_definitions ADD COLUMN team_key TEXT;
                 ALTER TABLE field_definitions ADD COLUMN owner_user TEXT;
                 CREATE TABLE teams(key TEXT PRIMARY KEY, label TEXT);
                 CREATE TABLE team_members(team_key TEXT, \"user\" TEXT);
                 INSERT INTO teams VALUES ('red','Red'),('blue','Blue');
                 INSERT INTO team_members VALUES ('blue','Bob');
                 INSERT INTO field_definitions VALUES ('{TEAM_OK}','proposal','tok','TeamOk','text',0,NULL,'user','a','x',NULL,'blue',NULL);
                 INSERT INTO field_definitions VALUES ('{TEAM_F}','proposal','tf','Team','text',0,NULL,'user','a','x',NULL,'red',NULL);
                 INSERT INTO field_definitions VALUES ('{PERS_F}','proposal','pf','Mine','text',0,NULL,'user','a','x',NULL,NULL,'eve');"
            ))
            .unwrap();
        let ops = vec![
            set(P1, TEAM_F, 0, json!("x")),
            set(P1, TEAM_OK, 0, json!("member")),
            set(P1, PERS_F, 0, json!("x")),
            set(P1, F_PORTAL, 0, json!("x")),    // portal field
            set(P1, F_OLD, 0, json!("x")),       // archived
            set(P1, F_PRIO, 0, json!("urgent")), // not a choice
            set(P1, F_AMOUNT, 0, json!("text")), // not a number
            set(
                "00000000-0000-4000-8000-0000000000ee",
                F_NOTES,
                0,
                json!("x"),
            ), // unknown record
            set(P1, "00000000-0000-4000-8000-0000000000ef", 0, json!("x")), // unknown field
            Operation::ArchiveField {
                field_id: F_NOTES.into(),
            },
            set(P2, F_NOTES, 0, json!("ok")),
        ];
        send(&env, &cs("bob", "2026-12-01T10:00:00Z", ops));
        let mut scanner = PeerScanner::default();
        refresh(&env, &mut scanner, "alice");
        assert_eq!(scanner.overlay.summary.changes, 2, "{:?}", scanner.overlay);
        assert!(scanner
            .overlay
            .get(EntityType::Proposal, P1, TEAM_OK)
            .is_some());
        assert!(scanner
            .overlay
            .get(EntityType::Proposal, P2, F_NOTES)
            .is_some());
    }

    const TEAM_F: &str = "00000000-0000-4000-8000-0000000000e1";
    const PERS_F: &str = "00000000-0000-4000-8000-0000000000e2";
    const TEAM_OK: &str = "00000000-0000-4000-8000-0000000000e3";

    #[test]
    fn a_merged_record_is_followed_to_its_survivor() {
        let env = env();
        send(
            &env,
            &cs(
                "bob",
                "2026-12-01T10:00:00Z",
                vec![set(P3, F_NOTES, 0, json!("on the old id"))],
            ),
        );
        let mut scanner = PeerScanner::default();
        refresh(&env, &mut scanner, "alice");
        assert!(scanner
            .overlay
            .get(EntityType::Proposal, P2, F_NOTES)
            .is_some());
    }

    #[test]
    fn damaged_oversized_and_online_only_files_are_skipped() {
        let env = env();
        let dir = data_root(env.tmp.path()).join("inbox").join("bob");
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("broken.json"), b"{ not json").unwrap();
        fs::write(dir.join("notes.txt"), b"ignored").unwrap();
        fs::write(dir.join(".hidden.json"), b"{}").unwrap();
        fs::write(
            dir.join("huge.json"),
            vec![b' '; (MAX_PEER_FILE_BYTES + 1) as usize],
        )
        .unwrap();
        // schema violation: unknown key
        fs::write(dir.join("bad.json"), br#"{"changeset_id":"x","extra":1}"#).unwrap();
        send(
            &env,
            &cs(
                "bob",
                "2026-12-01T10:00:00Z",
                vec![set(P1, F_NOTES, 0, json!("fine"))],
            ),
        );
        let mut scanner = PeerScanner::default();
        refresh(&env, &mut scanner, "alice");
        assert_eq!(scanner.overlay.summary.changes, 1);
        assert_eq!(scanner.overlay.summary.skipped, 3); // broken, huge, bad
                                                        // no inbox at all (folder missing, offline): empty, no error
        let empty = PeerScanner::default().refresh(
            &env.conn,
            &env.tmp.path().join("nowhere"),
            "snap.db",
            "alice",
        );
        assert!(empty.is_ok());
    }

    #[test]
    fn the_file_count_is_capped() {
        let env = env();
        let dir = data_root(env.tmp.path()).join("inbox").join("bob");
        fs::create_dir_all(&dir).unwrap();
        for n in 0..(MAX_PEER_FILES + 5) {
            fs::write(dir.join(format!("f{n:05}.json")), b"{}").unwrap();
        }
        let mut scanner = PeerScanner::default();
        refresh(&env, &mut scanner, "alice");
        assert_eq!(scanner.overlay.summary.skipped, MAX_PEER_FILES + 5);
    }

    #[test]
    fn a_new_file_or_a_new_snapshot_changes_the_overlay() {
        let env = env();
        let mut scanner = PeerScanner::default();
        assert!(refresh(&env, &mut scanner, "alice") || scanner.overlay.is_empty());
        send(
            &env,
            &cs(
                "bob",
                "2026-12-01T10:00:00Z",
                vec![set(P1, F_NOTES, 0, json!("a"))],
            ),
        );
        assert!(refresh(&env, &mut scanner, "alice"));
        // a snapshot that now lists the changeset as applied empties the overlay
        let name = fs::read_dir(data_root(env.tmp.path()).join("inbox").join("bob"))
            .unwrap()
            .next()
            .unwrap()
            .unwrap()
            .file_name()
            .to_string_lossy()
            .into_owned();
        env.conn
            .execute(
                "INSERT INTO applied_changesets VALUES (?1,'applied',NULL,'x','bob',NULL,'0.0.6',1)",
                [&name[..36]],
            )
            .unwrap();
        assert!(scanner
            .refresh(&env.conn, env.tmp.path(), "snap2.db", "alice")
            .unwrap());
        assert!(scanner.overlay.is_empty());
        assert!(scanner.overlay.for_snapshot("snap.db").is_none());
    }

    #[test]
    fn a_scan_of_200_files_is_quick_and_cheap_to_repeat() {
        let env = env();
        for n in 0..200 {
            send(
                &env,
                &cs(
                    &format!("peer{}", n % 10),
                    &format!("2026-12-01T10:{:02}:{:02}Z", n / 60, n % 60),
                    vec![set(P1, F_NOTES, n, json!(format!("v{n}")))],
                ),
            );
        }
        let mut scanner = PeerScanner::default();
        let first = std::time::Instant::now();
        refresh(&env, &mut scanner, "alice");
        let first = first.elapsed();
        assert_eq!(scanner.overlay.summary.files, 200);
        let again = std::time::Instant::now();
        assert!(!refresh(&env, &mut scanner, "alice"));
        let again = again.elapsed();
        eprintln!("peer scan, 200 files: first {first:?}, unchanged {again:?}");
        assert!(first.as_secs() < 5);
    }
}
