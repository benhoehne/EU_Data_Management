import { listen } from "@tauri-apps/api/event";
import { api, errorText } from "./api";
import { browse } from "./browse.svelte";
import { edits } from "./edit.svelte";
import { applyLanguagePref, msg } from "./i18n/index.svelte";
import type {
  Counts,
  Entity,
  LoadedSnapshot,
  SettingsView,
  StatusMessage,
  UpdateOffer,
} from "./types";

/** Unlisten without ever throwing (the window may already be closing). */
export function safeOff(off: unknown) {
  if (typeof off !== "function") return;
  try {
    void Promise.resolve(off()).catch(() => {});
  } catch {
    /* already gone */
  }
}

export type View = "proposals" | "projects" | "matches" | "conflicts";

export const POLL_MS = 2 * 60 * 1000; // plan B2: re-check the manifest every 2 minutes and on focus

/** Shared UI state (Svelte 5 runes). One instance per window. */
class AppState {
  view = $state<View>("proposals");
  settings = $state<SettingsView | null>(null);
  snapshot = $state<LoadedSnapshot | null>(null);
  snapshotStatus = $state<StatusMessage | null>(null);
  counts = $state<Counts | null>(null);
  /** Newest `seq` seen in the shared folder's manifest (polling); > snapshot.seq offers "Reload". */
  latestSeq = $state<number | null>(null);
  updateOffer = $state<UpdateOffer | null>(null);
  loadingSnapshot = $state(false);
  /** The update check runs once per start. */
  startupChecked = false;
  private pollTimer: ReturnType<typeof setInterval> | undefined;

  newSnapshotAvailable = $derived(
    this.latestSeq !== null && this.snapshot !== null && this.latestSeq > this.snapshot.seq,
  );

  async init() {
    try {
      this.settings = await api.getSettings();
      this.applyLanguage();
    } catch (e) {
      this.snapshotStatus = { kind: "error", text: errorText(e) };
    }
  }

  /** Applies the stored language to this window and tells the shell, which relabels the native menu. */
  applyLanguage() {
    const locale = applyLanguagePref(this.settings?.language);
    void api.setUiLanguage(locale).catch(() => {});
  }

  /** Main window start: settings, then snapshot and first view. */
  async start() {
    await this.init();
    if (this.settings?.shared_root) await this.reload();
    void this.checkUpdateQuietly();
  }

  /** Load the newest snapshot, then counts and the current view. */
  async reload() {
    this.loadingSnapshot = true;
    try {
      const snap = await api.loadSnapshot();
      this.snapshot = snap;
      this.latestSeq = snap.seq;
      this.snapshotStatus =
        snap.source.kind === "cached"
          ? msg("warning", "snapshot.cached", { reason: snap.source.reason })
          : msg("ok", "snapshot.verified");
      this.counts = await api.collectionCounts();
      // the new snapshot was reconciled with the unsent changes by the backend: show the outcome
      await edits.refreshSummary();
      if (this.view === "proposals" || this.view === "projects") {
        // keep the user's filters, sort and selection across a reload
        if (browse.meta && browse.entity === this.view) await browse.rebase();
        else await browse.open(this.view);
        if (browse.selectedId) await edits.loadState(browse.selectedId);
      } else {
        await edits.reloadView();
      }
    } catch (e) {
      this.snapshotStatus = { kind: "error", text: errorText(e) };
    } finally {
      this.loadingSnapshot = false;
    }
  }

  /** Settings window: load the snapshot (the main window picks the change up from the backend event). */
  async loadSnapshotOnly() {
    this.snapshot = null;
    try {
      this.snapshot = await api.loadSnapshot();
      this.snapshotStatus =
        this.snapshot.source.kind === "cached"
          ? msg("warning", "snapshot.cached", { reason: this.snapshot.source.reason })
          : msg("ok", "snapshot.verified");
    } catch (e) {
      this.snapshotStatus = { kind: "error", text: errorText(e) };
    }
  }

  async show(view: View) {
    this.view = view;
    if (view === "conflicts") await edits.loadConflicts();
    if (view === "matches") await edits.loadCandidates();
    if (view === "proposals" || view === "projects") {
      if (browse.meta === null || browse.entity !== view) await browse.open(view);
    }
  }

  async openRecord(entity: Entity, id: string, acronym: string | null) {
    this.view = entity;
    await browse.openLinked(entity, id, acronym);
  }

  async checkManifest() {
    if (!this.settings?.shared_root || !this.snapshot) return;
    try {
      this.latestSeq = (await api.peekSnapshot()).seq;
    } catch {
      /* offline or still syncing: keep what we know, the status line shows the loaded snapshot */
    }
  }

  async checkUpdateQuietly() {
    if (this.startupChecked) return;
    this.startupChecked = true;
    try {
      this.updateOffer = (await api.checkUpdate()).offer;
    } catch {
      /* the Settings window shows update errors */
    }
  }

  /** Poll on window focus and every two minutes; returns a stop function. */
  startPolling(): () => void {
    const check = () => void this.checkManifest();
    window.addEventListener("focus", check);
    this.pollTimer = setInterval(check, POLL_MS);
    return () => {
      window.removeEventListener("focus", check);
      clearInterval(this.pollTimer);
    };
  }

  /** Settings window and About: follow a language chosen in another window (`settings-changed`). */
  async listenSettings(): Promise<() => void> {
    const off = await listen("settings-changed", () => void this.init());
    return () => safeOff(off);
  }

  /** Backend events: settings saved (maybe a new folder) and snapshot loaded from the Settings window. */
  async listenBackend(): Promise<() => void> {
    const offs = await Promise.all([
      listen("settings-changed", async () => {
        const before = this.settings?.shared_root;
        await this.init();
        // only a different folder needs a new snapshot; a name or CSV change must not reset the view
        if (this.settings?.shared_root && this.settings.shared_root !== before) await this.reload();
      }),
      listen("pending-changed", () => void edits.refreshSummary()),
      listen("snapshot-loaded", async () => {
        if (!this.loadingSnapshot) await this.reload();
      }),
    ]);
    return () => offs.forEach(safeOff);
  }
}

export const app = new AppState();
