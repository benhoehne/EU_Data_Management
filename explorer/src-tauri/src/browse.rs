//! Commands of the main window: counts, columns, rows, record detail and export. All of them
//! are `async` and do their SQLite work on a worker thread; the logic lives in
//! `explorer_core::query::{view, detail}`.

use std::path::PathBuf;

use explorer_core::db::open_readonly;
use explorer_core::export::ExportMeta;
use explorer_core::overlay::overlay_page;
use explorer_core::pending::PendingQueue;
use explorer_core::query::detail::{record_detail, RecordDetail};
use explorer_core::query::view::{
    build_export, check_export_target, counts, run_view, view_meta, Counts, ExportFormat,
    QueryRequest, ViewMeta, ViewResult, DISPLAY_TIMEZONE,
};
use explorer_core::query::{Context, Entity};
use rusqlite::Connection;
use serde::Serialize;
use tauri::{AppHandle, Manager};
use tauri_plugin_dialog::DialogExt;

use crate::state::{AppState, CurrentSnapshot};

type CmdResult<T> = Result<T, String>;

fn err<E: std::fmt::Display>(error: E) -> String {
    error.to_string()
}

fn current(state: &AppState) -> CmdResult<CurrentSnapshot> {
    state
        .current
        .lock()
        .expect("current lock")
        .clone()
        .ok_or_else(|| "No snapshot is loaded yet.".to_string())
}

/// Opens the current snapshot read-only on a worker thread and runs `work` on it.
async fn with_snapshot<T, F>(app: AppHandle, work: F) -> CmdResult<T>
where
    T: Send + 'static,
    F: FnOnce(&Connection, &CurrentSnapshot, &AppState) -> CmdResult<T> + Send + 'static,
{
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        let snapshot = current(&state)?;
        let conn = open_readonly(&snapshot.path).map_err(err)?;
        work(&conn, &snapshot, &state)
    })
    .await
    .map_err(|e| format!("the query failed to run: {e}"))?
}

#[tauri::command]
pub async fn collection_counts(app: AppHandle) -> CmdResult<Counts> {
    with_snapshot(app, |conn, snap, _| {
        counts(conn, &snap.organisation_key).map_err(err)
    })
    .await
}

#[tauri::command]
pub async fn view_columns(app: AppHandle, entity: String) -> CmdResult<ViewMeta> {
    let entity: Entity = entity.parse().map_err(err)?;
    with_snapshot(app, move |conn, snap, _| {
        view_meta(conn, entity, &snap.organisation_key).map_err(err)
    })
    .await
}

/// A pending value shown in a cell of the list (`state`: queued, sent or conflict).
#[derive(Serialize)]
pub struct PendingCellMark {
    pub row: String,
    pub column: String,
    pub entry_id: String,
    pub state: explorer_core::overlay::MarkState,
    pub value: Option<String>,
}

/// `ViewResult` plus the pending marks of the rows. Rows already carry the pending values.
#[derive(Serialize)]
pub struct QueryAnswer {
    #[serde(flatten)]
    pub view: ViewResult,
    pub pending: Vec<PendingCellMark>,
}

/// With `pi_missing`, only records without a PI (pending PI edits counted, inherited PIs of
/// projects counted) are listed; facets, chips and the summary still describe the plain filter.
#[tauri::command]
pub async fn run_query(
    app: AppHandle,
    request: QueryRequest,
    with_facets: bool,
    pi_missing: Option<bool>,
) -> CmdResult<QueryAnswer> {
    with_snapshot(app, move |conn, snap, state| {
        let mut view =
            run_view(conn, &request, &snap.organisation_key, with_facets).map_err(err)?;
        let entity = request.entity().map_err(err)?;
        let ctx =
            Context::load(conn, entity, &snap.organisation_key, DISPLAY_TIMEZONE).map_err(err)?;
        // a queue that cannot be read must not hide the list; the status line reports it
        let mut slot = state.queue.lock().expect("queue lock");
        let _ = state.ensure_queue(&mut slot);
        let queue: Option<&PendingQueue> = slot.as_ref();
        if pi_missing == Some(true) {
            let query = ctx.parse_query(&request.params(), 200).map_err(err)?;
            let page = explorer_core::editing_view::pi_missing_page(conn, &query, &ctx, queue)
                .map_err(err)?;
            view.total = page.total;
            view.rows = page.rows;
        }
        let mut pending = Vec::new();
        if let Some(queue) = queue {
            let page = explorer_core::query::Page {
                total: view.total,
                rows: std::mem::take(&mut view.rows),
                page: view.page,
                page_size: view.page_size,
                columns: view.columns.clone(),
            };
            let overlaid = overlay_page(&ctx, &page, queue);
            for row in overlaid.rows {
                for cell in row.pending {
                    pending.push(PendingCellMark {
                        row: row.id.clone(),
                        column: cell.column,
                        entry_id: cell.mark.entry_id,
                        state: cell.mark.state,
                        value: cell.mark.value,
                    });
                }
                view.rows.push(explorer_core::query::Row {
                    id: row.id,
                    cells: row.cells,
                });
            }
        }
        Ok(QueryAnswer { view, pending })
    })
    .await
}

#[tauri::command]
pub async fn get_record(app: AppHandle, entity: String, id: String) -> CmdResult<RecordDetail> {
    let entity: Entity = entity.parse().map_err(err)?;
    with_snapshot(app, move |conn, snap, _| {
        let ctx =
            Context::load(conn, entity, &snap.organisation_key, DISPLAY_TIMEZONE).map_err(err)?;
        record_detail(conn, &ctx, &id).map_err(err)
    })
    .await
}

#[derive(Serialize)]
pub struct ExportOutcome {
    /// `None` when the user cancelled the save dialog.
    pub saved: Option<String>,
    pub companion: Option<String>,
    pub rows: u64,
}

/// Exports every row of the filter (visible columns, view sort). The save dialog is opened from
/// this async command (a blocking dialog on the main thread would deadlock on macOS).
#[tauri::command]
pub async fn export_rows(
    app: AppHandle,
    request: QueryRequest,
    format: ExportFormat,
) -> CmdResult<ExportOutcome> {
    let file = with_snapshot(app.clone(), move |conn, snap, state| {
        let options = state
            .prefs
            .lock()
            .expect("prefs lock")
            .csv_options()
            .map_err(err)?;
        let meta = ExportMeta::now_with_snapshot(snap.seq, &snap.published_at);
        build_export(
            conn,
            &request,
            &snap.organisation_key,
            format,
            &options,
            &meta,
        )
        .map_err(err)
    })
    .await?;

    let (label, extension) = match format {
        ExportFormat::Xlsx => ("Excel workbook", "xlsx"),
        ExportFormat::Csv => ("CSV (UTF-8)", "csv"),
    };
    let target = app
        .dialog()
        .file()
        .set_file_name(&file.file_name)
        .add_filter(label, &[extension])
        .blocking_save_file()
        .and_then(|p| p.into_path().ok());
    let Some(target) = target else {
        return Ok(ExportOutcome {
            saved: None,
            companion: None,
            rows: file.rows,
        });
    };
    let shared_root = app.state::<AppState>().shared_root();
    check_export_target(&target, shared_root.as_deref()).map_err(err)?;
    tauri::async_runtime::spawn_blocking(move || -> CmdResult<ExportOutcome> {
        std::fs::write(&target, &file.bytes)
            .map_err(|e| format!("could not write {}: {e}", target.display()))?;
        let companion = match &file.companion {
            Some((name, text)) => {
                let path: PathBuf = target.with_file_name(name);
                std::fs::write(&path, text)
                    .map_err(|e| format!("could not write {}: {e}", path.display()))?;
                Some(path.to_string_lossy().into_owned())
            }
            None => None,
        };
        Ok(ExportOutcome {
            saved: Some(target.to_string_lossy().into_owned()),
            companion,
            rows: file.rows,
        })
    })
    .await
    .map_err(|e| format!("the export failed to run: {e}"))?
}
