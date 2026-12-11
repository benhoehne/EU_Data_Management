//! Native menu bar (plan B0 item 8): every command of the command map is a menu item with its
//! accelerator (`CmdOrCtrl` = ⌘ on macOS, Ctrl on Windows). Items other than Settings and About
//! are forwarded to the main window as the `menu-command` event; the UI has one dispatcher
//! (`runCommand`) that the keyboard handler uses as well.
//!
//! macOS: app menu (About, Settings, Hide, Quit), Edit with the predefined items (without them
//! copy/paste stop working in text fields) and Window. Windows has no app menu: Settings and
//! Quit live in File.

use tauri::menu::{Menu, MenuItemBuilder, PredefinedMenuItem, SubmenuBuilder};
use tauri::{AppHandle, Emitter, Manager, Runtime};

use crate::windows;

fn item<R: Runtime, M: Manager<R>>(
    app: &M,
    id: &str,
    text: &str,
    accelerator: Option<&str>,
) -> tauri::Result<tauri::menu::MenuItem<R>> {
    let builder = MenuItemBuilder::with_id(id, text);
    match accelerator {
        Some(a) => builder.accelerator(a).build(app),
        None => builder.build(app),
    }
}

pub fn build<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<Menu<R>> {
    let export = item(app, "export", "Export\u{2026}", Some("CmdOrCtrl+E"))?;
    let settings = item(app, "settings", "Settings\u{2026}", Some("CmdOrCtrl+,"))?;
    let find = item(app, "find", "Find", Some("CmdOrCtrl+F"))?;
    let reload = item(app, "reload", "Reload Snapshot", Some("CmdOrCtrl+R"))?;
    let filters = item(app, "filters", "Filters", Some("CmdOrCtrl+Shift+F"))?;
    let columns = item(app, "columns", "Columns", Some("CmdOrCtrl+Shift+C"))?;
    let proposals = item(app, "show-proposals", "Proposals", Some("CmdOrCtrl+1"))?;
    let projects = item(app, "show-projects", "Projects", Some("CmdOrCtrl+2"))?;
    let matches = item(
        app,
        "show-matches",
        "Match Suggestions",
        Some("CmdOrCtrl+3"),
    )?;
    let conflicts = item(app, "show-conflicts", "Conflicts", Some("CmdOrCtrl+4"))?;
    let inspector = item(
        app,
        "toggle-inspector",
        "Hide Inspector",
        Some("CmdOrCtrl+Alt+I"),
    )?;
    let send = item(app, "send-changes", "Send Changes", Some("CmdOrCtrl+S"))?;
    let pending = item(app, "show-pending", "Unsent Changes\u{2026}", None)?;
    let add_field = item(
        app,
        "add-field",
        "Add Field\u{2026}",
        Some("CmdOrCtrl+Shift+N"),
    )?;
    let edit_value = item(app, "edit-value", "Edit Value", None)?;
    let set_pi = item(app, "set-pi", "Set PI\u{2026}", Some("CmdOrCtrl+Shift+P"))?;
    let match_with = item(
        app,
        "match-with",
        "Match with\u{2026}",
        Some("CmdOrCtrl+Shift+M"),
    )?;
    let pi_missing = item(app, "pi-missing", "PI Missing", None)?;
    let about = item(app, "about", "About EU Data Explorer", None)?;

    let edit = SubmenuBuilder::new(app, "Edit")
        .item(&PredefinedMenuItem::undo(app, None)?)
        .item(&PredefinedMenuItem::redo(app, None)?)
        .separator()
        .item(&PredefinedMenuItem::cut(app, None)?)
        .item(&PredefinedMenuItem::copy(app, None)?)
        .item(&PredefinedMenuItem::paste(app, None)?)
        .item(&PredefinedMenuItem::select_all(app, None)?)
        .separator()
        .item(&find)
        .separator()
        .item(&edit_value)
        .item(&set_pi)
        .item(&match_with)
        .build()?;
    let view = SubmenuBuilder::new(app, "View")
        .item(&proposals)
        .item(&projects)
        .item(&matches)
        .item(&conflicts)
        .separator()
        .item(&filters)
        .item(&pi_missing)
        .item(&columns)
        .item(&inspector)
        .separator()
        .item(&reload)
        .build()?;

    let menu = Menu::new(app)?;
    #[cfg(target_os = "macos")]
    {
        let app_menu = SubmenuBuilder::new(app, "EU Data Explorer")
            .item(&about)
            .separator()
            .item(&settings)
            .separator()
            .item(&PredefinedMenuItem::services(app, None)?)
            .separator()
            .item(&PredefinedMenuItem::hide(app, None)?)
            .item(&PredefinedMenuItem::hide_others(app, None)?)
            .item(&PredefinedMenuItem::show_all(app, None)?)
            .separator()
            .item(&PredefinedMenuItem::quit(app, None)?)
            .build()?;
        let file = SubmenuBuilder::new(app, "File")
            .item(&send)
            .item(&pending)
            .item(&add_field)
            .separator()
            .item(&export)
            .separator()
            .item(&PredefinedMenuItem::close_window(app, None)?)
            .build()?;
        let window = SubmenuBuilder::new(app, "Window")
            .item(&PredefinedMenuItem::minimize(app, None)?)
            .item(&PredefinedMenuItem::maximize(app, None)?)
            .build()?;
        menu.append_items(&[&app_menu, &file, &edit, &view, &window])?;
    }
    #[cfg(not(target_os = "macos"))]
    {
        let file = SubmenuBuilder::new(app, "File")
            .item(&send)
            .item(&pending)
            .item(&add_field)
            .separator()
            .item(&export)
            .separator()
            .item(&settings)
            .separator()
            .item(&PredefinedMenuItem::quit(app, Some("Exit"))?)
            .build()?;
        let help = SubmenuBuilder::new(app, "Help").item(&about).build()?;
        menu.append_items(&[&file, &edit, &view, &help])?;
    }
    Ok(menu)
}

/// Settings and About open from Rust (they must work even if the main window's UI failed);
/// everything else is a UI command.
pub fn on_event(app: &AppHandle, id: &str) {
    match id {
        "settings" | "about" => {
            let app = app.clone();
            let id = id.to_string();
            // not on the event-handler thread: window creation deadlocks there on Windows
            tauri::async_runtime::spawn(async move {
                let _ = if id == "settings" {
                    windows::open_settings_window(&app)
                } else {
                    windows::open_about_window(&app)
                };
            });
        }
        other => {
            // global emit: only the main window listens (a JS listener has target `Any` and would match
            // a label-filtered emit in every window anyway)
            let _ = app.emit("menu-command", other);
        }
    }
}
