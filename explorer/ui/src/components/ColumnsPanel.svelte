<script lang="ts">
  // Column chooser (brief section 8). User-field columns are grouped by team: the user's own teams
  // first; other teams' columns are hidden until "Show other teams' fields" is on (B9, D18). The
  // preference is per user and non-destructive: a ticked column of another team stays ticked.
  import { browse } from "../lib/browse.svelte";
  import { columnLabel, t } from "../lib/i18n/index.svelte";
  import { groupColumns } from "../lib/teams";
  import { teams } from "../lib/teams.svelte";
  import type { Column } from "../lib/types";

  const groups = $derived(groupColumns(browse.listed, teams.mineKeys, teams.all));
  const hasOtherTeams = $derived((browse.meta?.columns ?? []).some((c) => c.team_key && !teams.mineKeys.includes(c.team_key)));

  function toggle(column: Column, on: boolean) {
    void browse.setVisible(on ? browse.visible.filter((k) => k !== column.key) : [...browse.visible, column.key]);
  }
</script>

<div class="panel-head"><h2>{t("columns.title")}</h2></div>
{#if hasOtherTeams}
  <label class="check column-others">
    <input type="checkbox" checked={teams.showOthers} onchange={(e) => browse.setShowOtherTeams(e.currentTarget.checked)} />
    <span>{t("teams.showOthers")}</span>
  </label>
  <p class="small muted">{t("teams.showOthersHint")}</p>
{/if}
{#snippet item(column: Column)}
  {@const on = browse.effective.includes(column.key)}
  <li>
    <label class="check">
      <input type="checkbox" checked={on} disabled={on && browse.effective.length === 1} onchange={() => toggle(column, on)} />
      <span class="facet-value">{columnLabel(column.key, column.label)}</span>
    </label>
  </li>
{/snippet}
<ul class="facet-list">
  {#each groups.general as column (column.key)}{@render item(column)}{/each}
</ul>
{#each [...groups.mine, ...groups.others] as group (group.team_key)}
  {@const own = teams.mineKeys.includes(group.team_key)}
  <h3 class="column-group" id="cg-{group.team_key}">{own ? t("teams.myTeam", { team: group.label }) : t("teams.otherTeam", { team: group.label })}</h3>
  <ul class="facet-list" aria-labelledby="cg-{group.team_key}">
    {#each group.items as column (column.key)}{@render item(column)}{/each}
  </ul>
{/each}
