//! EU Data Explorer - prototype P0 shell (plan step P0.1).

mod browse;
mod commands;
mod edits;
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
            let language = app
                .state::<state::AppState>()
                .ui_language
                .lock()
                .unwrap()
                .clone();
            app.set_menu(menu::build(app.handle(), &language)?)?;
            update::cleanup_after_update();
            Ok(())
        })
        .on_menu_event(|app, event| menu::on_event(app, event.id().as_ref()))
        .invoke_handler(tauri::generate_handler![
            commands::get_settings,
            commands::pick_folder,
            commands::save_json_file,
            commands::open_json_file,
            commands::check_folder,
            commands::create_subfolder,
            commands::save_settings,
            commands::save_csv_options,
            commands::save_language,
            commands::set_ui_language,
            commands::save_auto_update_check,
            commands::load_snapshot,
            commands::snapshot_info,
            commands::peek_snapshot,
            browse::collection_counts,
            browse::view_columns,
            browse::run_query,
            browse::get_record,
            browse::export_rows,
            edits::pending_summary,
            edits::discard_pending,
            edits::undo_conflict_discard,
            edits::dismiss_held_outcomes,
            edits::send_changes,
            edits::edit_state,
            edits::refresh_peers,
            edits::set_field_value,
            edits::set_field_values,
            edits::set_pi,
            edits::pi_suggestion_list,
            edits::list_conflicts,
            edits::resolve_pending_conflict,
            edits::list_fields,
            edits::define_field,
            edits::add_choices,
            edits::list_teams,
            edits::my_teams,
            edits::list_known_names,
            edits::team_status,
            edits::set_team,
            edits::assign_team,
            edits::record_team_info,
            edits::list_candidates,
            edits::decide_candidate,
            edits::pair_overlaps,
            edits::create_manual_match,
            edits::merge_history,
            edits::undo_merge,
            windows::open_settings,
            windows::open_about,
            commands::write_test_changeset,
            update::check_update,
            update::install_update,
        ])
        .run(tauri::generate_context!())
        .expect("error while running the EU Data Explorer");
}
