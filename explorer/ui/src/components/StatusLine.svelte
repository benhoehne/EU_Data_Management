<script lang="ts">
  // Status never by colour alone (accessibility.md > Vision; color.md > Inclusive color): icon + words.
  import CircleArrowUp from "@lucide/svelte/icons/circle-arrow-up";
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import Info from "@lucide/svelte/icons/info";
  import Pencil from "@lucide/svelte/icons/pencil";
  import Users from "@lucide/svelte/icons/users";
  import RefreshCw from "@lucide/svelte/icons/refresh-cw";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { ago, brussels } from "../lib/format";
  import { app } from "../lib/app-state.svelte";
  import { edits } from "../lib/edit.svelte";
  import { t } from "../lib/i18n/index.svelte";
  import { savedFilters } from "../lib/saved-filters.svelte";
  import { statusText } from "../lib/i18n/index.svelte";
  import { ui } from "../lib/ui.svelte";
</script>

<footer class="statusline">
  {#if !app.snapshot}
    <Info size={14} aria-hidden="true" />
    <span>{app.loadingSnapshot ? t("statusline.loading") : t("statusline.none")}</span>
  {:else if app.snapshot.source.kind === "cached"}
    <TriangleAlert size={14} aria-hidden="true" />
    <span>{t("statusline.cached", { seq: app.snapshot.seq })}</span>
  {:else}
    <CircleCheck size={14} aria-hidden="true" />
    <span>{t("statusline.verified", { seq: app.snapshot.seq, when: brussels(app.snapshot.published_at), ago: ago(app.snapshot.published_at) })}</span>
  {/if}

  <span class="live" role="status">
    {#if app.newSnapshotAvailable}
      <RefreshCw size={14} aria-hidden="true" />
      <span>{t("statusline.newSnapshot", { seq: app.latestSeq ?? "" })}</span>
      <button type="button" class="link" onclick={() => app.reload()}>{t("statusline.reload")}</button>
    {/if}
  </span>

  {#if app.updateOffer}
    <span class="item"><CircleArrowUp size={14} aria-hidden="true" /> {t("statusline.updateAvailable", { version: app.updateOffer.version })}</span>
  {/if}
  {#if edits.summary?.queue_error}
    <span class="item status-error" role="alert"><TriangleAlert size={14} aria-hidden="true" /> {edits.summary.queue_error}</span>
  {:else}
    <button type="button" class="link item pending-link" class:quiet={edits.unsent + edits.sent + edits.held + edits.conflictCount + edits.outcomes.length === 0} onclick={() => (ui.pendingOpen = true)}>
      <Pencil size={14} aria-hidden="true" />
      {#if edits.unsent + edits.sent + edits.held + edits.conflictCount + edits.outcomes.length === 0}
        {t("statusline.noUnsent")}
      {:else}
        {[
          edits.unsent ? t("statusline.unsent", { n: edits.unsent }) : "",
          edits.sent ? t("statusline.sent", { n: edits.sent }) : "",
          edits.held ? t("statusline.held", { n: edits.held }) : "",
          edits.outcomes.length ? t("statusline.outcomes", { n: edits.outcomes.length }) : "",
          edits.conflictCount ? t("statusline.notApplied", { n: edits.conflictCount }) : "",
        ].filter(Boolean).join(", ")}
      {/if}
    </button>
  {/if}
  <!-- B14: a peer's team assignment counts like a peer's value -->
  {#if app.peers && app.peers.changes + (app.peers.team_changes ?? 0) > 0}
    <span class="item peers-note" role="status" title={t("statusline.peersTip", { authors: app.peers.authors.join(", ") })}>
      <Users size={14} aria-hidden="true" />
      {t("statusline.peers", { n: app.peers.changes + (app.peers.team_changes ?? 0) })}{#if app.peers.conflicts + (app.peers.team_conflicts ?? 0) > 0}, {t("statusline.peersConflicts", { n: app.peers.conflicts + (app.peers.team_conflicts ?? 0) })}{/if}
    </span>
  {/if}
  {#if edits.notice}
    <span class="item status-{edits.notice.kind}" role="status">
      {#if edits.notice.kind === "warning" || edits.notice.kind === "error"}<TriangleAlert size={14} aria-hidden="true" />{:else}<CircleCheck size={14} aria-hidden="true" />{/if}
      {statusText(edits.notice)}
      <button type="button" class="link" onclick={() => (edits.notice = null)}>{t("common.dismiss")}</button>
    </span>
  {/if}
  <!-- C6: the live region is always there, so a screen reader announces the text when it appears -->
  <span class="item undo-notice" role="status" aria-live="polite">
    {#if edits.conflictUndo}
      <CircleCheck size={14} aria-hidden="true" /> {t("resolve.discarded")}
      <button type="button" class="link" data-testid="undo-conflict-discard" aria-label={t("resolve.undoAria")} onclick={() => void edits.undoConflictDiscard()}>{t("pending.undo")}</button>
    {/if}
  </span>
  <!-- B12: saved filters: skipped conditions, results, errors; a deleted filter can be put back for a few seconds -->
  <span class="item saved-notice" role="status" aria-live="polite">
    {#if savedFilters.notice}
      {#if savedFilters.notice.kind === "info"}<CircleCheck size={14} aria-hidden="true" />{:else}<TriangleAlert size={14} aria-hidden="true" />{/if}
      {t(savedFilters.notice.key, savedFilters.notice.params)}
      <button type="button" class="link" onclick={() => savedFilters.dismissNotice()}>{t("common.dismiss")}</button>
    {/if}
    {#if savedFilters.deleted}
      <CircleCheck size={14} aria-hidden="true" /> {t("saved.deleted", { name: savedFilters.deleted.filter.name })}
      <button type="button" class="link" data-testid="undo-saved-delete" aria-label={t("saved.undoAria", { name: savedFilters.deleted.filter.name })} onclick={() => savedFilters.undoDelete()}>{t("pending.undo")}</button>
    {/if}
  </span>
  <span class="spacer"></span>
  {#if app.settings}<span class="version">{t("common.version", { version: app.settings.app_version })}</span>{/if}
</footer>
