<script lang="ts">
  import CollectionView from "./components/CollectionView.svelte";
  import Inspector from "./components/Inspector.svelte";
  import SetupView from "./components/SetupView.svelte";
  import Sidebar from "./components/Sidebar.svelte";
  import StatusLine from "./components/StatusLine.svelte";
  import Toolbar from "./components/Toolbar.svelte";
  import { app } from "./lib/app-state.svelte";

  const TITLES = {
    proposals: "Proposals",
    projects: "Projects",
    matches: "Match suggestions",
    conflicts: "Conflicts",
  } as const;

  void app.init();
</script>

<div class="frame">
  <Sidebar />
  <div class="content">
    <Toolbar />
    <main>
      {#if app.view === "setup"}
        <SetupView />
      {:else}
        <CollectionView title={TITLES[app.view]} />
      {/if}
    </main>
    <StatusLine />
  </div>
  <Inspector />
</div>
