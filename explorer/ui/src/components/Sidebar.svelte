<script lang="ts">
  // HIG sidebars.md > Best practices (few top-level collections, counts), > Desktop (macOS).
  import Database from "@lucide/svelte/icons/database";
  import FileText from "@lucide/svelte/icons/file-text";
  import FolderKanban from "@lucide/svelte/icons/folder-kanban";
  import GitCompareArrows from "@lucide/svelte/icons/git-compare-arrows";
  import CircleDashed from "@lucide/svelte/icons/circle-dashed";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import UsersRound from "@lucide/svelte/icons/users-round";
  import { app, type View } from "../lib/app-state.svelte";
  import { logoSmall } from "../lib/brand";
  import { edits } from "../lib/edit.svelte";
  import { browse } from "../lib/browse.svelte";
  import { count } from "../lib/format";
  import { activeTeamView, teamViewValues, type TeamPreset } from "../lib/record-team";
  import { teams } from "../lib/teams.svelte";
  import { t, type MessageKey } from "../lib/i18n/index.svelte";
  import Logo from "./Logo.svelte";

  const items: { view: View; label: MessageKey; icon: typeof FileText; value: () => number | null }[] = [
    { view: "proposals", label: "nav.proposals", icon: FileText, value: () => app.counts?.proposals ?? null },
    { view: "projects", label: "nav.projects", icon: FolderKanban, value: () => app.counts?.projects ?? null },
    { view: "matches", label: "nav.matches", icon: GitCompareArrows, value: () => app.counts?.matches_open ?? null },
    // the user's own changes the operator could not apply (needs the queue, so only after a snapshot is loaded)
    { view: "conflicts", label: "nav.conflicts", icon: TriangleAlert, value: () => (edits.summary ? edits.conflictCount : null) },
  ];

  // B14: "My team" and "Unassigned" are filters on the team column of the list on screen (proposals or projects)
  const isList = $derived(app.view === "proposals" || app.view === "projects");
  const activeView = $derived(isList ? activeTeamView(browse.multi, teams.mineKeys) : null);
  const hasTeam = $derived(teams.mineKeys.length > 0);
  const teamViews: { preset: TeamPreset; label: MessageKey; icon: typeof FileText }[] = [
    { preset: "mine", label: "nav.myTeam", icon: UsersRound },
    { preset: "unassigned", label: "nav.unassigned", icon: CircleDashed },
  ];

  async function pickTeamView(preset: TeamPreset) {
    if (teamViewValues(preset, teams.mineKeys) === null) return; // "My team" without a team: nothing to filter by
    // from Matches or Conflicts: the list that was open last
    if (!isList) await app.show(browse.entity);
    await browse.setTeamPreset(activeView === preset ? null : preset, teams.mineKeys);
  }
</script>

<nav class="sidebar" aria-label={t("nav.main")}>
  <div class="brand">
    <!-- Brief 10.2: logo only here (wide layout) and in About; the narrow sidebar shows a plain icon. -->
    <span class="brand-logo"><Logo logo={logoSmall} /></span>
    <span class="brand-name">EU Data Explorer</span>
    <Database class="brand-icon" size={20} aria-hidden="true" />
  </div>

  <h2 class="group">{t("nav.collections")}</h2>
  <ul>
    {#each items as item (item.view)}
      {@const n = item.value()}
      <li>
        <button
          type="button"
          class="nav-item"
          title={t(item.label)}
          aria-current={app.view === item.view ? "page" : undefined}
          onclick={() => app.show(item.view)}
        >
          <item.icon size={16} aria-hidden="true" />
          <span class="nav-label">{t(item.label)}</span>
          <span class="nav-count" aria-hidden="true">{count(n)}</span>
          <span class="visually-hidden">, {n === null ? t("nav.notAvailable") : count(n)}</span>
        </button>
      </li>
    {/each}
  </ul>

  <h2 class="group group-gap">{t("nav.teamViews")}</h2>
  <ul>
    {#each teamViews as item (item.preset)}
      {@const unavailable = item.preset === "mine" && !hasTeam}
      <li>
        <button
          type="button"
          class="nav-item"
          title={unavailable ? t("nav.myTeamNone") : t(item.label)}
          aria-pressed={activeView === item.preset}
          aria-disabled={unavailable ? "true" : undefined}
          aria-describedby={unavailable ? "nav-myteam-hint" : undefined}
          onclick={() => pickTeamView(item.preset)}
        >
          <item.icon size={16} aria-hidden="true" />
          <span class="nav-label">{t(item.label)}</span>
        </button>
      </li>
    {/each}
  </ul>
  {#if !hasTeam}<p id="nav-myteam-hint" class="nav-hint">{t("nav.myTeamNone")}</p>{/if}
</nav>
