//! EU Data Explorer - prototype P0 shell (plan step P0.1).

mod browse;
mod commands;
mod menu;
mod prefs;
mod state;
mod update;
mod windows;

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
            update::cleanup_after_update();
            Ok(())
        })
        .menu(menu::build)
        .on_menu_event(|app, event| menu::on_event(app, event.id().as_ref()))
        .invoke_handler(tauri::generate_handler![
            commands::get_settings,
            commands::pick_folder,
            commands::check_folder,
            commands::create_subfolder,
            commands::save_settings,
            commands::save_csv_options,
            commands::load_snapshot,
            commands::snapshot_info,
            commands::peek_snapshot,
            browse::collection_counts,
            browse::view_columns,
            browse::run_query,
            browse::get_record,
            browse::export_rows,
            windows::open_settings,
            windows::open_about,
            commands::write_test_changeset,
            update::check_update,
            update::install_update,
        ])
        .run(tauri::generate_context!())
        .expect("error while running the EU Data Explorer");
}
