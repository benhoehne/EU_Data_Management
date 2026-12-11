<script lang="ts">
  // Column chooser (brief section 8). User-field columns are grouped by team: the user's own teams
  // first, then the user's own personal fields ("My fields", B9a); other teams' and other people's
  // personal columns are hidden until "Show other teams' and personal fields" is on (B9, B9a, D18).
  // One switch for both: they are the same thing for the user (fields that are not theirs, read-only).
  // The preference is per user and non-destructive: a ticked column of another team stays ticked.
  import { browse } from "../lib/browse.svelte";
  import { columnLabel, t } from "../lib/i18n/index.svelte";
  import { groupColumns } from "../lib/teams";
  import { teams } from "../lib/teams.svelte";
  import type { Column } from "../lib/types";

  const groups = $derived(groupColumns(browse.listed, teams.mineKeys, teams.all, (c) => teams.personalOf(c)));
  const all = $derived(browse.meta?.columns ?? []);
  const hasOtherTeams = $derived(all.some((c) => c.team_key && !teams.mineKeys.includes(c.team_key)));
  const hasOthersPersonal = $derived(all.some((c) => teams.personalOf(c) === "others"));
  const hasOthers = $derived(hasOtherTeams || hasOthersPersonal);
  /** "My team" / "My fields" come first, so the plain columns get their own heading. */
  const hasMine = $derived(groups.mine.length > 0 || groups.personal.length > 0);

  function toggle(column: Column, on: boolean) {
    void browse.setVisible(on ? browse.visible.filter((k) => k !== column.key) : [...browse.visible, column.key]);
  }
</script>

<div class="panel-head"><h2>{t("columns.title")}</h2></div>
{#if hasOthers}
  <label class="check column-others">
    <input type="checkbox" checked={teams.showOthers} onchange={(e) => browse.setShowOtherTeams(e.currentTarget.checked)} />
    <span>{hasOthersPersonal ? t("teams.showOthersAll") : t("teams.showOthers")}</span>
  </label>
  <p class="small muted">{hasOthersPersonal ? t("teams.showOthersAllHint") : t("teams.showOthersHint")}</p>
{/if}
<p class="column-widths">
  <button type="button" class="link small" disabled={Object.keys(browse.widths).length === 0 && browse.order.length === 0} onclick={() => void browse.resetColumns()}>{t("columns.reset")}</button>
</p>
{#snippet item(column: Column)}
  {@const on = browse.effective.includes(column.key)}
  <li>
    <label class="check">
      <input type="checkbox" checked={on} disabled={on && browse.effective.length === 1} onchange={() => toggle(column, on)} />
      <span class="facet-value">{columnLabel(column.key, column.label)}</span>
    </label>
  </li>
{/snippet}
{#each groups.mine as group (group.team_key)}
  <h3 class="column-group" id="cg-{group.team_key}">{t("teams.myTeam", { team: group.label })}</h3>
  <ul class="facet-list" aria-labelledby="cg-{group.team_key}">
    {#each group.items as column (column.key)}{@render item(column)}{/each}
  </ul>
{/each}
{#if groups.personal.length}
  <h3 class="column-group" id="cg-personal">{t("teams.myFields")}</h3>
  <ul class="facet-list" aria-labelledby="cg-personal">
    {#each groups.personal as column (column.key)}{@render item(column)}{/each}
  </ul>
{/if}
{#if hasMine}<h3 class="column-group" id="cg-general">{t("columns.general")}</h3>{/if}
<ul class="facet-list" aria-labelledby={hasMine ? "cg-general" : undefined}>
  {#each groups.general as column (column.key)}{@render item(column)}{/each}
</ul>
{#each groups.others as group (group.team_key)}
  <h3 class="column-group" id="cg-{group.team_key}">{t("teams.otherTeam", { team: group.label })}</h3>
  <ul class="facet-list" aria-labelledby="cg-{group.team_key}">
    {#each group.items as column (column.key)}{@render item(column)}{/each}
  </ul>
{/each}
{#each groups.othersPersonal as group (group.owner)}
  <h3 class="column-group" id="cgp-{group.owner}">{t("teams.otherPersonal", { name: group.label })}</h3>
  <ul class="facet-list" aria-labelledby="cgp-{group.owner}">
    {#each group.items as column (column.key)}{@render item(column)}{/each}
  </ul>
{/each}
