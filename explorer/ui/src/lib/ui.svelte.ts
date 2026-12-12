import type { MatchKind } from "./types";

/** Docked inspector width (rem): default, narrowest and widest. The widest also leaves the table room (see `inspectorRem`). */
export const INSPECTOR_DEFAULT = 21;
export const INSPECTOR_MIN = 16;
export const INSPECTOR_MAX = 40;
const SIDEBAR_REM = 14;
const CONTENT_MIN_REM = 28;

function storedInspectorWidth(): number {
  try {
    const n = Number(localStorage.getItem("inspector:width"));
    return Number.isFinite(n) && n > 0 ? Math.min(INSPECTOR_MAX, Math.max(INSPECTOR_MIN, n)) : INSPECTOR_DEFAULT;
  } catch {
    return INSPECTOR_DEFAULT;
  }
}

/** Transient UI state of the main window (open panes, popovers, sheets). */
class UiState {
  inspectorOpen = $state(false);
  filtersOpen = $state(false);
  columnsOpen = $state(false);
  /** B12: the saved-filters popover. */
  savedOpen = $state(false);
  exportOpen = $state(false);
  /** B6 sheets (modal dialogs over the content, brief section 3). */
  pendingOpen = $state(false);
  addFieldOpen = $state(false);
  piOpen = $state(false);
  /** B14: the bulk "Assign to team" sheet. */
  teamOpen = $state(false);
  matchWithOpen = $state(false);
  /** "Add choice" for this field id. */
  addChoiceFor = $state<string | null>(null);
  /** The kind pre-selected in "Match with...". */
  matchKind = $state<MatchKind | null>(null);
  /** Bumped by Enter in the table / Edit Value: the inspector focuses its first field. */
  editRequest = $state(0);
  /** `col` = the cell the menu was opened on (column index in the shown columns), when there is one. */
  contextMenu = $state<{ x: number; y: number; index: number; col?: number | null } | null>(null);

  /** Width the user chose for the docked inspector (rem), kept on this computer. */
  inspectorWidth = $state(storedInspectorWidth());
  /** Width of the app in rem (0 until measured, e.g. in tests): bounds the inspector so the table keeps room. */
  appRem = $state(0);
  /** A drag on the inspector's edge is running: the layout follows without its slide animation. */
  resizingInspector = $state(false);

  /** The widest the docked inspector may be now: 40 rem, and the table keeps at least 28 rem next to the sidebar. */
  inspectorMax = $derived(this.appRem > 0 ? Math.max(INSPECTOR_MIN, Math.min(INSPECTOR_MAX, this.appRem - SIDEBAR_REM - CONTENT_MIN_REM)) : INSPECTOR_MAX);
  /** The width in use (rem): the chosen one within the limits of the window. */
  inspectorRem = $derived(Math.min(this.inspectorMax, Math.max(INSPECTOR_MIN, this.inspectorWidth)));

  /** Set the docked width (`null` = the default); `persist` is off while the pointer is still dragging. */
  setInspectorWidth(rem: number | null, persist = true) {
    this.inspectorWidth = rem === null ? INSPECTOR_DEFAULT : Math.min(INSPECTOR_MAX, Math.max(INSPECTOR_MIN, Math.round(rem * 100) / 100));
    if (!persist) return;
    try {
      if (rem === null) localStorage.removeItem("inspector:width");
      else localStorage.setItem("inspector:width", String(this.inspectorWidth));
    } catch {
      /* storage unavailable: the choice just does not persist */
    }
  }

  /** The inspector is a modal sheet instead of a docked pane (same breakpoint as `@container app` in app.css). */
  sheetMode = $state(false);

  closePopovers() {
    this.filtersOpen = false;
    this.columnsOpen = false;
    this.savedOpen = false;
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
  ui.appRem = width > 0 ? width / root : 0;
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
