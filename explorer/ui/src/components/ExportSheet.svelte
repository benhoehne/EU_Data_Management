<script lang="ts">
  // HIG sheets.md > Best practices / > Desktop (macOS): a modal sheet over the window with a clear
  // default action; Esc cancels. The text shown is the same filter documentation that goes into the
  // file (Filter sheet / companion .txt), see brief section 5.
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import { api, errorText } from "../lib/api";
  import { app } from "../lib/app-state.svelte";
  import { browse } from "../lib/browse.svelte";
  import { brussels, count } from "../lib/format";
  import type { StatusMessage } from "../lib/types";
  import { ui } from "../lib/ui.svelte";

  let dialog: HTMLDialogElement;
  let format = $state<"xlsx" | "csv">("xlsx");
  let busy = $state(false);
  let result = $state<StatusMessage | null>(null);

  const sortLabel = $derived.by(() => {
    const key = browse.sort?.key;
    if (!key) return "default order";
    const label = browse.meta?.columns.find((c) => c.key === key)?.label ?? key;
    return `${label}, ${browse.sort?.dir === "desc" ? "descending" : "ascending"}`;
  });

  const sep = $derived(
    { ";": "semicolon (;)", ",": "comma (,)", "\t": "tab", "|": "bar (|)" }[app.settings?.csv_separator ?? ";"] ?? "semicolon (;)",
  );

  $effect(() => {
    if (ui.exportOpen && !dialog.open) {
      result = null;
      dialog.showModal();
    } else if (!ui.exportOpen && dialog.open) {
      dialog.close();
    }
  });

  async function run() {
    busy = true;
    result = null;
    try {
      const outcome = await api.exportRows(browse.request(1), format);
      result = outcome.saved
        ? {
            kind: "ok",
            text: `${count(outcome.rows)} rows saved to ${outcome.saved}${outcome.companion ? ` (filter summary: ${outcome.companion})` : ""}`,
          }
        : { kind: "info", text: "Export cancelled." };
    } catch (e) {
      result = { kind: "error", text: errorText(e) };
    } finally {
      busy = false;
    }
  }
</script>

<dialog
  bind:this={dialog}
  class="sheet"
  aria-labelledby="export-title"
  onclose={() => (ui.exportOpen = false)}
>
  <h2 id="export-title">Export rows</h2>
  <p>
    <strong>{count(browse.total)}</strong> of {count(browse.unfilteredTotal)} rows, all of the filter (not only the rows
    on screen), {browse.shown.length} visible columns, sorted by {sortLabel}.
  </p>

  <fieldset>
    <legend>Format</legend>
    <label class="check"><input type="radio" name="format" value="xlsx" bind:group={format} /> Excel workbook (.xlsx)
      <span class="muted small">real numbers and dates, filter on a second sheet</span></label>
    <label class="check"><input type="radio" name="format" value="csv" bind:group={format} /> CSV (.csv)
      <span class="muted small">UTF-8, separator {sep}, decimal "{app.settings?.csv_decimal ?? ","}" - change in Settings; filter in a companion .txt</span></label>
  </fieldset>

  <div class="filter-doc">
    <h3>Filter documented in the file</h3>
    <p class="selectable">
      {browse.summary || "No filters"}<br />
      <span class="muted">
        {#if app.snapshot}Snapshot {app.snapshot.seq}, published {brussels(app.snapshot.published_at)} · {/if}Europe/Brussels
      </span>
    </p>
  </div>

  {#if result}
    <p class="status status-{result.kind}" role="status">
      {#if result.kind === "ok"}<CircleCheck size={16} aria-hidden="true" />{:else}<TriangleAlert size={16} aria-hidden="true" />{/if}
      <span><strong>{result.kind === "ok" ? "OK:" : result.kind === "error" ? "Error:" : "Note:"}</strong> {result.text}</span>
    </p>
  {/if}

  <div class="sheet-actions">
    <button type="button" onclick={() => (ui.exportOpen = false)}>{result?.kind === "ok" ? "Close" : "Cancel"}</button>
    <button type="button" class="primary" disabled={busy || browse.total === 0} onclick={run}>
      {busy ? "Exporting…" : "Export…"}
    </button>
  </div>
</dialog>
