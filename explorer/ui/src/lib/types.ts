// Shapes returned by the Tauri commands in explorer/src-tauri/src/commands.rs.
// Keep in step with the Rust structs; there is no generated binding yet.

export interface SettingsView {
  shared_root: string | null;
  user: string;
  app_version: string;
  config_dir: string;
  cache_dir: string;
}

export interface FolderCheck {
  exists: boolean;
  has_subfolder: boolean;
  has_manifest: boolean;
}

export type SnapshotSource = { kind: "verified" } | { kind: "cached"; reason: string };

export interface LoadedSnapshot {
  seq: number;
  snapshot: string;
  published_at: string;
  counts: { proposals: number; projects: number };
  path: string;
  source: SnapshotSource;
}

export interface WrittenChangeset {
  path: string;
}

export interface UpdateOffer {
  version: string;
  source: "github" | "shared-folder" | string;
  [key: string]: unknown;
}

export interface UpdateCheck {
  offer: UpdateOffer | null;
  github_unreachable: string | null;
}

export interface InstallStarted {
  message: string;
}

export type StatusKind = "ok" | "info" | "warning" | "error";
export interface StatusMessage {
  kind: StatusKind;
  text: string;
}
