//! Commands of the editing layer (plan B6/B6a): typed edits, the pending queue, conflicts,
//! new fields, PI entry and match review. All of them are `async` and run their SQLite and file
//! work on a worker thread; the logic is in `explorer_core::{edit, editing_view, pending,
//! reconcile, matches, pi}`. The app writes only to `inbox/<user>/` of the shared folder, and
//! only from `send_changes`.

use explorer_core::changeset::{Decision, EntityType, FieldType, MatchKind};
use explorer_core::db::open_readonly;
use explorer_core::edit::{AssignOutcome, BulkOutcome, EditOutcome, Editor};
use explorer_core::editing_view::{
    self, CandidateGroupEntry, EditState, Overlap, Ownership, PendingSummary, RecordTeamInfo,
};
use explorer_core::fields::FieldDef;
use explorer_core::matches::{list_merges, MergeView};
use explorer_core::pending::PendingQueue;
use explorer_core::pi::{pi_suggestions, PiSuggestion};
use explorer_core::query::Entity;
use explorer_core::reconcile::{
    conflict_views, resolve_conflict, ConflictAction, ConflictView, Resolution,
};
use explorer_core::teams::{
    known_names, team_state, team_views, teams_of, Team, TeamState, TeamView,
};
use explorer_core::Error;
use rusqlite::Connection;
use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager};

use crate::browse::with_snapshot;
use crate::state::{AppState, CurrentSnapshot};

type CmdResult<T> = Result<T, String>;

fn err<E: std::fmt::Display>(error: E) -> String {
    error.to_string()
}

fn entity_type(entity: &str) -> CmdResult<EntityType> {
    let entity: Entity = entity.parse().map_err(err)?;
    Ok(explorer_core::fields::entity_type_of(entity))
}

/// Opens the snapshot on screen read-only and the user's queue, then runs `work` on a worker
/// thread. Emits `pending-changed` afterwards when `changes` (the queue may have changed).
async fn with_queue<T, F>(app: AppHandle, changes: bool, work: F) -> CmdResult<T>
where
    T: Send + 'static,
    F: FnOnce(&Connection, &CurrentSnapshot, &AppState, &mut PendingQueue) -> CmdResult<T>
        + Send
        + 'static,
{
    let emitter = app.clone();
    let result = tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        let snapshot = state
            .current
            .lock()
            .expect("current lock")
            .clone()
            .ok_or_else(|| "No snapshot is loaded yet.".to_string())?;
        let conn = open_readonly(&snapshot.path).map_err(err)?;
        let mut slot = state.queue.lock().expect("queue lock");
        state.ensure_queue(&mut slot)?;
        let queue = slot.as_mut().expect("queue just opened");
        work(&conn, &snapshot, &state, queue)
    })
    .await
    .map_err(|e| format!("the command failed to run: {e}"))?;
    if changes && result.is_ok() {
        let _ = emitter.emit("pending-changed", ());
    }
    result
}

// ----------------------------------------------------------------------------- the queue

/// The queue as a list. A damaged queue file is reported in `queue_error`, never hidden.
#[tauri::command]
pub async fn pending_summary(app: AppHandle) -> CmdResult<PendingSummary> {
    let fallback = app.clone();
    match with_queue(app, false, |conn, _, _, queue| {
        Ok(editing_view::pending_summary(conn, queue))
    })
    .await
    {
        Ok(mut summary) => {
            if summary.queue_error.is_none() {
                let state = fallback.state::<AppState>();
                summary.queue_error = state
                    .reconcile_error
                    .lock()
                    .expect("reconcile lock")
                    .clone();
            }
            Ok(summary)
        }
        Err(message) => {
            // no snapshot yet is not an error of the queue
            let state = fallback.state::<AppState>();
            if state.current.lock().expect("current lock").is_none() {
                return Ok(PendingSummary {
                    unsent: 0,
                    sent: 0,
                    held: 0,
                    conflicts: 0,
                    items: Vec::new(),
                    outcomes: Vec::new(),
                    queue_error: None,
                });
            }
            Ok(PendingSummary {
                unsent: 0,
                sent: 0,
                held: 0,
                conflicts: 0,
                items: Vec::new(),
                outcomes: Vec::new(),
                queue_error: Some(message),
            })
        }
    }
}

/// The user has seen the operator's decisions on their held changes: forget them.
#[tauri::command]
pub async fn dismiss_held_outcomes(app: AppHandle) -> CmdResult<usize> {
    with_queue(app, true, |_, _, _, queue| {
        queue.dismiss_outcomes().map_err(err)
    })
    .await
}

/// Forget unsent changes (not sent ones: those are with the operator).
#[tauri::command]
pub async fn discard_pending(app: AppHandle, ids: Vec<String>) -> CmdResult<usize> {
    with_queue(app, true, move |conn, _, _, queue| {
        // a queued team change stays while edits behind it need it (contract v1.6)
        explorer_core::edit::check_discard(conn, queue, &ids).map_err(err)?;
        for id in &ids {
            match queue.get(id) {
                Some(entry) if entry.state.is_unsent() => {}
                Some(_) => {
                    return Err("Only changes that were not sent yet can be discarded.".into())
                }
                None => return Err("This change is not in the queue any more.".into()),
            }
        }
        queue.remove(&ids).map_err(err)
    })
    .await
}

#[derive(Serialize)]
pub struct SendOutcome {
    /// Changeset files written to `inbox/<user>/`.
    pub files: usize,
    pub operations: usize,
    /// The shared folder is not reachable: everything stays in the queue.
    pub offline: bool,
    pub message: Option<String>,
    /// Unsent changes still in the queue.
    pub remaining: usize,
}

/// "Send changes": writes the unsent entries to `inbox/<user>/` (the only place the app writes
/// to). An unreachable folder is a normal outcome, not an error: the queue is kept.
#[tauri::command]
pub async fn send_changes(app: AppHandle) -> CmdResult<SendOutcome> {
    with_queue(app, true, |_, _, state, queue| {
        send(queue, state.shared_root(), &state.version.to_string())
    })
    .await
}

fn send(
    queue: &mut PendingQueue,
    root: Option<std::path::PathBuf>,
    version: &str,
) -> CmdResult<SendOutcome> {
    let offline = |queue: &PendingQueue, message: String| SendOutcome {
        files: 0,
        operations: 0,
        offline: true,
        message: Some(message),
        remaining: queue.unsent().count(),
    };
    let Some(root) = root else {
        return Ok(offline(queue, Error::NotConfigured.to_string()));
    };
    match queue.flush(&root, version) {
        Ok(report) => Ok(SendOutcome {
            files: report.written.len(),
            operations: report.written.iter().map(|w| w.operations).sum(),
            offline: false,
            message: None,
            remaining: queue.unsent().count(),
        }),
        Err(e @ (Error::FolderMissing(_) | Error::Io { .. } | Error::NotConfigured)) => {
            Ok(offline(queue, e.to_string()))
        }
        Err(e) => Err(e.to_string()),
    }
}

// ----------------------------------------------------------------------------- editing

#[tauri::command]
pub async fn edit_state(
    app: AppHandle,
    entity: String,
    id: String,
) -> CmdResult<Option<EditState>> {
    let entity = entity_type(&entity)?;
    with_queue(app, false, move |conn, snap, state, queue| {
        let mut edit = editing_view::edit_record(conn, entity, &id, queue).map_err(err)?;
        if let Some(edit) = edit.as_mut() {
            let scanner = state.peer.lock().expect("peer lock");
            if let Some(peer) = scanner.overlay.for_snapshot(&snap.snapshot) {
                editing_view::attach_peers(edit, peer);
            }
        }
        Ok(edit)
    })
    .await
}

/// D19: what the peer scan found, for the status bar.
#[derive(Serialize)]
pub struct PeerStatus {
    /// The overlay differs from the last scan: the UI reloads the list and the inspector.
    pub changed: bool,
    #[serde(flatten)]
    pub summary: explorer_core::peer::PeerSummary,
}

/// Rescan `inbox/*/` (read only) on a worker thread. Cheap when nothing changed (one directory
/// listing, one `stat` per file). `force` recomputes even if nothing looks different. Without a
/// snapshot or shared folder the overlay is empty; a folder that cannot be read is not an error.
#[tauri::command]
pub async fn refresh_peers(app: AppHandle, force: Option<bool>) -> CmdResult<PeerStatus> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        let snapshot = state.current.lock().expect("current lock").clone();
        let root = state.shared_root();
        let user = state.user();
        let (Some(snapshot), Some(root)) = (snapshot, root) else {
            return Ok(PeerStatus {
                changed: false,
                summary: Default::default(),
            });
        };
        // scan on a copy: the file reads (possibly of online-only files) must not block the
        // list and the inspector, which read the last result under the same lock
        let mut scanner = state.peer.lock().expect("peer lock").clone();
        if force == Some(true) {
            scanner.invalidate();
        }
        let conn = open_readonly(&snapshot.path).map_err(err)?;
        let changed = scanner
            .refresh(&conn, &root, &snapshot.snapshot, &user)
            .map_err(err)?;
        let summary = scanner.overlay.summary.clone();
        *state.peer.lock().expect("peer lock") = scanner;
        Ok(PeerStatus { changed, summary })
    })
    .await
    .map_err(|e| format!("the scan failed to run: {e}"))?
}

/// One value from the text of an input box (blank clears). The UI sends numbers as plain
/// decimal text (`1234.56`), after its own locale-aware parsing.
#[tauri::command]
pub async fn set_field_value(
    app: AppHandle,
    entity: String,
    id: String,
    field_id: String,
    input: String,
) -> CmdResult<EditOutcome> {
    let entity = entity_type(&entity)?;
    with_queue(app, true, move |conn, snap, _, queue| {
        Editor::new(conn, queue, snap.seq)
            .set_value_from_input(entity, &id, &field_id, &input)
            .map_err(err)
    })
    .await
}

#[tauri::command]
pub async fn set_field_values(
    app: AppHandle,
    entity: String,
    ids: Vec<String>,
    field_id: String,
    input: String,
) -> CmdResult<BulkOutcome> {
    let entity = entity_type(&entity)?;
    with_queue(app, true, move |conn, snap, _, queue| {
        let mut editor = Editor::new(conn, queue, snap.seq);
        editing_view::set_input_bulk(&mut editor, entity, &ids, &field_id, &input).map_err(err)
    })
    .await
}

/// Bulk PI entry: one changeset, one `set_value` per row.
#[tauri::command]
pub async fn set_pi(
    app: AppHandle,
    entity: String,
    ids: Vec<String>,
    text: String,
) -> CmdResult<BulkOutcome> {
    let entity = entity_type(&entity)?;
    with_queue(app, true, move |conn, snap, _, queue| {
        Editor::new(conn, queue, snap.seq)
            .set_pi(entity, &ids, &text)
            .map_err(err)
    })
    .await
}

#[tauri::command]
pub async fn pi_suggestion_list(
    app: AppHandle,
    entity: String,
    input: String,
) -> CmdResult<Vec<PiSuggestion>> {
    let entity = entity_type(&entity)?;
    with_queue(app, false, move |conn, _, _, queue| {
        pi_suggestions(conn, entity, Some(queue), &input, 8).map_err(err)
    })
    .await
}

// ----------------------------------------------------------------------------- conflicts

#[tauri::command]
pub async fn list_conflicts(app: AppHandle) -> CmdResult<Vec<ConflictView>> {
    with_queue(app, false, |conn, _, _, queue| {
        conflict_views(conn, queue).map_err(err)
    })
    .await
}

#[tauri::command]
pub async fn resolve_pending_conflict(
    app: AppHandle,
    entry_id: String,
    action: ConflictAction,
) -> CmdResult<Resolution> {
    with_queue(app, true, move |conn, snap, _, queue| {
        resolve_conflict(conn, queue, &entry_id, action, snap.seq).map_err(err)
    })
    .await
}

/// C6: bring back the conflict that was just discarded (same entry id, state and base value). Local
/// queue only: nothing is written to the shared folder.
#[tauri::command]
pub async fn undo_conflict_discard(app: AppHandle) -> CmdResult<Vec<String>> {
    with_queue(app, true, |_, _, _, queue| queue.undo_remove().map_err(err)).await
}

// ----------------------------------------------------------------------------- fields

#[tauri::command]
pub async fn list_fields(app: AppHandle) -> CmdResult<Vec<FieldDef>> {
    with_queue(app, false, |conn, _, _, queue| {
        editing_view::field_catalogue(conn, queue).map_err(err)
    })
    .await
}

/// "Add field" (D13: everyone may). `team` (contract v1.3) makes it a team field; the user must
/// be a member of that team (refused here and again by the ingest). `personal` (contract v1.4)
/// makes it a personal field of the current user (only they can change it; exclusive with
/// `team`). `entities` has `proposals`, `projects` or both; the call is
/// all or nothing. Archiving is deliberately not offered here.
// one argument per field of the sheet; the UI calls it by name (`invoke("define_field", {...})`)
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn define_field(
    app: AppHandle,
    entities: Vec<String>,
    key: String,
    label: String,
    field_type: FieldType,
    choices: Option<Vec<String>>,
    team: Option<String>,
    personal: Option<bool>,
) -> CmdResult<Vec<String>> {
    let personal = personal.unwrap_or(false);
    if personal && team.is_some() {
        return Err("a field cannot be both personal and a team field".into());
    }
    let entities = entities
        .iter()
        .map(|e| entity_type(e))
        .collect::<CmdResult<Vec<_>>>()?;
    with_queue(app, true, move |conn, snap, _, queue| {
        let ownership = match team.as_deref() {
            Some(team) => Ownership::Team(team),
            None if personal => Ownership::Personal,
            None => Ownership::Shared,
        };
        let mut editor = Editor::new(conn, queue, snap.seq);
        editing_view::create_fields_owned(
            &mut editor,
            &entities,
            &key,
            &label,
            field_type,
            choices,
            ownership,
        )
        .map_err(err)
    })
    .await
}

#[tauri::command]
pub async fn add_choices(
    app: AppHandle,
    field_id: String,
    values: Vec<String>,
) -> CmdResult<Vec<String>> {
    with_queue(app, true, move |conn, snap, _, queue| {
        Editor::new(conn, queue, snap.seq)
            .add_choices(&field_id, &values)
            .map_err(err)
    })
    .await
}

// ----------------------------------------------------------------------------- teams

/// All teams of the snapshot with their members (Settings identity picker, field grouping).
/// `mine` says whether the name in Settings belongs to the team. Empty without a snapshot or
/// for a snapshot older than contract v1.3.
#[tauri::command]
pub async fn list_teams(app: AppHandle) -> CmdResult<Vec<TeamView>> {
    let state = app.state::<AppState>();
    if state.current.lock().expect("current lock").is_none() {
        return Ok(Vec::new());
    }
    with_snapshot(app, |conn, _, state| {
        team_views(conn, &state.user()).map_err(err)
    })
    .await
}

/// The teams the current user (the name in Settings) belongs to.
#[tauri::command]
pub async fn my_teams(app: AppHandle) -> CmdResult<Vec<Team>> {
    let state = app.state::<AppState>();
    if state.current.lock().expect("current lock").is_none() {
        return Ok(Vec::new());
    }
    with_snapshot(app, |conn, _, state| {
        teams_of(conn, &state.user()).map_err(err)
    })
    .await
}

/// Names Settings offers for "Your name": team members and authors of ingested changesets
/// (contract v1.6). Empty without a snapshot.
#[tauri::command]
pub async fn list_known_names(app: AppHandle) -> CmdResult<Vec<String>> {
    let state = app.state::<AppState>();
    if state.current.lock().expect("current lock").is_none() {
        return Ok(Vec::new());
    }
    with_snapshot(app, |conn, _, _| known_names(conn).map_err(err)).await
}

/// The team of the current user: the snapshot's and a queued `set_team` (Settings > Team).
#[tauri::command]
pub async fn team_status(app: AppHandle) -> CmdResult<TeamState> {
    let state = app.state::<AppState>();
    if state.current.lock().expect("current lock").is_none() {
        return Ok(TeamState {
            current: None,
            pending: false,
            pending_team: None,
            effective: None,
        });
    }
    with_queue(app, false, |conn, _, _, queue| {
        team_state(conn, queue).map_err(err)
    })
    .await
}

/// Join a team (`team_key`) or leave every team (`null`); queued like any change and sent with
/// the other changes (contract v1.6).
#[tauri::command]
pub async fn set_team(app: AppHandle, team_key: Option<String>) -> CmdResult<EditOutcome> {
    let emitter = app.clone();
    let outcome = with_queue(app, true, move |conn, snap, _, queue| {
        Editor::new(conn, queue, snap.seq)
            .set_team(team_key.as_deref())
            .map_err(err)
    })
    .await?;
    // the Settings window changed it: the main window re-reads teams, guards and the open record
    let _ = emitter.emit("team-changed", ());
    Ok(outcome)
}

/// Assign records to a team (`team_key`) or release them (`null`), contract v1.8. ONE queue save
/// and, when sent, ONE changeset file. Rows the user may not change are skipped and listed in
/// `refused` (with the reason); an unknown record or team is an error. Whether the user may
/// change a record is answered by `record_team_info` (and the inspector's `edit_state.team`).
#[tauri::command]
pub async fn assign_team(
    app: AppHandle,
    entity: String,
    ids: Vec<String>,
    team_key: Option<String>,
) -> CmdResult<AssignOutcome> {
    let entity = entity_type(&entity)?;
    with_queue(app, true, move |conn, snap, _, queue| {
        Editor::new(conn, queue, snap.seq)
            .assign_teams(entity, &ids, team_key.as_deref())
            .map_err(err)
    })
    .await
}

/// The team of records (effective, predicted with the user's pending changes), peers' unpublished
/// assignments, and what the user may do: for the team column, the inspector picker and the bulk
/// assign menu.
#[tauri::command]
pub async fn record_team_info(
    app: AppHandle,
    entity: String,
    ids: Vec<String>,
) -> CmdResult<Vec<RecordTeamInfo>> {
    let entity = entity_type(&entity)?;
    with_queue(app, false, move |conn, snap, state, queue| {
        let scanner = state.peer.lock().expect("peer lock");
        let peer = scanner.overlay.for_snapshot(&snap.snapshot);
        editing_view::record_team_infos(conn, queue, peer, entity, &ids).map_err(err)
    })
    .await
}

// ----------------------------------------------------------------------------- matches

#[tauri::command]
pub async fn list_candidates(app: AppHandle) -> CmdResult<Vec<CandidateGroupEntry>> {
    with_queue(app, false, |conn, _, _, queue| {
        editing_view::candidate_list(conn, Some(queue)).map_err(err)
    })
    .await
}

#[tauri::command]
pub async fn decide_candidate(
    app: AppHandle,
    candidate_id: String,
    decision: Decision,
) -> CmdResult<String> {
    with_queue(app, true, move |conn, snap, _, queue| {
        Editor::new(conn, queue, snap.seq)
            .decide_match(&candidate_id, decision)
            .map_err(err)
    })
    .await
}

/// Other open candidates that a manual merge of this pair would supersede.
#[tauri::command]
pub async fn pair_overlaps(
    app: AppHandle,
    kind: MatchKind,
    left_id: String,
    right_id: String,
) -> CmdResult<Vec<Overlap>> {
    with_queue(app, false, move |conn, _, _, queue| {
        editing_view::overlaps_for_pair(conn, Some(queue), kind, &left_id, &right_id).map_err(err)
    })
    .await
}

#[tauri::command]
pub async fn create_manual_match(
    app: AppHandle,
    kind: MatchKind,
    left_id: String,
    right_id: String,
    note: Option<String>,
) -> CmdResult<String> {
    with_queue(app, true, move |conn, snap, _, queue| {
        Editor::new(conn, queue, snap.seq)
            .create_match(kind, &left_id, &right_id, note.as_deref())
            .map_err(err)
    })
    .await
}

#[tauri::command]
pub async fn merge_history(app: AppHandle, include_undone: bool) -> CmdResult<Vec<MergeView>> {
    with_queue(app, false, move |conn, _, _, _| {
        list_merges(conn, include_undone).map_err(err)
    })
    .await
}

#[tauri::command]
pub async fn undo_merge(app: AppHandle, merge_id: String) -> CmdResult<String> {
    with_queue(app, true, move |conn, snap, _, queue| {
        Editor::new(conn, queue, snap.seq)
            .undo_merge(&merge_id)
            .map_err(err)
    })
    .await
}

#[cfg(test)]
mod tests {
    use super::*;
    use explorer_core::testkit::{ids::*, mini_snapshot};

    fn queue(dir: &std::path::Path) -> (Connection, PendingQueue) {
        drop(mini_snapshot(&dir.join("snap.sqlite3")));
        let conn = open_readonly(&dir.join("snap.sqlite3")).unwrap();
        (conn, PendingQueue::open(&dir.join("q"), "alice").unwrap())
    }

    #[test]
    fn an_unreachable_shared_folder_keeps_the_queue_and_is_not_an_error() {
        let tmp = tempfile::tempdir().unwrap();
        let (conn, mut q) = queue(tmp.path());
        Editor::new(&conn, &mut q, 1)
            .set_value_from_input(EntityType::Proposal, P1, F_NOTES, "x")
            .unwrap();
        let out = send(&mut q, Some(tmp.path().join("not-mounted")), "0.0.1").unwrap();
        assert!(
            out.offline && out.files == 0 && out.remaining == 1,
            "{:?}",
            out.message
        );
        assert!(out.message.is_some());
        let none = send(&mut q, None, "0.0.1").unwrap();
        assert!(none.offline && none.remaining == 1);
        // the folder comes back: the same entry is written, only below inbox/<user>/
        let shared = tmp.path().join("shared");
        std::fs::create_dir_all(&shared).unwrap();
        let out = send(&mut q, Some(shared.clone()), "0.0.1").unwrap();
        assert!(!out.offline && out.files == 1 && out.operations == 1 && out.remaining == 0);
        let inbox = shared.join("EU-Data-Explorer").join("inbox").join("alice");
        assert_eq!(std::fs::read_dir(inbox).unwrap().count(), 1);
    }

    #[test]
    fn json_of_the_commands_of_this_crate_has_the_keys_the_ui_expects() {
        let shapes: serde_json::Value = serde_json::from_slice(
            &std::fs::read(
                std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
                    .join("../ui/src/lib/ipc-shapes.json"),
            )
            .unwrap(),
        )
        .unwrap();
        let check = |name: &str, value: serde_json::Value| {
            let mut got: Vec<String> = value.as_object().unwrap().keys().cloned().collect();
            got.sort();
            let mut want: Vec<String> = shapes[name]
                .as_array()
                .unwrap()
                .iter()
                .map(|v| v.as_str().unwrap().to_string())
                .collect();
            want.sort();
            assert_eq!(got, want, "shape {name}");
        };
        check(
            "SendOutcome",
            serde_json::to_value(SendOutcome {
                files: 0,
                operations: 0,
                offline: false,
                message: None,
                remaining: 0,
            })
            .unwrap(),
        );
        let answer = explorer_core::editing_view::QueryAnswer {
            view: explorer_core::query::view::ViewResult {
                total: 0,
                unfiltered_total: 0,
                page: 1,
                page_size: 200,
                rows: Vec::new(),
                columns: Vec::new(),
                facets: None,
                chips: Vec::new(),
                summary: String::new(),
            },
            pending: vec![explorer_core::editing_view::PendingCellMark {
                row: "r".into(),
                column: "field:pi".into(),
                entry_id: "e".into(),
                state: explorer_core::overlay::MarkState::Queued,
                value: None,
            }],
            peer: Vec::new(),
            team_pending: Vec::new(),
            team_peer: Vec::new(),
        };
        let value = serde_json::to_value(&answer).unwrap();
        check("QueryAnswer", value.clone());
        check("PendingCellMark", value["pending"][0].clone());
        check(
            "PeerStatus",
            serde_json::to_value(PeerStatus {
                changed: false,
                summary: Default::default(),
            })
            .unwrap(),
        );
    }
}
