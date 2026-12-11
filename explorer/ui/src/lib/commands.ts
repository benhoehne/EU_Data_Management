// One dispatcher for every command of the command map (plan B0 item 8). Fed by the native menu
// (`menu-command` event) and by the window's keydown handler; both may deliver the same key press
// (WebView2 may let the page see accelerators too), so a repeat within 150 ms is dropped.
import { listen } from "@tauri-apps/api/event";
import { api } from "./api";
import { app, safeOff } from "./app-state.svelte";
import { browse } from "./browse.svelte";
import { edits } from "./edit.svelte";
import { msg, type MessageKey } from "./i18n/index.svelte";
import { ui } from "./ui.svelte";

export type CommandId =
  | "find"
  | "export"
  | "settings"
  | "about"
  | "reload"
  | "filters"
  | "columns"
  | "show-proposals"
  | "show-projects"
  | "show-matches"
  | "show-conflicts"
  | "toggle-inspector"
  | "send-changes"
  | "show-pending"
  | "add-field"
  | "edit-value"
  | "set-pi"
  | "match-with"
  | "pi-missing"
  | "select-all";

const lastRun = new Map<string, number>();

/** Tests only: forget earlier runs so the 150 ms double-delivery guard does not span tests. */
export function resetCommandGuard() {
  lastRun.clear();
}

const isListView = () => app.view === "proposals" || app.view === "projects";

function needRow(key: MessageKey): boolean {
  if (isListView() && browse.selectedId) return true;
  edits.notice = msg("info", key);
  return false;
}

/** `force`: a choice from a menu is never a double delivery (the 150 ms guard is for key + native menu). */
export function runCommand(id: string, now = performance.now(), force = false) {
  if (!force && now - (lastRun.get(id) ?? -1000) < 150) return;
  lastRun.set(id, now);
  switch (id as CommandId) {
    case "find": {
      const input = document.getElementById("search") as HTMLInputElement | null;
      input?.focus();
      input?.select();
      break;
    }
    case "export":
      ui.closePopovers();
      ui.exportOpen = true;
      break;
    case "settings":
      void api.openSettings();
      break;
    case "about":
      void api.openAbout();
      break;
    case "reload":
      void app.reload();
      break;
    case "filters":
      ui.columnsOpen = false;
      ui.filtersOpen = !ui.filtersOpen;
      break;
    case "columns":
      ui.filtersOpen = false;
      ui.columnsOpen = !ui.columnsOpen;
      break;
    case "show-proposals":
      void app.show("proposals");
      break;
    case "show-projects":
      void app.show("projects");
      break;
    case "show-matches":
      void app.show("matches");
      break;
    case "show-conflicts":
      void app.show("conflicts");
      break;
    case "toggle-inspector":
      ui.inspectorOpen = !ui.inspectorOpen;
      break;
    case "send-changes":
      // a field that is still being typed is committed first (blur), `send` waits for it
      (document.activeElement as HTMLElement | null)?.blur?.();
      void edits.send();
      break;
    case "show-pending":
      ui.pendingOpen = true;
      break;
    case "add-field":
      ui.addFieldOpen = true;
      break;
    case "edit-value":
      if (needRow("cmd.selectRowEdit")) {
        ui.inspectorOpen = true;
        ui.editRequest++;
      }
      break;
    case "set-pi":
      if (isListView() && browse.targetIds().length) ui.piOpen = true;
      else edits.notice = msg("info", "cmd.selectRowsPi");
      break;
    case "match-with":
      if (needRow("cmd.selectRowMatch")) ui.matchWithOpen = true;
      break;
    case "select-all": {
      // the native Edit > Select All item owns Cmd/Ctrl+A (macOS sends it to the web view as selectAll:),
      // so it is routed here: a text field selects its text, the table ticks every row of the filter
      const el = document.activeElement as HTMLElement | null;
      if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) el.select();
      else if (el?.closest(".grid-scroll") && isListView()) void browse.markAll();
      else document.execCommand("selectAll");
      break;
    }
    case "pi-missing":
      if (isListView() && browse.meta?.columns.some((c) => c.key === "field:pi")) void browse.setPiMissing(!browse.piMissing);
      break;
  }
}

const isMac = () => /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

/** Shortcut table: key (lower case) + shift -> command. Modifier is Cmd on macOS, Ctrl elsewhere. */
const SHORTCUTS: { key: string; shift?: boolean; alt?: boolean; id: CommandId }[] = [
  { key: "f", id: "find" },
  { key: "e", id: "export" },
  { key: ",", id: "settings" },
  { key: "r", id: "reload" },
  { key: "f", shift: true, id: "filters" },
  { key: "c", shift: true, id: "columns" },
  { key: "1", id: "show-proposals" },
  { key: "2", id: "show-projects" },
  { key: "3", id: "show-matches" },
  { key: "4", id: "show-conflicts" },
  { key: "i", alt: true, id: "toggle-inspector" },
  { key: "s", id: "send-changes" },
  { key: "n", shift: true, id: "add-field" },
  { key: "p", shift: true, id: "set-pi" },
  { key: "m", shift: true, id: "match-with" },
];

export function shortcutFor(e: KeyboardEvent): CommandId | null {
  const mod = isMac() ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey;
  if (!mod) return null;
  const key = e.key.toLowerCase();
  const hit = SHORTCUTS.find(
    (s) => (s.key === key || s.key === e.code.replace("Key", "").replace("Digit", "").toLowerCase()) &&
      !!s.shift === e.shiftKey && !!s.alt === e.altKey,
  );
  return hit?.id ?? null;
}

/** Install keyboard and menu handlers; returns the cleanup. */
export function installCommands(): () => void {
  const onKey = (e: KeyboardEvent) => {
    const id = shortcutFor(e);
    if (!id) return;
    e.preventDefault();
    runCommand(id);
  };
  window.addEventListener("keydown", onKey);
  let off: (() => void) | undefined;
  let stopped = false;
  listen<string>("menu-command", (event) => runCommand(event.payload)).then((fn) => {
    if (stopped) safeOff(fn);
    else off = fn;
  });
  return () => {
    stopped = true;
    window.removeEventListener("keydown", onKey);
    safeOff(off);
  };
}

