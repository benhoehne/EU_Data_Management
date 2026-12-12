<script lang="ts">
  // B12: saved filters (personal, this computer). A list: click a name to apply it; per entry Rename,
  // Overwrite with the current filter, Delete (with Undo in the status line). Below: save the current
  // filter under a name, export / import the list as a JSON file. Everything is inline in the popover
  // (no modal dialog): a same-name save or import asks "Replace?" right where it happened.
  import Download from "@lucide/svelte/icons/download";
  import Pencil from "@lucide/svelte/icons/pencil";
  import RefreshCw from "@lucide/svelte/icons/refresh-cw";
  import Trash from "@lucide/svelte/icons/trash";
  import Upload from "@lucide/svelte/icons/upload";
  import { tick } from "svelte";
  import { t } from "../lib/i18n/index.svelte";
  import { MAX_FILTERS, MAX_NAME, sameName } from "../lib/saved-filters";
  import { savedFilters } from "../lib/saved-filters.svelte";
  import { ui } from "../lib/ui.svelte";

  let renaming = $state<string | null>(null);
  let renameText = $state("");
  let renameError = $state<string | null>(null);
  let saving = $state(false);
  let saveText = $state("");
  let saveError = $state<string | null>(null);
  let confirmReplace = $state<string | null>(null);

  const panel = () => document.getElementById("saved-panel");

  /** After an action removed the control that had focus, keep focus inside the popover. */
  async function refocus() {
    await tick();
    panel()?.focus();
  }

  async function apply(name: string) {
    ui.savedOpen = false;
    document.querySelector<HTMLElement>('[aria-controls="saved-panel"]')?.focus();
    await savedFilters.apply(name);
  }

  function startRename(name: string) {
    renaming = name;
    renameText = name;
    renameError = null;
  }

  async function submitRename(e: SubmitEvent) {
    e.preventDefault();
    if (renaming === null) return;
    const from = renaming;
    const result = savedFilters.rename(from, renameText);
    if (result === "ok") {
      renaming = null;
      await tick();
      document.querySelector<HTMLElement>(`[data-rename-btn="${CSS.escape(renameText.trim())}"]`)?.focus();
    } else renameError = result === "empty" ? t("saved.errEmpty") : t("saved.errExists");
  }

  function startSave() {
    saving = true;
    saveText = "";
    saveError = null;
    confirmReplace = null;
  }

  function submitSave(e: SubmitEvent) {
    e.preventDefault();
    const name = saveText;
    const result = savedFilters.save(name);
    if (result === "saved") {
      saving = false;
      void refocus();
    } else if (result === "exists") confirmReplace = name.trim();
    else if (result === "empty") saveError = t("saved.errEmpty");
    else if (result === "full") saveError = t("saved.errFull", { max: MAX_FILTERS });
  }

  function replaceNow() {
    if (confirmReplace === null) return;
    savedFilters.save(confirmReplace, true);
    confirmReplace = null;
    saving = false;
    void refocus();
  }

  function remove(name: string) {
    savedFilters.remove(name);
    void refocus();
  }
</script>

<div class="panel-head"><h2>{t("saved.title")}</h2></div>

{#if savedFilters.list.length}
  <ul class="saved-list" aria-label={t("saved.listAria")}>
    {#each savedFilters.list as filter (filter.name)}
      {@const isActive = !!savedFilters.active && sameName(savedFilters.active.name, filter.name)}
      <li class="saved-item">
        {#if renaming !== null && sameName(renaming, filter.name)}
          <form class="saved-rename" onsubmit={submitRename}>
            <label class="visually-hidden" for="saved-rename-input">{t("saved.renameLabel", { name: filter.name })}</label>
            <input
              id="saved-rename-input"
              type="text"
              maxlength={MAX_NAME}
              bind:value={renameText}
              aria-invalid={renameError ? "true" : undefined}
              aria-describedby={renameError ? "saved-rename-error" : undefined}
              onkeydown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  renaming = null;
                  void refocus();
                }
              }}
            />
            <button type="submit" class="small">{t("saved.saveBtn")}</button>
            <button type="button" class="small" onclick={() => ((renaming = null), void refocus())}>{t("common.cancel")}</button>
            {#if renameError}<p id="saved-rename-error" class="small saved-error" role="alert">{renameError}</p>{/if}
          </form>
        {:else}
          <button type="button" class="saved-apply" aria-current={isActive ? "true" : undefined} onclick={() => apply(filter.name)}>
            <span class="saved-name">{filter.name}</span>
            {#if isActive}<span class="saved-mark small">{savedFilters.modified ? `• ${t("saved.modifiedMark")}` : t("saved.activeMark")}</span>{/if}
          </button>
          <span class="saved-actions">
            <button type="button" class="icon-btn" data-rename-btn={filter.name} title={t("saved.rename")} aria-label={t("saved.renameAria", { name: filter.name })} onclick={() => startRename(filter.name)}>
              <Pencil size={14} aria-hidden="true" />
            </button>
            <button
              type="button"
              class="icon-btn"
              title={t("saved.overwrite")}
              aria-label={t("saved.overwriteAria", { name: filter.name })}
              disabled={!savedFilters.canSave}
              onclick={() => savedFilters.overwrite(filter.name)}
            >
              <RefreshCw size={14} aria-hidden="true" />
            </button>
            <button type="button" class="icon-btn" title={t("saved.delete")} aria-label={t("saved.deleteAria", { name: filter.name })} onclick={() => remove(filter.name)}>
              <Trash size={14} aria-hidden="true" />
            </button>
          </span>
        {/if}
      </li>
    {/each}
  </ul>
{:else}
  <p class="small muted">{t("saved.none")}</p>
{/if}

<div class="saved-save">
  {#if saving}
    <form class="saved-form" onsubmit={submitSave}>
      <label for="saved-name-input">{t("saved.nameLabel")}</label>
      <div class="saved-row">
        <input
          id="saved-name-input"
          type="text"
          maxlength={MAX_NAME}
          autocomplete="off"
          bind:value={saveText}
          aria-invalid={saveError ? "true" : undefined}
          aria-describedby={saveError ? "saved-save-error" : undefined}
          oninput={() => ((saveError = null), (confirmReplace = null))}
          onkeydown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              saving = false;
              void refocus();
            }
          }}
        />
        <button type="submit" class="small">{t("saved.saveBtn")}</button>
        <button type="button" class="small" onclick={() => ((saving = false), void refocus())}>{t("common.cancel")}</button>
      </div>
      {#if saveError}<p id="saved-save-error" class="small saved-error" role="alert">{saveError}</p>{/if}
      {#if confirmReplace !== null}
        <div class="saved-confirm" role="alert">
          <p class="small">{t("saved.replaceQ", { name: confirmReplace })}</p>
          <button type="button" class="small" onclick={replaceNow}>{t("saved.replace")}</button>
          <button type="button" class="small" onclick={() => (confirmReplace = null)}>{t("saved.keepExisting")}</button>
        </div>
      {/if}
    </form>
  {:else}
    <button type="button" class="small" disabled={!savedFilters.canSave} aria-describedby={savedFilters.canSave ? undefined : "saved-nothing"} onclick={startSave}>{t("saved.saveCurrent")}</button>
    {#if !savedFilters.canSave}<p id="saved-nothing" class="small muted">{t("saved.nothing")}</p>{/if}
  {/if}
</div>

{#if savedFilters.pendingImport}
  <div class="saved-confirm" role="alert">
    <p class="small">{t("saved.importReplaceQ", { names: savedFilters.pendingImport.names.join(", ") })}</p>
    <button type="button" class="small" onclick={() => savedFilters.resolveImport("replace")}>{t("saved.replace")}</button>
    <button type="button" class="small" onclick={() => savedFilters.resolveImport("keep")}>{t("saved.keepExisting")}</button>
    <button type="button" class="small" onclick={() => savedFilters.resolveImport("cancel")}>{t("common.cancel")}</button>
  </div>
{/if}

<div class="saved-files">
  <button type="button" class="small" disabled={savedFilters.list.length === 0} onclick={() => void savedFilters.exportFile()}>
    <Download size={12} aria-hidden="true" /> {t("saved.export")}
  </button>
  <button type="button" class="small" onclick={() => void savedFilters.importFile()}>
    <Upload size={12} aria-hidden="true" /> {t("saved.import")}
  </button>
</div>
