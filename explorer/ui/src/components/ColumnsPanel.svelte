<script lang="ts">
  import { browse } from "../lib/browse.svelte";
  import { columnLabel, t } from "../lib/i18n/index.svelte";
</script>

<div class="panel-head"><h2>{t("columns.title")}</h2></div>
<ul class="facet-list">
  {#each browse.meta?.columns ?? [] as column (column.key)}
    {@const on = browse.visible.includes(column.key)}
    <li>
      <label class="check">
        <input
          type="checkbox"
          checked={on}
          disabled={on && browse.visible.length === 1}
          onchange={() =>
            browse.setVisible(on ? browse.visible.filter((k) => k !== column.key) : [...browse.visible, column.key])}
        />
        <span class="facet-value">{columnLabel(column.key, column.label)}</span>
      </label>
    </li>
  {/each}
</ul>
