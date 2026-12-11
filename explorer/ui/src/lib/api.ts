// The only place that calls Tauri's invoke. Components import `api`, so tests mock the IPC
// layer (`mockIPC` from @tauri-apps/api/mocks) and never touch a real backend.
import { invoke } from "@tauri-apps/api/core";
import type {
  FolderCheck,
  InstallStarted,
  LoadedSnapshot,
  SettingsView,
  UpdateCheck,
  UpdateOffer,
  WrittenChangeset,
} from "./types";

export const api = {
  getSettings: () => invoke<SettingsView>("get_settings"),
  pickFolder: () => invoke<string | null>("pick_folder"),
  checkFolder: (path: string) => invoke<FolderCheck>("check_folder", { path }),
  createSubfolder: (path: string) => invoke<string>("create_subfolder", { path }),
  saveSettings: (sharedRoot: string | null, userName: string | null) =>
    invoke<SettingsView>("save_settings", { sharedRoot, userName }),
  loadSnapshot: () => invoke<LoadedSnapshot>("load_snapshot"),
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
