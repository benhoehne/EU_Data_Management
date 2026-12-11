<script lang="ts">
  // HIG sidebars.md > Best practices (few top-level collections, counts), > Desktop (macOS).
  import Database from "@lucide/svelte/icons/database";
  import FileText from "@lucide/svelte/icons/file-text";
  import FolderKanban from "@lucide/svelte/icons/folder-kanban";
  import GitCompareArrows from "@lucide/svelte/icons/git-compare-arrows";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { app, type View } from "../lib/app-state.svelte";
  import { logoSmall } from "../lib/brand";
  import { edits } from "../lib/edit.svelte";
  import { count } from "../lib/format";
  import { t, type MessageKey } from "../lib/i18n/index.svelte";
  import Logo from "./Logo.svelte";

  const items: { view: View; label: MessageKey; icon: typeof FileText; value: () => number | null }[] = [
    { view: "proposals", label: "nav.proposals", icon: FileText, value: () => app.counts?.proposals ?? null },
    { view: "projects", label: "nav.projects", icon: FolderKanban, value: () => app.counts?.projects ?? null },
    { view: "matches", label: "nav.matches", icon: GitCompareArrows, value: () => app.counts?.matches_open ?? null },
    // the user's own changes the operator could not apply (needs the queue, so only after a snapshot is loaded)
    { view: "conflicts", label: "nav.conflicts", icon: TriangleAlert, value: () => (edits.summary ? edits.conflictCount : null) },
  ];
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
</nav>
