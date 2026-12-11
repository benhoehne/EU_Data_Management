//! Thin Tauri command layer. All logic and all file access lives in `explorer-core`; the
//! webview itself has no file-system permission (see capabilities/default.json).

use std::path::PathBuf;

use explorer_core::changeset::{write_to_inbox, Changeset, EntityType, Operation};
use explorer_core::settings::{self, FolderCheck, Settings};
use explorer_core::snapshot::{LoadedSnapshot, Loader};
use serde::Serialize;
use tauri::State;
use tauri_plugin_dialog::DialogExt;

use crate::state::AppState;

type CmdResult<T> = Result<T, String>;

fn err<E: std::fmt::Display>(error: E) -> String {
    error.to_string()
}

#[derive(Serialize)]
pub struct SettingsView {
    pub shared_root: Option<String>,
    pub user: String,
    pub app_version: String,
    pub config_dir: String,
    pub cache_dir: String,
}

fn view(state: &AppState) -> SettingsView {
    let settings = state.settings.lock().expect("settings lock");
    SettingsView {
        shared_root: settings
            .shared_root
            .as_ref()
            .map(|p| p.to_string_lossy().into_owned()),
        user: settings.effective_user(AppState::os_user().as_deref()),
        app_version: state.version.to_string(),
        config_dir: state.config_dir.to_string_lossy().into_owned(),
        cache_dir: state.cache_dir.to_string_lossy().into_owned(),
    }
}

#[tauri::command]
pub fn get_settings(state: State<'_, AppState>) -> SettingsView {
    view(&state)
}

/// Native folder dialog. Must be an `async` command: Tauri 2 runs synchronous commands on the
/// main thread, and a blocking dialog there deadlocks the app on macOS (beachball, 2026-12-11).
#[tauri::command]
pub async fn pick_folder(app: tauri::AppHandle) -> Option<String> {
    app.dialog()
        .file()
        .blocking_pick_folder()
        .and_then(|p| p.into_path().ok())
        .map(|p| p.to_string_lossy().into_owned())
}

// async: may touch a OneDrive folder (slow, online-only files) - keep it off the UI thread
#[tauri::command]
pub async fn check_folder(path: String) -> FolderCheck {
    settings::check_folder(&PathBuf::from(path))
}

#[tauri::command]
pub async fn create_subfolder(path: String) -> CmdResult<String> {
    settings::create_subfolder(&PathBuf::from(path))
        .map(|p| p.to_string_lossy().into_owned())
        .map_err(err)
}

#[tauri::command]
pub fn save_settings(
    state: State<'_, AppState>,
    shared_root: Option<String>,
    user_name: Option<String>,
) -> CmdResult<SettingsView> {
    {
        let mut current = state.settings.lock().expect("settings lock");
        *current = Settings {
            shared_root: shared_root
                .filter(|s| !s.trim().is_empty())
                .map(PathBuf::from),
            user_name: user_name.filter(|s| !s.trim().is_empty()),
        };
        current.save(&state.config_dir).map_err(err)?;
    }
    Ok(view(&state))
}

fn shared_root(state: &AppState) -> CmdResult<PathBuf> {
    state
        .settings
        .lock()
        .expect("settings lock")
        .shared_root
        .clone()
        .ok_or_else(|| explorer_core::Error::NotConfigured.to_string())
}

// async: copies the snapshot out of the synced folder
#[tauri::command]
pub async fn load_snapshot(state: State<'_, AppState>) -> CmdResult<LoadedSnapshot> {
    let root = shared_root(&state)?;
    Loader {
        public_key: &state.public_key,
        cache_dir: state.cache_dir.clone(),
        app_version: state.version.clone(),
    }
    .load(&root)
    .map_err(err)
}

#[derive(Serialize)]
pub struct WrittenChangeset {
    pub id: String,
    pub path: String,
}

/// Writes one harmless test changeset (sets the field `p0_test` on a fake entity).
#[tauri::command]
pub async fn write_test_changeset(
    state: State<'_, AppState>,
    base_snapshot_seq: u64,
) -> CmdResult<WrittenChangeset> {
    let root = shared_root(&state)?;
    let user = state
        .settings
        .lock()
        .expect("settings lock")
        .effective_user(AppState::os_user().as_deref());
    let changeset = Changeset::new(
        &user,
        &state.version.to_string(),
        base_snapshot_seq,
        vec![Operation::SetValue {
            entity_type: EntityType::Proposal,
            entity_id: "00000000-0000-4000-8000-000000000001".into(),
            field_id: "00000000-0000-4000-8000-000000000002".into(),
            base_value_version: 0,
            value: serde_json::json!(format!("written by prototype {}", state.version)),
        }],
    );
    let path = write_to_inbox(&root, &user, &changeset).map_err(err)?;
    Ok(WrittenChangeset {
        id: changeset.changeset_id,
        path: path.to_string_lossy().into_owned(),
    })
}
