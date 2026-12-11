<script lang="ts">
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import Info from "@lucide/svelte/icons/info";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { app } from "../lib/app-state.svelte";
</script>

<footer class="statusline">
  {#if !app.snapshot}
    <Info size={14} aria-hidden="true" />
    <span>No snapshot loaded</span>
  {:else if app.snapshot.source.kind === "cached"}
    <TriangleAlert size={14} aria-hidden="true" />
    <span>Warning: last good local copy, snapshot {app.snapshot.seq}</span>
  {:else}
    <CircleCheck size={14} aria-hidden="true" />
    <span>OK: snapshot {app.snapshot.seq} verified, {app.snapshot.published_at}</span>
  {/if}
  {#if app.settings}
    <span class="spacer"></span>
    <span>Version {app.settings.app_version}</span>
  {/if}
</footer>
