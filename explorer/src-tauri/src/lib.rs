//! EU Data Explorer - prototype P0 shell (plan step P0.1).

mod commands;
mod state;
mod update;

use tauri::Manager;

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            let config_dir = app.path().app_config_dir()?;
            let cache_dir = app.path().app_local_data_dir()?;
            std::fs::create_dir_all(&config_dir)?;
            std::fs::create_dir_all(&cache_dir)?;
            let version = app.package_info().version.clone();
            app.manage(state::AppState::new(config_dir, cache_dir, version)?);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::get_settings,
            commands::pick_folder,
            commands::check_folder,
            commands::create_subfolder,
            commands::save_settings,
            commands::load_snapshot,
            commands::write_test_changeset,
            update::check_update,
            update::install_update,
        ])
        .run(tauri::generate_context!())
        .expect("error while running the EU Data Explorer");
}
