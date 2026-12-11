// Copying values (B9a Part 3b). The web view's Clipboard API is enough (the Tauri 2 web views allow
// `navigator.clipboard.writeText` from a user gesture); no clipboard plugin and no extra capability.
// Values are copied as displayed (localised numbers and dates), so they paste into a spreadsheet the
// way the table shows them. Feedback goes to the status line ("Copied").
import { edits } from "./edit.svelte";
import { msg } from "./i18n/index.svelte";
import type { MessageKey } from "./i18n/en";

let clearTimer: ReturnType<typeof setTimeout> | undefined;

/** Write text to the clipboard; returns whether it worked. */
export async function writeClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through to the legacy path */
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.cssText = "position:fixed;inset-block-start:0;inset-inline-start:0;opacity:0";
    const before = document.activeElement as HTMLElement | null;
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    before?.focus?.();
    return ok;
  } catch {
    return false;
  }
}

/** A short status-line message that goes away by itself (unless something else replaced it). */
export function flash(key: MessageKey, params?: Record<string, string | number>, kind: "ok" | "info" | "warning" = "ok") {
  const message = msg(kind, key, params);
  edits.notice = message;
  clearTimeout(clearTimer);
  clearTimer = setTimeout(() => {
    if (edits.notice === message) edits.notice = null;
  }, 5000);
}

/** Copy and say so in the status line (`done` is the message key shown on success). */
export async function copyText(text: string, done: MessageKey = "copy.done", params?: Record<string, string | number>) {
  const ok = await writeClipboard(text);
  if (ok) flash(done, params);
  else flash("copy.failed", undefined, "warning");
  return ok;
}
