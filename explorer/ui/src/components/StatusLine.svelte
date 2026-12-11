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
  import { edits } from "../lib/edit.svelte";
  import { ui } from "../lib/ui.svelte";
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
  {#if edits.summary?.queue_error}
    <span class="item status-error" role="alert"><TriangleAlert size={14} aria-hidden="true" /> {edits.summary.queue_error}</span>
  {:else}
    <button type="button" class="link item pending-link" onclick={() => (ui.pendingOpen = true)}>
      <Pencil size={14} aria-hidden="true" />
      {#if edits.unsent + edits.sent + edits.conflictCount === 0}
        No unsent changes
      {:else}
        {[
          edits.unsent ? `${edits.unsent} unsent` : "",
          edits.sent ? `${edits.sent} sent, waiting for the operator` : "",
          edits.conflictCount ? `${edits.conflictCount} not applied` : "",
        ].filter(Boolean).join(", ")}
      {/if}
    </button>
  {/if}
  {#if edits.notice}
    <span class="item status-{edits.notice.kind}" role="status">
      {#if edits.notice.kind === "warning" || edits.notice.kind === "error"}<TriangleAlert size={14} aria-hidden="true" />{:else}<CircleCheck size={14} aria-hidden="true" />{/if}
      {edits.notice.text}
      <button type="button" class="link" onclick={() => (edits.notice = null)}>Dismiss</button>
    </span>
  {/if}
  <span class="spacer"></span>
  {#if app.settings}<span>Version {app.settings.app_version}</span>{/if}
</footer>
