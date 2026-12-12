<script lang="ts">
  // B14: the team of a record as a badge. Colour comes from a fixed palette by the team's position in the
  // teams list (never colour only: the label is always there). A team a project only inherits from its
  // linked proposal is outlined (dashed, no fill) and says so for screen readers.
  import { teamColor, teamLabelOf } from "../lib/record-team";
  import { t } from "../lib/i18n/index.svelte";
  import { teams } from "../lib/teams.svelte";

  let { teamKey, inherited = false }: { teamKey: string; inherited?: boolean } = $props();
  const color = $derived(teamColor(teamKey, teams.all));
  const label = $derived(teamLabelOf(teamKey, teams.all));
</script>

<span class="team-badge team-c{color}" class:team-inherited={inherited} data-team={teamKey}>
  <span class="team-name">{label}</span>{#if inherited}<span class="visually-hidden"> ({t("team.inheritedSr")})</span>{/if}
</span>
