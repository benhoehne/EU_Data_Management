import type { MatchKind } from "./types";

/** Transient UI state of the main window (open panes, popovers, sheets). */
class UiState {
  inspectorOpen = $state(false);
  filtersOpen = $state(false);
  columnsOpen = $state(false);
  exportOpen = $state(false);
  /** B6 sheets (modal dialogs over the content, brief section 3). */
  pendingOpen = $state(false);
  addFieldOpen = $state(false);
  piOpen = $state(false);
  matchWithOpen = $state(false);
  /** "Add choice" for this field id. */
  addChoiceFor = $state<string | null>(null);
  /** The kind pre-selected in "Match with...". */
  matchKind = $state<MatchKind | null>(null);
  /** Bumped by Enter in the table / Edit Value: the inspector focuses its first field. */
  editRequest = $state(0);
  /** `col` = the cell the menu was opened on (column index in the shown columns), when there is one. */
  contextMenu = $state<{ x: number; y: number; index: number; col?: number | null } | null>(null);

  /** The inspector is a modal sheet instead of a docked pane (same breakpoint as `@container app` in app.css). */
  sheetMode = $state(false);

  closePopovers() {
    this.filtersOpen = false;
    this.columnsOpen = false;
    this.contextMenu = null;
  }
}

export const ui = new UiState();

/** Breakpoint below which the inspector is a sheet: 68.75 rem = 1100 px at the default text size (brief section 4). */
export const SHEET_REM = 68.75;

/** Measure the app width in rem (so larger text switches earlier, like the CSS container query). */
export function measureLayout() {
  const app = document.getElementById("app");
  const root = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  const width = app?.clientWidth ?? 0;
  // jsdom has no layout (width 0): stay docked there
  ui.sheetMode = width > 0 && width / root <= SHEET_REM;
}

/** Keep `ui.sheetMode` in step with the window and the text size; returns the cleanup. */
export function watchLayout(): () => void {
  measureLayout();
  window.addEventListener("resize", measureLayout);
  const el = document.getElementById("app");
  const ro = el && typeof ResizeObserver !== "undefined" ? new ResizeObserver(measureLayout) : null;
  if (el) ro?.observe(el);
  // a text-size change does not resize #app: observe a 1rem probe, which does resize
  const probe = document.createElement("div");
  probe.setAttribute("aria-hidden", "true");
  probe.style.cssText = "position:absolute;width:1rem;height:1rem;visibility:hidden;pointer-events:none";
  document.body.appendChild(probe);
  const probeRo = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measureLayout) : null;
  probeRo?.observe(probe);
  return () => {
    window.removeEventListener("resize", measureLayout);
    ro?.disconnect();
    probeRo?.disconnect();
    probe.remove();
  };
}
