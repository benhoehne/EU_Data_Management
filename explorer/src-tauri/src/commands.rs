//! Thin Tauri command layer. All logic and all file access lives in `explorer-core`; the
//! webview itself has no file-system permission (see capabilities/default.json).

use std::path::PathBuf;

use explorer_core::changeset::{write_to_inbox, Changeset, EntityType, Operation};
use explorer_core::settings::{self, FolderCheck, Settings};
use explorer_core::snapshot::{LoadedSnapshot, Loader};
use serde::Serialize;
use tauri::{Emitter, Manager, State};
use tauri_plugin_dialog::DialogExt;

use crate::prefs::Prefs;
use crate::state::{AppState, CurrentSnapshot};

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
    pub csv_separator: String,
    pub csv_decimal: String,
    /// `system`, `en`, `de`, `fr` or `es`.
    pub language: String,
    pub auto_update_check: bool,
}

fn view(state: &AppState) -> SettingsView {
    let settings = state.settings.lock().expect("settings lock");
    let prefs = state.prefs.lock().expect("prefs lock");
    SettingsView {
        shared_root: settings
            .shared_root
            .as_ref()
            .map(|p| p.to_string_lossy().into_owned()),
        user: settings.effective_user(AppState::os_user().as_deref()),
        app_version: state.version.to_string(),
        config_dir: state.config_dir.to_string_lossy().into_owned(),
        cache_dir: state.cache_dir.to_string_lossy().into_owned(),
        csv_separator: prefs.csv_separator.clone(),
        csv_decimal: prefs.csv_decimal.clone(),
        language: prefs.language.clone(),
        auto_update_check: prefs.auto_update_check,
    }
}

// async: all commands stay off the main thread (a sync command would run there)
#[tauri::command]
pub async fn get_settings(state: State<'_, AppState>) -> CmdResult<SettingsView> {
    Ok(view(&state))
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

/// B12: save a small JSON text file chosen with a native dialog (the saved-filters export). Async for
/// the same reason as `pick_folder`. Returns the path, or `None` when the user cancelled. Like the
/// export, it refuses a target inside the shared folder (the app writes there only via its inbox).
#[tauri::command]
pub async fn save_json_file(
    app: tauri::AppHandle,
    state: State<'_, AppState>,
    suggested_name: String,
    content: String,
) -> CmdResult<Option<String>> {
    let name: String = suggested_name
        .chars()
        .filter(|c| !c.is_control() && !"/\\:*?\"<>|".contains(*c))
        .take(100)
        .collect();
    let target = app
        .dialog()
        .file()
        .set_file_name(if name.is_empty() {
            "saved-filters.json"
        } else {
            &name
        })
        .add_filter("JSON", &["json"])
        .blocking_save_file()
        .and_then(|p| p.into_path().ok());
    let Some(target) = target else {
        return Ok(None);
    };
    explorer_core::query::view::check_export_target(&target, state.shared_root().as_deref())
        .map_err(err)?;
    tauri::async_runtime::spawn_blocking(move || {
        std::fs::write(&target, content.as_bytes())
            .map(|()| Some(target.to_string_lossy().into_owned()))
            .map_err(|e| format!("could not write {}: {e}", target.display()))
    })
    .await
    .map_err(|e| format!("the file could not be written: {e}"))?
}

/// B12: let the user pick a JSON file and return its text (at most `MAX_JSON_BYTES`); `None` when
/// cancelled. The text is untrusted: the UI validates it.
#[tauri::command]
pub async fn open_json_file(app: tauri::AppHandle) -> CmdResult<Option<String>> {
    let source = app
        .dialog()
        .file()
        .add_filter("JSON", &["json"])
        .blocking_pick_file()
        .and_then(|p| p.into_path().ok());
    let Some(source) = source else {
        return Ok(None);
    };
    tauri::async_runtime::spawn_blocking(move || read_json_text(&source).map(Some))
        .await
        .map_err(|e| format!("the file could not be read: {e}"))?
}

const MAX_JSON_BYTES: u64 = 1_000_000;

fn read_json_text(path: &std::path::Path) -> CmdResult<String> {
    use std::io::Read;
    let file =
        std::fs::File::open(path).map_err(|e| format!("could not read {}: {e}", path.display()))?;
    let mut text = String::new();
    file.take(MAX_JSON_BYTES + 1)
        .read_to_string(&mut text)
        .map_err(|e| format!("could not read {} as text: {e}", path.display()))?;
    if text.len() as u64 > MAX_JSON_BYTES {
        return Err("the file is too large for a saved-filters file (limit 1 MB)".into());
    }
    Ok(text)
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
pub async fn save_settings(
    app: tauri::AppHandle,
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
    notify_settings_changed(&app);
    Ok(view(&state))
}

/// CSV separator and decimal separator (validated through `CsvOptions`; a decimal comma next
/// to a comma separator is refused).
#[tauri::command]
pub async fn save_csv_options(
    app: tauri::AppHandle,
    state: State<'_, AppState>,
    separator: String,
    decimal: String,
) -> CmdResult<SettingsView> {
    {
        let mut prefs = state.prefs.lock().expect("prefs lock");
        let candidate = Prefs {
            csv_separator: separator,
            csv_decimal: decimal,
            ..prefs.clone()
        };
        candidate.csv_options().map_err(err)?;
        candidate.save(&state.config_dir).map_err(err)?;
        *prefs = candidate;
    }
    notify_settings_changed(&app);
    Ok(view(&state))
}

/// The interface language preference (`system` or a language code); tells every window.
#[tauri::command]
pub async fn save_language(
    app: tauri::AppHandle,
    state: State<'_, AppState>,
    language: String,
) -> CmdResult<SettingsView> {
    if !crate::prefs::LANGUAGE_CHOICES.contains(&language.as_str()) {
        return Err(format!("unknown language {language:?}"));
    }
    {
        let mut prefs = state.prefs.lock().expect("prefs lock");
        let candidate = Prefs {
            language,
            ..prefs.clone()
        };
        candidate.save(&state.config_dir).map_err(err)?;
        *prefs = candidate;
    }
    notify_settings_changed(&app);
    Ok(view(&state))
}

/// "Check for updates automatically" (B7). Takes effect at once: the main window reads it.
#[tauri::command]
pub async fn save_auto_update_check(
    app: tauri::AppHandle,
    state: State<'_, AppState>,
    enabled: bool,
) -> CmdResult<SettingsView> {
    {
        let mut prefs = state.prefs.lock().expect("prefs lock");
        let candidate = Prefs {
            auto_update_check: enabled,
            ..prefs.clone()
        };
        candidate.save(&state.config_dir).map_err(err)?;
        *prefs = candidate;
    }
    notify_settings_changed(&app);
    Ok(view(&state))
}

/// The UI tells the shell which language it resolved (`system` depends on the OS): the native
/// menu is rebuilt and the titles of open windows follow. Unchanged language = nothing to do.
#[tauri::command]
pub async fn set_ui_language(
    app: tauri::AppHandle,
    state: State<'_, AppState>,
    language: String,
) -> CmdResult<()> {
    let language = crate::menu::known_language(&language).to_string();
    {
        let mut current = state.ui_language.lock().expect("language lock");
        if *current == language {
            return Ok(());
        }
        current.clone_from(&language);
    }
    crate::windows::apply_language(&app, &language).map_err(err)
}

/// Tells every window (the main window reloads its snapshot) that the settings changed.
fn notify_settings_changed(app: &tauri::AppHandle) {
    let _ = app.emit("settings-changed", ());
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

// async + worker thread: copies the snapshot out of the synced folder and hashes it
#[tauri::command]
pub async fn load_snapshot(app: tauri::AppHandle) -> CmdResult<LoadedSnapshot> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        let root = shared_root(&state)?;
        let loaded = Loader {
            public_key: &state.public_key,
            cache_dir: state.cache_dir.clone(),
            app_version: state.version.clone(),
        }
        .load(&root)
        .map_err(err)?;
        let organisation_key = organisation_for(&state, &loaded.path)?;
        *state.current.lock().expect("current lock") = Some(CurrentSnapshot {
            path: loaded.path.clone(),
            snapshot: loaded.snapshot.clone(),
            seq: loaded.seq,
            published_at: loaded.published_at.clone(),
            organisation_key,
        });
        // what became of the unsent changes (applied, conflicts, overtaken): runs for every load,
        // the main window's and the Settings window's, and on the first load after a start
        reconcile_queue(&state, &loaded.path);
        // the main window refreshes when the Settings window loaded the snapshot
        let _ = app.emit("snapshot-loaded", loaded.seq);
        Ok(loaded)
    })
    .await
    .map_err(|e| format!("loading the snapshot failed to run: {e}"))?
}

/// `reconcile` the user's queue with a new snapshot. A queue that cannot be read or reconciled
/// must not fail loading the snapshot; the error is kept for the status line (otherwise sent
/// changes would wait for ever without a word).
fn reconcile_queue(state: &AppState, snapshot: &std::path::Path) {
    let outcome = (|| -> Result<(), String> {
        let conn = explorer_core::db::open_readonly(snapshot).map_err(|e| e.to_string())?;
        let mut slot = state.queue.lock().expect("queue lock");
        state.ensure_queue(&mut slot)?;
        if let Some(queue) = slot.as_mut() {
            explorer_core::reconcile::reconcile(&conn, queue).map_err(|e| e.to_string())?;
        }
        Ok(())
    })();
    *state.reconcile_error.lock().expect("reconcile lock") = outcome
        .err()
        .map(|e| format!("Sent changes could not be compared with the new data: {e}"));
}

fn organisation_for(state: &AppState, path: &std::path::Path) -> CmdResult<String> {
    if let Some(key) = state
        .prefs
        .lock()
        .expect("prefs lock")
        .organisation_key
        .clone()
        .filter(|k| !k.trim().is_empty())
    {
        return Ok(key);
    }
    let conn = explorer_core::db::open_readonly(path).map_err(err)?;
    Ok(explorer_core::query::view::guess_organisation_key(&conn)
        .map_err(err)?
        .unwrap_or_default())
}

/// What the Settings window shows about the snapshot the app is reading right now.
#[derive(Serialize)]
pub struct SnapshotInfo {
    pub seq: u64,
    pub snapshot: String,
    pub published_at: String,
    pub path: String,
}

#[tauri::command]
pub async fn snapshot_info(state: State<'_, AppState>) -> CmdResult<Option<SnapshotInfo>> {
    Ok(state
        .current
        .lock()
        .expect("current lock")
        .as_ref()
        .map(|c| SnapshotInfo {
            seq: c.seq,
            snapshot: c.snapshot.clone(),
            published_at: c.published_at.clone(),
            path: c.path.to_string_lossy().into_owned(),
        }))
}

/// Cheap poll (plan B2): verify and parse `manifest.json` only; never copies or prunes anything.
#[derive(Serialize)]
pub struct ManifestPeek {
    pub seq: u64,
    pub published_at: String,
}

#[tauri::command]
pub async fn peek_snapshot(app: tauri::AppHandle) -> CmdResult<ManifestPeek> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        let root = shared_root(&state)?;
        let path = explorer_core::snapshot::data_root(&root).join("manifest.json");
        let bytes =
            explorer_core::signing::read_verified(&state.public_key, &path, "manifest.json")
                .map_err(err)?;
        let manifest = explorer_core::manifest::Manifest::parse(&bytes).map_err(err)?;
        Ok(ManifestPeek {
            seq: manifest.seq,
            published_at: manifest.published_at,
        })
    })
    .await
    .map_err(|e| format!("manifest check failed to run: {e}"))?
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn json_text_is_read_and_size_limited() {
        let dir = std::env::temp_dir().join(format!("b12-json-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let small = dir.join("small.json");
        std::fs::write(&small, "{\"version\":1}").unwrap();
        assert_eq!(read_json_text(&small).unwrap(), "{\"version\":1}");
        let big = dir.join("big.json");
        std::fs::write(&big, vec![b'a'; (MAX_JSON_BYTES + 1) as usize]).unwrap();
        assert!(read_json_text(&big).unwrap_err().contains("too large"));
        let binary = dir.join("bin.json");
        std::fs::write(&binary, [0xff, 0xfe, 0x00]).unwrap();
        assert!(read_json_text(&binary).is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
