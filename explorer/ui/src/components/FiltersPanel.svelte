<script lang="ts">
  // Facet filters (brief section 8: popover). Multi-select facets with counts that ignore their own
  // filter (backend), "(blank)" as its own value, contains inputs, and range inputs for money,
  // dates, integers and the number/day user fields (query-backlog `Kind`). Text and range inputs
  // apply on Enter or blur (`change`), checkboxes at once.
  import { browse } from "../lib/browse.svelte";
  import { count } from "../lib/format";
  import { columnLabel, t } from "../lib/i18n/index.svelte";
  import type { Column } from "../lib/types";
  import ErrorNote from "./ErrorNote.svelte";

  const LIMIT = 12;
  let expanded = $state<Record<string, boolean>>({});

  const filterable = $derived((browse.meta?.columns ?? []).filter((c) => c.filter !== "none"));

  function items(column: Column) {
    const facet = browse.facets.find((f) => f.key === column.key)?.items ?? [];
    const selected = browse.multi[column.key] ?? [];
    const missing = selected.filter((v) => !facet.some((i) => i.value === v));
    return [...facet, ...missing.map((value) => ({ value, count: 0 }))];
  }

  function active(column: Column): boolean {
    return browse.chips.some((c) => c.key === column.key);
  }

  function inputType(column: Column): "date" | "text" {
    return column.kind === "date_ms" || column.kind === "date_iso" || column.kind === "day" ? "date" : "text";
  }
</script>

<div class="panel-head">
  <h2>{t("filters.title")}</h2>
  {#if browse.chips.length}
    <button type="button" class="link" onclick={() => browse.clearFilters()}>{t("filters.clearAll")}</button>
  {/if}
</div>
<ErrorNote />
{#each filterable as column (column.key)}
  {@const list = items(column)}
  <details open={active(column)} class="facet">
    <summary>
      {columnLabel(column.key, column.label)}
      {#if active(column)}<span class="facet-active">{t("filters.active")}</span>{/if}
    </summary>
    {#if column.filter === "multi"}
      <ul class="facet-list">
        {#each expanded[column.key] ? list : list.slice(0, LIMIT) as item (item.value)}
          <li>
            <label class="check">
              <input
                type="checkbox"
                checked={(browse.multi[column.key] ?? []).includes(item.value)}
                onchange={() => browse.toggleMulti(column.key, item.value)}
              />
              <span class="facet-value">{item.value}</span>
              <span class="facet-count">{count(item.count)}</span>
            </label>
          </li>
        {/each}
      </ul>
      {#if list.length > LIMIT}
        <button type="button" class="link" onclick={() => (expanded[column.key] = !expanded[column.key])}>
          {expanded[column.key] ? t("filters.showFewer") : t("filters.showAll", { n: list.length })}
        </button>
      {/if}
    {:else if column.filter === "contains"}
      <label class="field">
        <span class="visually-hidden">{t("filters.contains", { column: columnLabel(column.key, column.label) })}</span>
        <input
          type="text"
          placeholder={t("filters.containsPlaceholder")}
          autocomplete="off"
          value={browse.contains[column.key] ?? ""}
          onchange={(e) => browse.setContains(column.key, e.currentTarget.value)}
        />
      </label>
    {:else}
      {@const range = browse.ranges[column.key] ?? { min: "", max: "" }}
      <div class="range">
        <label class="field">
          <span>{t("filters.from")}</span>
          <input
            type={inputType(column)}
            inputmode={inputType(column) === "text" ? "decimal" : undefined}
            autocomplete="off"
            aria-label={t("filters.fromAria", { column: columnLabel(column.key, column.label) })}
            value={range.min}
            onchange={(e) => browse.setRange(column.key, e.currentTarget.value, range.max)}
          />
        </label>
        <label class="field">
          <span>{t("filters.to")}</span>
          <input
            type={inputType(column)}
            inputmode={inputType(column) === "text" ? "decimal" : undefined}
            autocomplete="off"
            aria-label={t("filters.toAria", { column: columnLabel(column.key, column.label) })}
            value={range.max}
            onchange={(e) => browse.setRange(column.key, range.min, e.currentTarget.value)}
          />
        </label>
      </div>
    {/if}
  </details>
{/each}
