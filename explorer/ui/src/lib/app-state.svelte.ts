import { listen } from "@tauri-apps/api/event";
import { api, errorText } from "./api";
import { browse } from "./browse.svelte";
import { edits } from "./edit.svelte";
import { applyLanguagePref, msg } from "./i18n/index.svelte";
import { teams } from "./teams.svelte";
import type {
  Counts,
  Entity,
  LoadedSnapshot,
  SettingsView,
  StatusMessage,
  PeerStatus,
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
export const UPDATE_CHECK_MS = 24 * 60 * 60 * 1000; // B7: look for a new app version at start and daily
const UPDATE_RETRY_MS = 60 * 60 * 1000; // after a failed check (offline, proxy): try again in an hour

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
  /** True once the first update check of this start ran (kept for tests). */
  startupChecked = false;
  /** B7: when the last automatic update check started (ms); 0 = not yet. */
  lastUpdateCheck = 0;
  /** B7: "Later" hides the notice for this version until the next start. */
  updateNoticeDismissed = $state(false);
  /** D19: what the last peer scan found (changes by others that are not published yet). */
  peers = $state<PeerStatus | null>(null);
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
      await teams.load(); // before the table asks for columns: other teams' columns are hidden by default
      // the new snapshot was reconciled with the unsent changes by the backend: show the outcome
      await edits.refreshSummary();
      await this.scanPeers(true); // before the list loads, so it already carries the peers' values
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

  /** Automatic update check (B7): at start, then every 24 hours while running (the 2-minute poll
   *  and the window focus call this; it does nothing until 24 hours have passed). Never blocks
   *  (async IPC), never shows an error, and does nothing when the user switched it off. */
  async checkUpdateQuietly() {
    if (this.settings?.auto_update_check === false) return;
    const now = Date.now();
    if (this.lastUpdateCheck && now - this.lastUpdateCheck < UPDATE_CHECK_MS) return;
    this.lastUpdateCheck = now;
    this.startupChecked = true;
    try {
      const offer = (await api.checkUpdate()).offer;
      if (offer?.version !== this.updateOffer?.version) this.updateNoticeDismissed = false;
      this.updateOffer = offer;
    } catch {
      this.lastUpdateCheck = now - UPDATE_CHECK_MS + UPDATE_RETRY_MS;
      /* the Settings window shows update errors */
    }
  }

  /**
   * D19: rescan the other users' sent changes. Quiet: a folder that cannot be read leaves the last
   * result; nothing is shown as an error (the overlay is a convenience). Returns true if the overlay changed.
   */
  async scanPeers(force = false): Promise<boolean> {
    try {
      const status = await api.refreshPeers(force);
      this.peers = status;
      return status.changed;
    } catch {
      return false;
    }
  }

  /** Window focus / timer: rescan and, only if something changed, let list and inspector catch up. */
  async refreshPeers() {
    if (!this.snapshot || this.loadingSnapshot) return;
    if (await this.scanPeers()) {
      if (this.view === "proposals" || this.view === "projects") {
        await Promise.all([browse.refresh(false, false), edits.loadState(browse.selectedId)]);
      }
    }
  }

  /** Poll on window focus and every two minutes; returns a stop function. */
  startPolling(): () => void {
    const check = () => {
      void this.checkManifest();
      void this.refreshPeers();
      void this.checkUpdateQuietly();
    };
    window.addEventListener("focus", check);
    this.pollTimer = setInterval(check, POLL_MS);
    return () => {
      window.removeEventListener("focus", check);
      clearInterval(this.pollTimer);
    };
  }

  /** The name in Settings changed: teams, columns and the open record follow it. */
  async refreshForUser() {
    await teams.load();
    await this.scanPeers(true); // the guards depend on who the user is
    await edits.afterChange();
    if (browse.selectedId) await browse.loadDetail(browse.selectedId);
  }

  /** Settings window and About: follow a language chosen in another window (`settings-changed`). */
  async listenSettings(): Promise<() => void> {
    const offs = await Promise.all([
      listen("settings-changed", () => void this.init()),
      // B11: the main window discarded or sent a queued team change: the Team choice follows
      listen("pending-changed", () => void teams.loadStatus()),
    ]);
    return () => offs.forEach(safeOff);
  }

  /** Backend events: settings saved (maybe a new folder) and snapshot loaded from the Settings window. */
  async listenBackend(): Promise<() => void> {
    const offs = await Promise.all([
      listen("settings-changed", async () => {
        const before = this.settings?.shared_root;
        const userBefore = this.settings?.user;
        await this.init();
        // a new name changes which team fields are open to the user (B9)
        if (this.settings && this.settings.user !== userBefore && this.snapshot) await this.refreshForUser();
        void this.checkUpdateQuietly(); // the automatic check may just have been switched on
        // only a different folder needs a new snapshot; a name or CSV change must not reset the view
        if (this.settings?.shared_root && this.settings.shared_root !== before) await this.reload();
      }),
      listen("pending-changed", () => void edits.refreshSummary()),
      // B11: the team was changed in the Settings window; the guards, the inspector and the peer overlay follow
      listen("team-changed", () => void (this.snapshot ? this.refreshForUser() : teams.load())),
      listen("snapshot-loaded", async () => {
        if (!this.loadingSnapshot) await this.reload();
      }),
    ]);
    return () => offs.forEach(safeOff);
  }
}

export const app = new AppState();
