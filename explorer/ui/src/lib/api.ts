// The only place that calls Tauri's invoke. Components import `api`, so tests mock the IPC
// layer (`mockIPC` from @tauri-apps/api/mocks) and never touch a real backend.
import { invoke } from "@tauri-apps/api/core";
import type {
  Counts,
  Entity,
  ExportOutcome,
  FolderCheck,
  InstallStarted,
  LoadedSnapshot,
  ManifestPeek,
  QueryRequest,
  RecordDetail,
  SettingsView,
  SnapshotInfo,
  UpdateCheck,
  UpdateOffer,
  ViewMeta,
  ViewResult,
  WrittenChangeset,
} from "./types";

export const api = {
  getSettings: () => invoke<SettingsView>("get_settings"),
  pickFolder: () => invoke<string | null>("pick_folder"),
  checkFolder: (path: string) => invoke<FolderCheck>("check_folder", { path }),
  createSubfolder: (path: string) => invoke<string>("create_subfolder", { path }),
  saveSettings: (sharedRoot: string | null, userName: string | null) =>
    invoke<SettingsView>("save_settings", { sharedRoot, userName }),
  saveCsvOptions: (separator: string, decimal: string) =>
    invoke<SettingsView>("save_csv_options", { separator, decimal }),
  loadSnapshot: () => invoke<LoadedSnapshot>("load_snapshot"),
  snapshotInfo: () => invoke<SnapshotInfo | null>("snapshot_info"),
  peekSnapshot: () => invoke<ManifestPeek>("peek_snapshot"),
  collectionCounts: () => invoke<Counts>("collection_counts"),
  viewColumns: (entity: Entity) => invoke<ViewMeta>("view_columns", { entity }),
  runQuery: (request: QueryRequest, withFacets: boolean) =>
    invoke<ViewResult>("run_query", { request, withFacets }),
  getRecord: (entity: Entity, id: string) => invoke<RecordDetail>("get_record", { entity, id }),
  exportRows: (request: QueryRequest, format: "xlsx" | "csv") =>
    invoke<ExportOutcome>("export_rows", { request, format }),
  openSettings: () => invoke<void>("open_settings"),
  openAbout: () => invoke<void>("open_about"),
  writeTestChangeset: (baseSnapshotSeq: number) =>
    invoke<WrittenChangeset>("write_test_changeset", { baseSnapshotSeq }),
  checkUpdate: () => invoke<UpdateCheck>("check_update"),
  installUpdate: (offer: UpdateOffer) => invoke<InstallStarted>("install_update", { offer }),
};

export type Api = typeof api;

/** Backend errors arrive as plain strings. */
export function errorText(e: unknown): string {
  return typeof e === "string" ? e : e instanceof Error ? e.message : String(e);
}
