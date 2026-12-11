<script lang="ts">
  import FolderOpen from "@lucide/svelte/icons/folder-open";
  import { api } from "../lib/api";
  import { app } from "../lib/app-state.svelte";
  import { count } from "../lib/format";
  import ContextMenu from "./ContextMenu.svelte";
  import DataTable from "./DataTable.svelte";
  import ErrorNote from "./ErrorNote.svelte";
  import FilterSummary from "./FilterSummary.svelte";

  const isList = $derived(app.view === "proposals" || app.view === "projects");
</script>

<section aria-labelledby="view-title" class="collection">
  {#if !app.settings?.shared_root}
    <div class="view empty-state">
      <h2 class="brand-headline">Welcome</h2>
      <p>Choose the shared folder to see the proposals and projects of your team.</p>
      <button type="button" class="primary" onclick={() => api.openSettings()}>
        <FolderOpen size={16} aria-hidden="true" /> Open Settings…
      </button>
    </div>
  {:else if !app.snapshot}
    <div class="view empty-state">
      {#if app.loadingSnapshot}
        <p role="status">Loading the snapshot…</p>
      {:else}
        <h2>No snapshot loaded</h2>
        {#if app.snapshotStatus?.kind === "error"}
          <p class="status status-error" role="alert"><strong>Error:</strong> {app.snapshotStatus.text}</p>
        {/if}
        <button type="button" class="primary" onclick={() => app.reload()}>Try again</button>
      {/if}
    </div>
  {:else if isList}
    <FilterSummary />
    <ErrorNote />
    <DataTable />
    <ContextMenu />
  {:else if app.view === "matches"}
    <div class="view">
      <h2>Match suggestions</h2>
      <p>
        The review screen (accept, reject, evidence side by side) arrives with step B6a.
        {#if app.counts?.matches_open !== null && app.counts?.matches_open !== undefined}
          The snapshot lists <strong>{count(app.counts.matches_open)}</strong> open suggestions.
        {/if}
      </p>
    </div>
  {:else}
    <div class="view">
      <h2>Conflicts</h2>
      <p>Conflicts of your own edits are shown here once editing is available (step B6).</p>
    </div>
  {/if}
</section>
