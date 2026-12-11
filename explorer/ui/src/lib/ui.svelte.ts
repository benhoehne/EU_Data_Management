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
  contextMenu = $state<{ x: number; y: number; index: number } | null>(null);

  closePopovers() {
    this.filtersOpen = false;
    this.columnsOpen = false;
    this.contextMenu = null;
  }
}

export const ui = new UiState();
