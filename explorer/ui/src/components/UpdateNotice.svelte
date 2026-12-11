<script lang="ts">
  // B7: a non-modal "Update available" notice (it never blocks the window). The region is always
  // present so that a screen reader announces the text when it appears. "Install…" opens the
  // Settings window, where the existing install flow (check, verify, install) runs.
  import CircleArrowUp from "@lucide/svelte/icons/circle-arrow-up";
  import { api } from "../lib/api";
  import { app } from "../lib/app-state.svelte";
  import { t } from "../lib/i18n/index.svelte";

  async function install() {
    try {
      await api.openSettings();
    } catch {
      /* the window could not be opened; the status line still shows the update */
    }
  }
</script>

<div class="update-notice" class:shown={app.updateOffer && !app.updateNoticeDismissed} role="status">
  {#if app.updateOffer && !app.updateNoticeDismissed}
    <CircleArrowUp size={16} aria-hidden="true" />
    <span>{t("update.notice", { version: app.updateOffer.version })}</span>
    <button type="button" class="primary" onclick={install}>{t("update.install")}</button>
    <button type="button" onclick={() => (app.updateNoticeDismissed = true)}>{t("update.later")}</button>
  {/if}
</div>

<style>
  /* The live region is always in the DOM (so the text is announced when it appears) but has no
     box of its own while empty: padding, border and background belong to `.shown`. */
  .update-notice.shown {
    display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2) var(--space-3);
    padding: var(--space-2) var(--space-4); border-bottom: 1px solid var(--separator);
    background: var(--fill-2); font-size: var(--text-footnote);
  }
</style>
