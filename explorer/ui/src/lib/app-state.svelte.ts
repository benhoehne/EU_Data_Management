import { api, errorText } from "./api";
import type { LoadedSnapshot, SettingsView, StatusMessage } from "./types";

export type View = "proposals" | "projects" | "matches" | "conflicts" | "setup";

/** Shared UI state (Svelte 5 runes). One instance per window. */
class AppState {
  view = $state<View>("setup");
  settings = $state<SettingsView | null>(null);
  snapshot = $state<LoadedSnapshot | null>(null);
  snapshotStatus = $state<StatusMessage | null>(null);
  search = $state("");
  /** The update check runs once per start, not every time the Setup view opens. */
  startupChecked = false;

  async init() {
    try {
      this.settings = await api.getSettings();
    } catch (e) {
      this.snapshotStatus = { kind: "error", text: errorText(e) };
    }
  }

  async loadSnapshot() {
    this.snapshot = null;
    try {
      const snap = await api.loadSnapshot();
      this.snapshot = snap;
      this.snapshotStatus =
        snap.source.kind === "cached"
          ? {
              kind: "warning",
              text: `showing the last good local copy - ${snap.source.reason}`,
            }
          : { kind: "ok", text: "signature and checksum verified; local copy opened read-only." };
    } catch (e) {
      this.snapshotStatus = { kind: "error", text: errorText(e) };
    }
  }
}

export const app = new AppState();
