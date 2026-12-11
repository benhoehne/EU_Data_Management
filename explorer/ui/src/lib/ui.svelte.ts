/** Transient UI state of the main window (open panes, popovers, sheets). */
class UiState {
  inspectorOpen = $state(false);
  filtersOpen = $state(false);
  columnsOpen = $state(false);
  exportOpen = $state(false);
  contextMenu = $state<{ x: number; y: number; index: number } | null>(null);

  closePopovers() {
    this.filtersOpen = false;
    this.columnsOpen = false;
    this.contextMenu = null;
  }
}

export const ui = new UiState();
