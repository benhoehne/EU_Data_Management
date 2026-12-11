<script lang="ts">
  // B6a bulk PI entry: one value for all selected rows, one changeset (one `set_value` per row).
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { api } from "../lib/api";
  import { browse } from "../lib/browse.svelte";
  import { count } from "../lib/format";
  import { edits } from "../lib/edit.svelte";
  import { ui } from "../lib/ui.svelte";
  import Sheet from "./Sheet.svelte";

  let ids = $state<string[]>([]);
  let text = $state("");
  let options = $state<{ value: string; count: number }[]>([]);
  let problem = $state<string | null>(null);
  let busy = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;

  $effect(() => {
    if (ui.piOpen) {
      ids = browse.targetIds();
      text = "";
      problem = null;
      options = [];
      void suggest("");
    }
  });

  async function suggest(value: string) {
    try {
      options = await api.piSuggestions(browse.entity, value);
    } catch {
      options = [];
    }
  }

  async function submit(ev: SubmitEvent) {
    ev.preventDefault();
    busy = true;
    problem = null;
    const failed = await edits.setPi(ids, text);
    busy = false;
    if (failed) return (problem = failed);
    ui.piOpen = false;
    browse.clearMarks();
    edits.notice = {
      kind: "info",
      text: text.trim()
        ? `PI “${text.trim()}” queued for ${count(ids.length)} row${ids.length === 1 ? "" : "s"}. Send changes to share it.`
        : `PI cleared for ${count(ids.length)} row${ids.length === 1 ? "" : "s"}. Send changes to share it.`,
    };
  }
</script>

<Sheet open={ui.piOpen} title={ids.length === 1 ? "Set PI" : `Set PI for ${count(ids.length)} rows`} id="pi" onclose={() => (ui.piOpen = false)}>
  <form onsubmit={submit} novalidate>
    <p class="muted">
      The same name for {ids.length === 1 ? "this row" : `all ${count(ids.length)} rows`}. It goes out as one file with one change per row.
      Rows that already have exactly this PI are skipped.
    </p>
    <label class="field">PI
      <input
        type="text"
        bind:value={text}
        list="pi-sheet-list"
        autocomplete="off"
        oninput={() => {
          clearTimeout(timer);
          timer = setTimeout(() => suggest(text), 120);
        }}
      />
    </label>
    <datalist id="pi-sheet-list">{#each options as o (o.value)}<option value={o.value}>{o.value} ({o.count})</option>{/each}</datalist>
    {#if !text.trim()}
      <p class="small muted">Leave empty to clear the PI of the selected rows.</p>
    {/if}
    {#if problem}
      <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>Error:</strong> {problem}</span></p>
    {/if}
    <div class="sheet-actions">
      <button type="button" onclick={() => (ui.piOpen = false)}>Cancel</button>
      <button type="submit" class="primary" disabled={busy || ids.length === 0}>{text.trim() ? "Set PI" : "Clear PI"}</button>
    </div>
  </form>
</Sheet>
