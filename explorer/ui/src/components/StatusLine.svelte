<script lang="ts">
  // Status never by colour alone (accessibility.md > Vision; color.md > Inclusive color): icon + words.
  import CircleArrowUp from "@lucide/svelte/icons/circle-arrow-up";
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import Info from "@lucide/svelte/icons/info";
  import Pencil from "@lucide/svelte/icons/pencil";
  import RefreshCw from "@lucide/svelte/icons/refresh-cw";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { ago, brussels } from "../lib/format";
  import { app } from "../lib/app-state.svelte";
</script>

<footer class="statusline">
  {#if !app.snapshot}
    <Info size={14} aria-hidden="true" />
    <span>{app.loadingSnapshot ? "Loading snapshot…" : "No snapshot loaded"}</span>
  {:else if app.snapshot.source.kind === "cached"}
    <TriangleAlert size={14} aria-hidden="true" />
    <span>Warning: last good local copy, snapshot {app.snapshot.seq}</span>
  {:else}
    <CircleCheck size={14} aria-hidden="true" />
    <span>OK: snapshot {app.snapshot.seq}, {brussels(app.snapshot.published_at)} ({ago(app.snapshot.published_at)})</span>
  {/if}

  <span class="live" role="status">
    {#if app.newSnapshotAvailable}
      <RefreshCw size={14} aria-hidden="true" />
      <span>New snapshot {app.latestSeq} available</span>
      <button type="button" class="link" onclick={() => app.reload()}>Reload</button>
    {/if}
  </span>

  {#if app.updateOffer}
    <span class="item"><CircleArrowUp size={14} aria-hidden="true" /> Update {app.updateOffer.version} available (Settings)</span>
  {/if}
  <span class="item muted"><Pencil size={14} aria-hidden="true" /> No pending edits</span>
  <span class="spacer"></span>
  {#if app.settings}<span>Version {app.settings.app_version}</span>{/if}
</footer>
