<script lang="ts">
  import { app } from "../lib/app-state.svelte";

  let { title }: { title: string } = $props();
</script>

<section aria-labelledby="view-title" class="view">
  <h1 id="view-title">{title}</h1>
  {#if app.snapshot}
    <p>
      Snapshot {app.snapshot.seq} is loaded
      ({app.snapshot.counts.proposals} proposals, {app.snapshot.counts.projects} projects).
    </p>
  {:else}
    <p>No snapshot loaded yet. Open <strong>Setup</strong> to choose the shared folder and load one.</p>
  {/if}
  <p class="muted">The table, filters and export for this collection arrive with step B5.</p>
</section>
