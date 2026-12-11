//! Update commands: check GitHub Releases (primary) or the shared folder (fallback), then
//! install a verified installer.
//!
//! The blocking network and disk work runs on a worker thread (`spawn_blocking`); the commands
//! are `async` so a slow connection can never freeze the window.
//!
//! Windows: the NSIS setup is `currentUser`, so `/S /UPDATE /R` needs no admin rights; the setup
//! closes this process (CheckIfAppIsRunning), replaces the files and relaunches the app.
//! macOS: the verified `.app.tar.gz` is unpacked next to the running bundle, validated (bundle id
//! and version), swapped in by two renames (rollback on failure) and the app relaunches itself.
//! The macOS app is not Developer-ID signed; an archive downloaded by the app carries no
//! quarantine flag, so the new bundle starts without a Gatekeeper prompt.

use explorer_core::release::{self, UpdateOffer};
use explorer_core::updater::{UpdateCheck, Updater};
use tauri::{AppHandle, Manager};

use crate::state::AppState;

#[derive(serde::Serialize)]
pub struct InstallStarted {
    pub staged: String,
    pub message: String,
}

fn updater<'a>(
    state: &'a AppState,
    root: Option<&'a std::path::Path>,
) -> Result<Updater<'a>, String> {
    Ok(Updater {
        public_key: &state.public_key,
        http: &state.http,
        github: &state.github,
        shared_root: root,
        platform: release::current_platform().ok_or("updates are not supported on this OS")?,
        current: &state.version,
    })
}

#[tauri::command]
pub async fn check_update(app: AppHandle) -> Result<UpdateCheck, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        let root = state.shared_root();
        updater(&state, root.as_deref())?
            .check()
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| format!("update check failed to run: {e}"))?
}

#[tauri::command]
pub async fn install_update(app: AppHandle, offer: UpdateOffer) -> Result<InstallStarted, String> {
    #[cfg(target_os = "macos")]
    {
        // Refuse before downloading anything when the bundle cannot be replaced in place.
        let bundle = running_bundle()?;
        explorer_core::release::swap::check_replaceable(&bundle).map_err(|e| e.to_string())?;
    }
    let version = offer.version.clone();
    let handle = app.clone();
    let staged = tauri::async_runtime::spawn_blocking(move || {
        let state = handle.state::<AppState>();
        let root = state.shared_root();
        updater(&state, root.as_deref())?
            .stage(&offer, &state.update_dir)
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| format!("update failed to run: {e}"))??;

    launch(&app, &staged, &version).await
}

#[cfg(windows)]
async fn launch(
    app: &AppHandle,
    staged: &std::path::Path,
    _version: &str,
) -> Result<InstallStarted, String> {
    std::process::Command::new(staged)
        .args(release::nsis_update_args())
        .spawn()
        .map_err(|e| format!("could not start the installer: {e}"))?;
    // The setup waits for this process to end and relaunches the new version.
    let handle = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_millis(500));
        handle.exit(0);
    });
    Ok(InstallStarted {
        staged: staged.to_string_lossy().into_owned(),
        message: "Installing - the app restarts in a moment.".into(),
    })
}

#[cfg(target_os = "macos")]
fn running_bundle() -> Result<std::path::PathBuf, String> {
    let exe = std::env::current_exe().map_err(|e| format!("cannot locate the app: {e}"))?;
    release::swap::bundle_from_exe(&exe).map_err(|e| e.to_string())
}

/// Called once at startup: remove `.old-*` / `.update-*` leftovers of an earlier update.
/// Best effort, never fatal.
pub fn cleanup_after_update() {
    #[cfg(target_os = "macos")]
    if let Ok(bundle) = running_bundle() {
        std::thread::spawn(move || {
            release::swap::cleanup_leftovers(&bundle);
        });
    }
}

#[cfg(target_os = "macos")]
async fn launch(
    app: &AppHandle,
    staged: &std::path::Path,
    version: &str,
) -> Result<InstallStarted, String> {
    let bundle = running_bundle()?;
    let archive = staged.to_path_buf();
    let bundle_id = app.config().identifier.clone();
    let (b, v) = (bundle.clone(), version.to_string());
    tauri::async_runtime::spawn_blocking(move || {
        release::swap::install_archive(&archive, &b, &bundle_id, &v)
    })
    .await
    .map_err(|e| format!("update failed to run: {e}"))?
    .map_err(|e| e.to_string())?;

    // The new bundle is in place. A detached shell waits for this process to end, then opens it
    // as a new instance; the new app removes the moved-aside old bundle on startup.
    std::process::Command::new("/bin/sh")
        .args(["-c", "sleep 1; /usr/bin/open -n \"$0\"", &bundle.to_string_lossy()])
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn()
        .map_err(|e| {
            format!("the update is installed, but the app could not restart itself ({e}); please start it again")
        })?;
    let handle = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_millis(500));
        handle.exit(0);
    });
    Ok(InstallStarted {
        staged: bundle.to_string_lossy().into_owned(),
        message: "Installing - the app restarts in a moment.".into(),
    })
}

#[cfg(not(any(windows, target_os = "macos")))]
async fn launch(
    _app: &AppHandle,
    _staged: &std::path::Path,
    _version: &str,
) -> Result<InstallStarted, String> {
    Err("updates are not supported on this OS".into())
}

#[cfg(test)]
mod tests {
    //! The Windows uninstaller (`nsis/hooks.nsh`) cannot parse JSON: it decides whether a queue
    //! file still holds unsent changes from one line of the pretty-printed file. These tests pin
    //! that line to the real serialisation, so a format change cannot silently disable the warning.

    use explorer_core::changeset::{EntityType, Operation};
    use explorer_core::pending::PendingQueue;

    /// What the hook does: `StrCpy $5 $4 13 2` on every line, compared with the empty marker.
    fn nsis_says_empty(file_text: &str) -> bool {
        file_text
            .lines()
            .any(|line| line.get(2..15) == Some("\"entries\": []"))
    }

    #[test]
    fn pending_queue_marker_matches_the_installer() {
        let hook = include_str!("../nsis/hooks.nsh");
        assert!(hook.contains("StrCpy $5 $4 13 2"));
        assert!(hook.contains("'\"entries\": []'"));
        assert!(hook.contains("pending-*.json"));

        let dir = tempfile::tempdir().unwrap();
        let mut queue = PendingQueue::open(dir.path(), "tester").unwrap();
        let id = queue
            .add(
                Operation::SetValue {
                    entity_type: EntityType::Proposal,
                    entity_id: "9d9d4c9e-6f0e-4a55-8d0e-0e7f2f1d0a01".into(),
                    field_id: "0b6f7a52-1b0b-4d0e-9b3b-6a7c3f9a2c10".into(),
                    base_value_version: 0,
                    value: serde_json::json!("x"),
                },
                1,
                None,
            )
            .unwrap();
        let file = PendingQueue::file_for(dir.path(), "tester");
        assert!(file
            .file_name()
            .unwrap()
            .to_string_lossy()
            .starts_with("pending-"));
        assert!(!nsis_says_empty(&std::fs::read_to_string(&file).unwrap()));

        queue.remove(&[id]).unwrap();
        assert!(nsis_says_empty(&std::fs::read_to_string(&file).unwrap()));
    }
}
