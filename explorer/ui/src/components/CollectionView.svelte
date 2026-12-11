<script lang="ts">
  import FolderOpen from "@lucide/svelte/icons/folder-open";
  import { api } from "../lib/api";
  import { app } from "../lib/app-state.svelte";
  import { statusText, t } from "../lib/i18n/index.svelte";
  import ConflictsView from "./ConflictsView.svelte";
  import ContextMenu from "./ContextMenu.svelte";
  import DataTable from "./DataTable.svelte";
  import ErrorNote from "./ErrorNote.svelte";
  import FilterSummary from "./FilterSummary.svelte";
  import MatchesView from "./MatchesView.svelte";

  const isList = $derived(app.view === "proposals" || app.view === "projects");
</script>

<section aria-labelledby="view-title" class="collection">
  {#if !app.settings?.shared_root}
    <div class="view empty-state">
      <h2 class="brand-headline">{t("welcome.title")}</h2>
      <p>{t("welcome.text")}</p>
      <button type="button" class="primary" onclick={() => api.openSettings()}>
        <FolderOpen size={16} aria-hidden="true" /> {t("welcome.openSettings")}
      </button>
    </div>
  {:else if !app.snapshot}
    <div class="view empty-state">
      {#if app.loadingSnapshot}
        <p role="status">{t("empty.loading")}</p>
      {:else}
        <h2>{t("empty.noSnapshot")}</h2>
        {#if app.snapshotStatus?.kind === "error"}
          <p class="status status-error" role="alert"><strong>{t("status.error")}</strong> {statusText(app.snapshotStatus)}</p>
        {/if}
        <button type="button" class="primary" onclick={() => app.reload()}>{t("empty.tryAgain")}</button>
      {/if}
    </div>
  {:else if isList}
    <FilterSummary />
    <ErrorNote />
    <DataTable />
    <ContextMenu />
  {:else if app.view === "matches"}
    <MatchesView />
  {:else}
    <ConflictsView />
  {/if}
</section>
