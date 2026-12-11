//! Settings and About windows. Both load the same UI bundle, routed by `?window=`.
//!
//! Tauri: building a window deadlocks on Windows when it happens in a synchronous command or an
//! event handler, so every caller is async (`open_*` commands) or spawns onto the async runtime
//! (menu events).

use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};

fn open(
    app: &AppHandle,
    label: &str,
    title: &str,
    query: &str,
    size: (f64, f64),
) -> Result<(), String> {
    if let Some(existing) = app.get_webview_window(label) {
        let _ = existing.unminimize();
        existing.show().map_err(|e| e.to_string())?;
        return existing.set_focus().map_err(|e| e.to_string());
    }
    WebviewWindowBuilder::new(
        app,
        label,
        WebviewUrl::App(format!("index.html?{query}").into()),
    )
    .title(title)
    .inner_size(size.0, size.1)
    .min_inner_size(size.0.min(420.0), 320.0)
    .resizable(label == "settings")
    // HIG settings.md: Settings dims minimize and maximize; About is fixed anyway
    .minimizable(false)
    .maximizable(false)
    .build()
    .map(|_| ())
    .map_err(|e| e.to_string())
}

fn language(app: &AppHandle) -> String {
    app.state::<crate::state::AppState>()
        .ui_language
        .lock()
        .expect("language lock")
        .clone()
}

/// Window titles, in the interface language.
fn title(lang: &str, label: &str) -> String {
    match label {
        "settings" => crate::menu::text(lang, "settings_title").to_string(),
        _ => crate::menu::text(lang, "about").to_string(),
    }
}

/// A new interface language: rebuild the native menu and retitle the open Settings/About windows.
pub fn apply_language(app: &AppHandle, lang: &str) -> Result<(), String> {
    let menu = crate::menu::build(app, lang).map_err(|e| e.to_string())?;
    app.set_menu(menu).map_err(|e| e.to_string())?;
    for label in ["settings", "about"] {
        if let Some(window) = app.get_webview_window(label) {
            window
                .set_title(&title(lang, label))
                .map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

pub fn open_settings_window(app: &AppHandle) -> Result<(), String> {
    open(
        app,
        "settings",
        &title(&language(app), "settings"),
        "window=settings",
        (640.0, 720.0),
    )
}

pub fn open_about_window(app: &AppHandle) -> Result<(), String> {
    open(
        app,
        "about",
        &title(&language(app), "about"),
        "window=about",
        (460.0, 520.0),
    )
}

#[tauri::command]
pub async fn open_settings(app: AppHandle) -> Result<(), String> {
    open_settings_window(&app)
}

#[tauri::command]
pub async fn open_about(app: AppHandle) -> Result<(), String> {
    open_about_window(&app)
}
