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
  import Logo from "./Logo.svelte";

  const items: { view: View; label: string; icon: typeof FileText; value: () => number | null }[] = [
    { view: "proposals", label: "Proposals", icon: FileText, value: () => app.counts?.proposals ?? null },
    { view: "projects", label: "Projects", icon: FolderKanban, value: () => app.counts?.projects ?? null },
    { view: "matches", label: "Match suggestions", icon: GitCompareArrows, value: () => app.counts?.matches_open ?? null },
    // the user's own changes the operator could not apply (needs the queue, so only after a snapshot is loaded)
    { view: "conflicts", label: "Conflicts", icon: TriangleAlert, value: () => (edits.summary ? edits.conflictCount : null) },
  ];
</script>

<nav class="sidebar" aria-label="Main">
  <div class="brand">
    <!-- Brief 10.2: logo only here (wide layout) and in About; the narrow sidebar shows a plain icon. -->
    <span class="brand-logo"><Logo logo={logoSmall} /></span>
    <span class="brand-name">EU Data Explorer</span>
    <Database class="brand-icon" size={20} aria-hidden="true" />
  </div>

  <h2 class="group">Collections</h2>
  <ul>
    {#each items as item (item.view)}
      {@const n = item.value()}
      <li>
        <button
          type="button"
          class="nav-item"
          aria-current={app.view === item.view ? "page" : undefined}
          onclick={() => app.show(item.view)}
        >
          <item.icon size={16} aria-hidden="true" />
          <span class="nav-label">{item.label}</span>
          <span class="nav-count" aria-hidden="true">{count(n)}</span>
          <span class="visually-hidden">, {n === null ? "not available" : count(n)}</span>
        </button>
      </li>
    {/each}
  </ul>
</nav>
