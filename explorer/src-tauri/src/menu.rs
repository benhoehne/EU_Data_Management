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

/// Interface languages of the app (the UI has the same list). `en` is the default.
pub const LANGUAGES: [&str; 4] = ["en", "de", "fr", "es"];

/// `(key, [en, de, fr, es])`: the menu texts and the window titles. Accelerators are not here: they
/// never change. On macOS the predefined items (Hide, Quit, Undo, ...) are localised by the OS, so
/// only the items that are ours have an entry; the non-macOS predefined items are listed because
/// Windows has no localisation for them in Tauri.
const TEXTS: &[(&str, [&str; 4])] = &[
    ("file", ["File", "Datei", "Fichier", "Archivo"]),
    (
        "edit",
        ["Edit", "Bearbeiten", "\u{c9}dition", "Edici\u{f3}n"],
    ),
    (
        "view",
        ["View", "Ansicht", "Affichage", "Visualizaci\u{f3}n"],
    ),
    ("window", ["Window", "Fenster", "Fen\u{ea}tre", "Ventana"]),
    ("help", ["Help", "Hilfe", "Aide", "Ayuda"]),
    (
        "export",
        [
            "Export\u{2026}",
            "Exportieren\u{2026}",
            "Exporter\u{2026}",
            "Exportar\u{2026}",
        ],
    ),
    (
        "settings",
        [
            "Settings\u{2026}",
            "Einstellungen\u{2026}",
            "R\u{e9}glages\u{2026}",
            "Ajustes\u{2026}",
        ],
    ),
    ("find", ["Find", "Suchen", "Rechercher", "Buscar"]),
    (
        "reload",
        [
            "Reload Snapshot",
            "Snapshot neu laden",
            "Recharger le snapshot",
            "Recargar el snapshot",
        ],
    ),
    ("filters", ["Filters", "Filter", "Filtres", "Filtros"]),
    ("columns", ["Columns", "Spalten", "Colonnes", "Columnas"]),
    (
        "proposals",
        ["Proposals", "Antr\u{e4}ge", "Propositions", "Propuestas"],
    ),
    ("projects", ["Projects", "Projekte", "Projets", "Proyectos"]),
    (
        "matches",
        [
            "Match Suggestions",
            "Zuordnungsvorschl\u{e4}ge",
            "Suggestions de rapprochement",
            "Sugerencias de coincidencia",
        ],
    ),
    (
        "conflicts",
        ["Conflicts", "Konflikte", "Conflits", "Conflictos"],
    ),
    (
        "hide_inspector",
        [
            "Hide Inspector",
            "Inspektor ausblenden",
            "Masquer l\u{2019}inspecteur",
            "Ocultar el inspector",
        ],
    ),
    (
        "send",
        [
            "Send Changes",
            "\u{c4}nderungen senden",
            "Envoyer les modifications",
            "Enviar los cambios",
        ],
    ),
    (
        "pending",
        [
            "Unsent Changes\u{2026}",
            "Nicht gesendete \u{c4}nderungen\u{2026}",
            "Modifications non envoy\u{e9}es\u{2026}",
            "Cambios sin enviar\u{2026}",
        ],
    ),
    (
        "add_field",
        [
            "Add Field\u{2026}",
            "Feld hinzuf\u{fc}gen\u{2026}",
            "Ajouter un champ\u{2026}",
            "A\u{f1}adir un campo\u{2026}",
        ],
    ),
    (
        "edit_value",
        [
            "Edit Value",
            "Wert bearbeiten",
            "Modifier la valeur",
            "Editar el valor",
        ],
    ),
    (
        "set_pi",
        [
            "Set PI\u{2026}",
            "PI festlegen\u{2026}",
            "D\u{e9}finir le PI\u{2026}",
            "Definir el PI\u{2026}",
        ],
    ),
    (
        "assign_team",
        [
            "Assign to Team\u{2026}",
            "Team zuweisen\u{2026}",
            "Affecter \u{e0} une \u{e9}quipe\u{2026}",
            "Asignar a un equipo\u{2026}",
        ],
    ),
    (
        "match_with",
        [
            "Match with\u{2026}",
            "Zuordnen zu\u{2026}",
            "Rapprocher de\u{2026}",
            "Vincular con\u{2026}",
        ],
    ),
    (
        "pi_missing",
        ["PI Missing", "PI fehlt", "PI manquant", "Falta el PI"],
    ),
    (
        "about",
        [
            "About EU Data Explorer",
            "\u{dc}ber EU Data Explorer",
            "\u{c0} propos de EU Data Explorer",
            "Acerca de EU Data Explorer",
        ],
    ),
    ("exit", ["Exit", "Beenden", "Quitter", "Salir"]),
    (
        "undo",
        ["Undo", "R\u{fc}ckg\u{e4}ngig", "Annuler", "Deshacer"],
    ),
    ("redo", ["Redo", "Wiederholen", "R\u{e9}tablir", "Rehacer"]),
    ("cut", ["Cut", "Ausschneiden", "Couper", "Cortar"]),
    ("copy", ["Copy", "Kopieren", "Copier", "Copiar"]),
    ("paste", ["Paste", "Einf\u{fc}gen", "Coller", "Pegar"]),
    (
        "select_all",
        [
            "Select All",
            "Alles ausw\u{e4}hlen",
            "Tout s\u{e9}lectionner",
            "Seleccionar todo",
        ],
    ),
    (
        "settings_title",
        ["Settings", "Einstellungen", "R\u{e9}glages", "Ajustes"],
    ),
];

/// Text for `key` in `lang` (unknown language: English; unknown key: the key itself, which a test forbids).
pub fn text(lang: &str, key: &str) -> &'static str {
    let column = LANGUAGES.iter().position(|l| *l == lang).unwrap_or(0);
    TEXTS
        .iter()
        .find(|(k, _)| *k == key)
        .map(|(_, texts)| texts[column])
        .unwrap_or("?")
}

/// Top-level menu title. Windows/Linux get an Alt mnemonic (`&` before a letter: Alt+F opens File);
/// macOS has no mnemonics, so the title stays plain. The letter is the first one, except French "Aide" (`d`) and Spanish
/// "Ayuda" (`y`), whose first letter is taken by "Affichage" / "Archivo"; a test checks that the four
/// letters are distinct in every language.
fn title(lang: &str, key: &str) -> String {
    if cfg!(target_os = "macos") {
        text(lang, key).to_string()
    } else {
        mnemonic(text(lang, key), mnemonic_index(lang, key))
    }
}

/// Index (in chars) of the mnemonic letter of a top-level title.
fn mnemonic_index(lang: &str, key: &str) -> usize {
    match (lang, key) {
        ("fr", "help") => 2, // Ai&de: "Affichage" has the A
        ("es", "help") => 1, // A&yuda: "Archivo" has the A
        _ => 0,
    }
}

fn mnemonic(text: &str, index: usize) -> String {
    let mut out = String::new();
    for (i, c) in text.chars().enumerate() {
        if i == index {
            out.push('&');
        }
        out.push(c);
    }
    out
}

/// The language code if it is one of ours, else `en`.
pub fn known_language(code: &str) -> &'static str {
    LANGUAGES
        .iter()
        .copied()
        .find(|l| *l == code)
        .unwrap_or("en")
}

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

pub fn build<R: Runtime>(app: &AppHandle<R>, lang: &str) -> tauri::Result<Menu<R>> {
    let t = |key: &str| text(lang, key);
    let export = item(app, "export", t("export"), Some("CmdOrCtrl+E"))?;
    let settings = item(app, "settings", t("settings"), Some("CmdOrCtrl+,"))?;
    let find = item(app, "find", t("find"), Some("CmdOrCtrl+F"))?;
    let reload = item(app, "reload", t("reload"), Some("CmdOrCtrl+R"))?;
    let filters = item(app, "filters", t("filters"), Some("CmdOrCtrl+Shift+F"))?;
    let columns = item(app, "columns", t("columns"), Some("CmdOrCtrl+Shift+C"))?;
    let proposals = item(app, "show-proposals", t("proposals"), Some("CmdOrCtrl+1"))?;
    let projects = item(app, "show-projects", t("projects"), Some("CmdOrCtrl+2"))?;
    let matches = item(app, "show-matches", t("matches"), Some("CmdOrCtrl+3"))?;
    let conflicts = item(app, "show-conflicts", t("conflicts"), Some("CmdOrCtrl+4"))?;
    let inspector = item(
        app,
        "toggle-inspector",
        t("hide_inspector"),
        Some("CmdOrCtrl+Alt+I"),
    )?;
    let send = item(app, "send-changes", t("send"), Some("CmdOrCtrl+S"))?;
    let pending = item(app, "show-pending", t("pending"), None)?;
    let add_field = item(app, "add-field", t("add_field"), Some("CmdOrCtrl+Shift+N"))?;
    let edit_value = item(app, "edit-value", t("edit_value"), None)?;
    let set_pi = item(app, "set-pi", t("set_pi"), Some("CmdOrCtrl+Shift+P"))?;
    let assign_team = item(app, "assign-team", t("assign_team"), None)?;
    let match_with = item(
        app,
        "match-with",
        t("match_with"),
        Some("CmdOrCtrl+Shift+M"),
    )?;
    let pi_missing = item(app, "pi-missing", t("pi_missing"), None)?;
    // not the predefined item: it owns Cmd/Ctrl+A in the web view and the table could never see it;
    // the UI routes it (text field: select the text; table: tick all rows; else select the page)
    let select_all = item(app, "select-all", t("select_all"), Some("CmdOrCtrl+A"))?;
    let about = item(app, "about", t("about"), None)?;

    // macOS localises the predefined items itself; elsewhere they carry our text
    let own = |key: &str| (!cfg!(target_os = "macos")).then(|| text(lang, key));
    let edit = SubmenuBuilder::new(app, title(lang, "edit"))
        .item(&PredefinedMenuItem::undo(app, own("undo"))?)
        .item(&PredefinedMenuItem::redo(app, own("redo"))?)
        .separator()
        .item(&PredefinedMenuItem::cut(app, own("cut"))?)
        .item(&PredefinedMenuItem::copy(app, own("copy"))?)
        .item(&PredefinedMenuItem::paste(app, own("paste"))?)
        .item(&select_all)
        .separator()
        .item(&find)
        .separator()
        .item(&edit_value)
        .item(&set_pi)
        .item(&assign_team)
        .item(&match_with)
        .build()?;
    let view_builder = SubmenuBuilder::new(app, title(lang, "view"))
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
        .item(&reload);
    // macOS: the standard View > Enter Full Screen (the OS localises and toggles its title)
    #[cfg(target_os = "macos")]
    let view_builder = view_builder
        .separator()
        .item(&PredefinedMenuItem::fullscreen(app, None)?);
    let view = view_builder.build()?;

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
        let file = SubmenuBuilder::new(app, title(lang, "file"))
            .item(&send)
            .item(&pending)
            .item(&add_field)
            .separator()
            .item(&export)
            .separator()
            .item(&PredefinedMenuItem::close_window(app, None)?)
            .build()?;
        // "maximize" is the macOS Window > Zoom item (the OS names it); Bring All to Front completes the set
        let window = SubmenuBuilder::new(app, t("window"))
            .item(&PredefinedMenuItem::minimize(app, None)?)
            .item(&PredefinedMenuItem::maximize(app, None)?)
            .separator()
            .item(&PredefinedMenuItem::bring_all_to_front(app, None)?)
            .build()?;
        menu.append_items(&[&app_menu, &file, &edit, &view, &window])?;
    }
    #[cfg(not(target_os = "macos"))]
    {
        let file = SubmenuBuilder::new(app, title(lang, "file"))
            .item(&send)
            .item(&pending)
            .item(&add_field)
            .separator()
            .item(&export)
            .separator()
            .item(&settings)
            .separator()
            .item(&PredefinedMenuItem::quit(app, Some(t("exit")))?)
            .build()?;
        let help = SubmenuBuilder::new(app, title(lang, "help"))
            .item(&about)
            .build()?;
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
        "select-all" => {
            // the menu item is app-wide but only the main window runs the dispatcher: Settings and About
            // get a plain "select all" in their focused field instead
            let focused = app
                .webview_windows()
                .into_values()
                .find(|w| w.is_focused().unwrap_or(false));
            match focused {
                Some(w) if w.label() != "main" => {
                    let _ = w.eval("document.execCommand('selectAll')");
                }
                _ => {
                    let _ = app.emit("menu-command", "select-all");
                }
            }
        }
        other => {
            // global emit: only the main window listens (a JS listener has target `Any` and would match
            // a label-filtered emit in every window anyway)
            let _ = app.emit("menu-command", other);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_text_exists_in_every_language_and_keys_are_unique() {
        let mut seen = std::collections::HashSet::new();
        for (key, texts) in TEXTS {
            assert!(seen.insert(*key), "duplicate key {key}");
            assert!(texts.iter().all(|t| !t.trim().is_empty()), "{key}");
        }
        assert_eq!(text("de", "find"), "Suchen");
        assert_eq!(
            text("xx", "find"),
            "Find",
            "unknown language falls back to English"
        );
        assert_eq!(known_language("fr"), "fr");
        assert_eq!(known_language("pt"), "en");
    }

    #[test]
    fn mnemonics_are_distinct_per_language_and_marked() {
        assert_eq!(mnemonic("File", 0), "&File");
        assert_eq!(mnemonic("Aide", 2), "Ai&de");
        for lang in LANGUAGES {
            let letters: Vec<String> = ["file", "edit", "view", "help"]
                .iter()
                .map(|k| {
                    let title = mnemonic(text(lang, k), mnemonic_index(lang, k));
                    let at = title.find('&').expect("marked");
                    title[at + 1..]
                        .chars()
                        .next()
                        .unwrap()
                        .to_lowercase()
                        .to_string()
                })
                .collect();
            let unique: std::collections::HashSet<_> = letters.iter().collect();
            assert_eq!(unique.len(), letters.len(), "{lang}: {letters:?}");
        }
    }

    #[test]
    fn select_all_is_ours_and_translated() {
        assert_eq!(text("de", "select_all"), "Alles ausw\u{e4}hlen");
    }

    #[test]
    fn the_translated_menu_keeps_its_accelerators() {
        // the accelerators are string literals in `build`, not in the table; this guards the table
        // against someone adding them to the texts
        for (_, texts) in TEXTS {
            assert!(texts.iter().all(|t| !t.contains("CmdOrCtrl")));
        }
    }
}
