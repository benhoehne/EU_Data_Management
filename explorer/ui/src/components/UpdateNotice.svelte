<script lang="ts">
  // B7: a non-modal "Update available" notice (it never blocks the window). The region is always
  // present so that a screen reader announces the text when it appears. "Install…" opens the
  // Settings window, where the existing install flow (check, verify, install) runs.
  import CircleArrowUp from "@lucide/svelte/icons/circle-arrow-up";
  import { api } from "../lib/api";
  import { app } from "../lib/app-state.svelte";

  async function install() {
    try {
      await api.openSettings();
    } catch {
      /* the window could not be opened; the status line still shows the update */
    }
  }
</script>

<div class="update-notice" role="status">
  {#if app.updateOffer && !app.updateNoticeDismissed}
    <CircleArrowUp size={16} aria-hidden="true" />
    <span>Update available: version {app.updateOffer.version} of EU Data Explorer.</span>
    <button type="button" class="primary" onclick={install}>Install…</button>
    <button type="button" onclick={() => (app.updateNoticeDismissed = true)}>Later</button>
  {/if}
</div>

<style>
  .update-notice:empty { display: none; }
  .update-notice {
    display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2) var(--space-3);
    padding: var(--space-2) var(--space-4); border-bottom: 1px solid var(--separator);
    background: var(--fill-2); font-size: var(--text-footnote);
  }
</style>
