<script lang="ts">
  // B6a bulk PI entry: one value for all selected rows, one changeset (one `set_value` per row).
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { api } from "../lib/api";
  import { browse } from "../lib/browse.svelte";
  import { count } from "../lib/format";
  import { edits } from "../lib/edit.svelte";
  import { msg, t } from "../lib/i18n/index.svelte";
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
    edits.notice = text.trim()
      ? msg("info", "pi.queued", { pi: text.trim(), n: ids.length })
      : msg("info", "pi.cleared", { n: ids.length });
  }
</script>

<Sheet open={ui.piOpen} title={ids.length === 1 ? t("pi.title") : t("pi.titleN", { n: count(ids.length) })} id="pi" onclose={() => (ui.piOpen = false)}>
  <form onsubmit={submit} novalidate>
    <p class="muted">{ids.length === 1 ? t("pi.introOne") : t("pi.introMany", { n: count(ids.length) })}</p>
    <label class="field">{t("pi.label")}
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
      <p class="small muted">{t("pi.clearHint")}</p>
    {/if}
    {#if problem}
      <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>{t("status.error")}</strong> {problem}</span></p>
    {/if}
    <div class="sheet-actions">
      <button type="button" onclick={() => (ui.piOpen = false)}>{t("common.cancel")}</button>
      <button type="submit" class="primary" disabled={busy || ids.length === 0}>{text.trim() ? t("pi.set") : t("pi.clear")}</button>
    </div>
  </form>
</Sheet>
