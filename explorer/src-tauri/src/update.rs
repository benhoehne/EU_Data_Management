//! Update commands: check GitHub Releases (primary) or the shared folder (fallback), then
//! install a verified installer.
//!
//! The blocking network and disk work runs on a worker thread (`spawn_blocking`); the commands
//! are `async` so a slow connection can never freeze the window.
//!
//! Windows: the NSIS setup is `currentUser`, so `/S /UPDATE /R` needs no admin rights; the setup
//! closes this process (CheckIfAppIsRunning), replaces the files and relaunches the app.
//! macOS: a running bundle cannot replace itself; the verified download is revealed in Finder
//! (automatic replacement is part of step B7).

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

    launch(&app, &staged)
}

#[cfg(windows)]
fn launch(app: &AppHandle, staged: &std::path::Path) -> Result<InstallStarted, String> {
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

#[cfg(not(windows))]
fn launch(_app: &AppHandle, staged: &std::path::Path) -> Result<InstallStarted, String> {
    std::process::Command::new("open")
        .arg("-R")
        .arg(staged)
        .spawn()
        .map_err(|e| format!("could not reveal the update: {e}"))?;
    Ok(InstallStarted {
        staged: staged.to_string_lossy().into_owned(),
        message: format!(
            "The verified update is at {}. Quit the app, unpack it and replace the old app.",
            staged.display()
        ),
    })
}
