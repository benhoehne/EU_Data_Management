import { mockIPC } from "@tauri-apps/api/mocks";
import { resetCommandGuard } from "../lib/commands";
import { app } from "../lib/app-state.svelte";
import { browse } from "../lib/browse.svelte";
import { edits } from "../lib/edit.svelte";
import { applyLanguagePref } from "../lib/i18n/index.svelte";
import { savedFilters } from "../lib/saved-filters.svelte";
import { teams } from "../lib/teams.svelte";
import { ui } from "../lib/ui.svelte";
import { createBackend, type MockOptions } from "../mock/backend";

export function useMock(options: MockOptions = { proposals: 30, projects: 5 }) {
  const backend = createBackend(options);
  mockIPC(backend.handler as never, { shouldMockEvents: true });
  return backend;
}

/** The state objects are singletons (one per window); tests start from a clean slate. */
export function resetState() {
  applyLanguagePref("en");
  resetCommandGuard();
  app.view = "proposals";
  app.settings = null;
  app.snapshot = null;
  app.snapshotStatus = null;
  app.counts = null;
  app.latestSeq = null;
  app.updateOffer = null;
  app.loadingSnapshot = false;
  app.startupChecked = false;
  app.lastUpdateCheck = 0;
  app.updateNoticeDismissed = false;
  browse.entity = "proposals";
  browse.meta = null;
  browse.visible = [];
  browse.search = "";
  browse.multi = {};
  browse.contains = {};
  browse.ranges = {};
  browse.sort = null;
  browse.piMissing = false;
  browse.marks = {};
  browse.marked = [];
  browse.teamMarks = {};
  browse.teamPeerMarks = {};
  browse.answerColumns = [];
  browse.total = 0;
  browse.unfilteredTotal = 0;
  browse.chips = [];
  browse.summary = "";
  browse.facets = [];
  browse.columnKeys = [];
  browse.pages = {};
  browse.error = null;
  browse.loading = false;
  browse.selectedIndex = null;
  browse.selectedId = null;
  browse.detail = null;
  browse.detailError = null;
  ui.inspectorOpen = false;
  ui.filtersOpen = false;
  ui.columnsOpen = false;
  ui.savedOpen = false;
  browse.activeSaved = null;
  savedFilters.reset();
  ui.exportOpen = false;
  ui.pendingOpen = false;
  ui.addFieldOpen = false;
  ui.piOpen = false;
  ui.teamOpen = false;
  ui.matchWithOpen = false;
  ui.addChoiceFor = null;
  ui.matchKind = null;
  ui.editRequest = 0;
  edits.reset();
  teams.reset();
  ui.contextMenu = null;
  localStorage.clear();
}
