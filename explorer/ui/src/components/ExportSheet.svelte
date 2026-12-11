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
  import { columnLabel, msg, statusText, t } from "../lib/i18n/index.svelte";
  import type { StatusMessage } from "../lib/types";
  import { ui } from "../lib/ui.svelte";

  let dialog: HTMLDialogElement;
  let format = $state<"xlsx" | "csv">("xlsx");
  let busy = $state(false);
  let result = $state<StatusMessage | null>(null);

  const sortLabel = $derived.by(() => {
    const key = browse.sort?.key;
    if (!key) return t("export.sortDefault");
    const column = browse.meta?.columns.find((c) => c.key === key);
    const column_ = column ? columnLabel(column.key, column.label) : key;
    return t(browse.sort?.dir === "desc" ? "export.sortDesc" : "export.sortAsc", { column: column_ });
  });

  const sep = $derived(
    t(({ ";": "sep.semicolon", ",": "sep.comma", "\t": "sep.tab", "|": "sep.bar" } as const)[app.settings?.csv_separator as ";" | "," | "\t" | "|"] ?? "sep.semicolon"),
  );

  /** Column headers of the file in the app language, by column key (user-defined fields keep their label). */
  function headers(): Record<string, string> {
    const map: Record<string, string> = { local_id: t("col.local_id") };
    for (const c of browse.meta?.columns ?? []) if (!c.key.startsWith("field:")) map[c.key] = columnLabel(c.key, c.label);
    return map;
  }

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
      const outcome = await api.exportRows(browse.request(1), format, headers(), browse.piMissing);
      result = outcome.saved
        ? outcome.companion
          ? msg("ok", "export.savedWithSummary", { rows: outcome.rows, path: outcome.saved, summary: outcome.companion })
          : msg("ok", "export.saved", { rows: outcome.rows, path: outcome.saved })
        : msg("info", "export.cancelled");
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
  <h2 id="export-title">{t("export.title")}</h2>
  <p>
    {t("export.intro", { shown: count(browse.total), total: browse.unfilteredTotal, columns: browse.shown.length, sort: sortLabel })}
  </p>

  {#if browse.piMissing}<p class="muted" data-testid="export-pi-missing">{t("export.piMissingNote")}</p>{/if}

  <fieldset>
    <legend>{t("export.format")}</legend>
    <label class="check"><input type="radio" name="format" value="xlsx" bind:group={format} /> {t("export.xlsx")}
      <span class="muted small">{t("export.xlsxHint")}</span></label>
    <label class="check"><input type="radio" name="format" value="csv" bind:group={format} /> {t("export.csv")}
      <span class="muted small">{t("export.csvHint", { sep, decimal: app.settings?.csv_decimal ?? "," })}</span></label>
  </fieldset>

  <div class="filter-doc">
    <h3>{t("export.filterDoc")}</h3>
    <p class="selectable">
      {browse.summary || t("summary.none")}<br />
      <span class="muted">
        {#if app.snapshot}{t("export.snapshotPublished", { seq: app.snapshot.seq, when: brussels(app.snapshot.published_at) })} · {/if}Europe/Brussels
      </span>
    </p>
  </div>

  {#if result}
    <p class="status status-{result.kind}" role="status">
      {#if result.kind === "ok"}<CircleCheck size={16} aria-hidden="true" />{:else}<TriangleAlert size={16} aria-hidden="true" />{/if}
      <span><strong>{t(result.kind === "ok" ? "status.ok" : result.kind === "error" ? "status.error" : "status.note")}</strong> {statusText(result)}</span>
    </p>
  {/if}

  <div class="sheet-actions">
    <button type="button" onclick={() => (ui.exportOpen = false)}>{result?.kind === "ok" ? t("common.close") : t("common.cancel")}</button>
    <button type="button" class="primary" disabled={busy || browse.total === 0} onclick={run}>
      {busy ? t("export.exporting") : t("export.run")}
    </button>
  </div>
</dialog>
