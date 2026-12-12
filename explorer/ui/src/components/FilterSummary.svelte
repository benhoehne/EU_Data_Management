<script lang="ts">
  // Signature element (brief section 5): the filter summary that is also the export header.
  // Own judgement; the chips are removable, the text is selectable and copyable.
  import Bookmark from "@lucide/svelte/icons/bookmark";
  import Copy from "@lucide/svelte/icons/copy";
  import UserPen from "@lucide/svelte/icons/user-pen";
  import X from "@lucide/svelte/icons/x";
  import { app } from "../lib/app-state.svelte";
  import { browse } from "../lib/browse.svelte";
  import { brussels, count } from "../lib/format";
  import { columnLabel, i18n, t } from "../lib/i18n/index.svelte";
  import type { FilterChip } from "../lib/types";
  import { savedFilters } from "../lib/saved-filters.svelte";
  import { ui } from "../lib/ui.svelte";

  let copied = $state(false);

  /** Chip label and text in the app language (the core's are English): label by column key, "contains" and ranges from the filter state. */
  function label(chip: FilterChip): string {
    return columnLabel(chip.key, chip.label);
  }
  function text(chip: FilterChip): string {
    if (i18n.locale === "en") return chip.text; // the core's text, identical to the export's filter line (brief section 5)
    if (chip.key in browse.contains) return t("chip.contains", { value: browse.contains[chip.key] });
    const range = browse.ranges[chip.key];
    if (range && (range.min || range.max)) return t("chip.range", { from: range.min || "…", to: range.max || "…" });
    return chip.text;
  }

  const line = $derived(
    `${[
      browse.chips.map((c) => t("common.labelValue", { label: label(c), value: text(c) })).join(" · "),
      browse.piMissing ? t("summary.piMissingLine") : "",
    ]
      .filter(Boolean)
      .join(" · ") || t("summary.none")} · ${t("summary.rows", { shown: count(browse.total), total: browse.unfilteredTotal })}` +
      (app.snapshot ? ` · ${t("summary.snapshotLine", { seq: app.snapshot.seq, when: brussels(app.snapshot.published_at) })}` : ""),
  );

  async function copy() {
    try {
      await navigator.clipboard.writeText(line);
      copied = true;
      setTimeout(() => (copied = false), 1500);
    } catch {
      /* clipboard unavailable */
    }
  }
</script>

<section class="summary" aria-label={t("summary.aria")}>
  {#if savedFilters.active}
    <p class="saved-line" data-testid="saved-active">
      <Bookmark size={12} aria-hidden="true" />
      <strong>{savedFilters.modified ? t("saved.activeModified", { name: savedFilters.active.name }) : t("saved.activeLine", { name: savedFilters.active.name })}</strong>
    </p>
  {/if}
  <ul class="chips">
    {#if browse.piMissing}
      <li class="chip">
        <span class="chip-text"><strong>PI:</strong> {t("summary.piMissing")}</span>
        <button type="button" class="chip-x" aria-label={t("summary.removePi")} onclick={() => browse.setPiMissing(false)}>
          <X size={12} aria-hidden="true" />
        </button>
      </li>
    {/if}
    {#each browse.chips as chip (chip.key)}
      <li class="chip">
        <span class="chip-text"><strong>{label(chip)}:</strong> {text(chip)}</span>
        <button type="button" class="chip-x" aria-label={t("summary.remove", { label: label(chip) })} onclick={() => browse.removeChip(chip.key)}>
          <X size={12} aria-hidden="true" />
        </button>
      </li>
    {:else}
      {#if !browse.piMissing}<li class="muted">{t("summary.none")}</li>{/if}
    {/each}
  </ul>
  <p class="summary-line">
    <span aria-live="polite" class="rowcount">{t("summary.rows", { shown: count(browse.total), total: browse.unfilteredTotal })}</span>
    {#if app.snapshot}
      <span class="muted">{t("summary.snapshotShort", { seq: app.snapshot.seq, when: brussels(app.snapshot.published_at) })}</span>
    {/if}
    {#if browse.marked.length}
      <span class="bulk" role="status">
        <strong>{t("summary.selected", { n: browse.marked.length })}</strong>
        <button type="button" class="link" onclick={() => (ui.piOpen = true)}><UserPen size={12} aria-hidden="true" /> {t("summary.setPi")}</button>
        <button type="button" class="link" onclick={() => browse.clearMarks()}>{t("summary.clearSelection")}</button>
      </span>
    {/if}
    <button type="button" class="link" onclick={copy} title={t("summary.copyTip")}>
      <Copy size={12} aria-hidden="true" /> {copied ? t("summary.copied") : t("summary.copy")}
    </button>
  </p>
</section>
