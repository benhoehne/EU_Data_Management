<script lang="ts">
  import FileText from "@lucide/svelte/icons/file-text";
  import FolderKanban from "@lucide/svelte/icons/folder-kanban";
  import GitCompareArrows from "@lucide/svelte/icons/git-compare-arrows";
  import Settings from "@lucide/svelte/icons/settings";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import Database from "@lucide/svelte/icons/database";
  import { app, type View } from "../lib/app-state.svelte";

  const items: { view: View; label: string; icon: typeof FileText; count: () => string }[] = [
    { view: "proposals", label: "Proposals", icon: FileText, count: () => num(app.snapshot?.counts.proposals) },
    { view: "projects", label: "Projects", icon: FolderKanban, count: () => num(app.snapshot?.counts.projects) },
    // Match suggestions and conflicts have no backend yet (B5/B6); the count stays a placeholder.
    { view: "matches", label: "Match suggestions", icon: GitCompareArrows, count: () => "–" },
    { view: "conflicts", label: "Conflicts", icon: TriangleAlert, count: () => "–" },
  ];

  function num(n: number | undefined): string {
    return n === undefined ? "–" : n.toLocaleString("en-GB");
  }
  function spoken(n: string): string {
    return n === "–" ? "not loaded" : n;
  }
</script>

<nav class="sidebar" aria-label="Main">
  <div class="brand">
    <Database size={20} aria-hidden="true" />
    <span>EU Data Explorer</span>
  </div>

  <h2 class="group">Collections</h2>
  <ul>
    {#each items as item (item.view)}
      {@const c = item.count()}
      <li>
        <button
          type="button"
          class="nav-item"
          aria-current={app.view === item.view ? "page" : undefined}
          onclick={() => (app.view = item.view)}
        >
          <item.icon size={16} aria-hidden="true" />
          <span class="nav-label">{item.label}</span>
          <span class="nav-count" aria-hidden="true">{c}</span>
          <span class="visually-hidden">, {spoken(c)}</span>
        </button>
      </li>
    {/each}
  </ul>

  <ul class="bottom">
    <li>
      <button
        type="button"
        class="nav-item"
        aria-current={app.view === "setup" ? "page" : undefined}
        onclick={() => (app.view = "setup")}
      >
        <Settings size={16} aria-hidden="true" />
        <span class="nav-label">Setup</span>
      </button>
    </li>
  </ul>
</nav>
