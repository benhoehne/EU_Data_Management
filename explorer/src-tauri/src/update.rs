//! Install an update that `check_update` found. The installer was copied out of the shared
//! folder and verified (SHA-256 + size, named by the signed `latest.json`) before it is run.
//!
//! Windows: the NSIS setup is `currentUser`, so `/S /UPDATE /R` needs no admin rights; the setup
//! closes this process (CheckIfAppIsRunning), replaces the files and relaunches the app.
//! macOS: the bundle is replaced by hand (the app cannot overwrite itself while running), see
//! `stage_macos`.

use explorer_core::release::{self, UpdateOffer};
use tauri::State;

use crate::state::AppState;

#[derive(serde::Serialize)]
pub struct InstallStarted {
    pub staged: String,
    pub message: String,
}

#[tauri::command]
pub fn install_update(
    app: tauri::AppHandle,
    state: State<'_, AppState>,
    offer: UpdateOffer,
) -> Result<InstallStarted, String> {
    // Re-check against the signed list instead of trusting what the webview sends back.
    let root = state
        .settings
        .lock()
        .expect("settings lock")
        .shared_root
        .clone()
        .ok_or_else(|| explorer_core::Error::NotConfigured.to_string())?;
    let platform = release::current_platform().ok_or("updates are not supported on this OS")?;
    let verified = release::check_for_update(&state.public_key, &root, platform, &state.version)
        .map_err(|e| e.to_string())?
        .ok_or("no update is offered any more")?;
    if verified.file != offer.file || verified.sha256 != offer.sha256 {
        return Err("the offered update changed; please check for updates again".into());
    }
    let staged =
        release::stage_installer(&root, &verified, &state.update_dir).map_err(|e| e.to_string())?;

    #[cfg(windows)]
    {
        use std::process::Command;
        Command::new(&staged)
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
    {
        let _ = &app;
        let message = stage_macos(&staged)?;
        Ok(InstallStarted {
            staged: staged.to_string_lossy().into_owned(),
            message,
        })
    }
}

/// macOS: the update is a `.tar.gz` of the `.app`. It is staged next to the user's apps and
/// revealed in Finder; replacing a running bundle automatically is done in a later step (B7).
#[cfg(not(windows))]
fn stage_macos(staged: &std::path::Path) -> Result<String, String> {
    std::process::Command::new("open")
        .arg("-R")
        .arg(staged)
        .spawn()
        .map_err(|e| format!("could not reveal the update: {e}"))?;
    Ok(format!(
        "The verified update is at {}. Quit the app, unpack it and replace the old app.",
        staged.display()
    ))
}
