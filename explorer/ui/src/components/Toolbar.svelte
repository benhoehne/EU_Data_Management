<script lang="ts">
  // HIG toolbars.md > Actions / > Item groupings; search-fields.md > Tablet and desktop (iPadOS, macOS):
  // search lives in the toolbar and its results appear in the content below. The HIG puts the field at
  // the trailing side; the brief wireframe puts it right after the title (leading), and the brief wins
  // (own judgement). The collection title in the toolbar is also own judgement (heading for screen
  // readers, brief wireframe narrow).
  import Columns3 from "@lucide/svelte/icons/columns-3";
  import Download from "@lucide/svelte/icons/download";
  import UserRoundX from "@lucide/svelte/icons/user-round-x";
  import Send from "@lucide/svelte/icons/send";
  import Search from "@lucide/svelte/icons/search";
  import SlidersHorizontal from "@lucide/svelte/icons/sliders-horizontal";
  import { app } from "../lib/app-state.svelte";
  import { browse } from "../lib/browse.svelte";
  import { edits } from "../lib/edit.svelte";
  import { ui } from "../lib/ui.svelte";
  import ColumnsPanel from "./ColumnsPanel.svelte";
  import FiltersPanel from "./FiltersPanel.svelte";
  import Popover from "./Popover.svelte";

  const TITLES = { proposals: "Proposals", projects: "Projects", matches: "Match suggestions", conflicts: "Conflicts" } as const;
  const isList = $derived(app.view === "proposals" || app.view === "projects");
  const hasPi = $derived(!!browse.meta?.columns.some((c) => c.key === "field:pi"));

  let text = $state("");
  let timer: ReturnType<typeof setTimeout> | undefined;
  // keep the field in step when the search is cleared elsewhere (chip removed, collection changed)
  $effect(() => {
    text = browse.search;
  });

  function typed(value: string) {
    text = value;
    clearTimeout(timer);
    timer = setTimeout(() => void browse.setSearch(value), 200);
  }
</script>

<header class="toolbar">
  <h1 id="view-title" class="toolbar-title">{TITLES[app.view]}</h1>
  <form
    role="search"
    class="search"
    onsubmit={(e) => {
      e.preventDefault();
      clearTimeout(timer);
      void browse.setSearch(text);
    }}
  >
    <Search size={16} aria-hidden="true" />
    <input
      id="search"
      type="search"
      aria-label="Search"
      placeholder="Search acronym, title, PI, ID"
      autocomplete="off"
      value={text}
      oninput={(e) => typed(e.currentTarget.value)}
      disabled={!isList}
    />
  </form>

  <div class="actions">
    <div class="pop-anchor">
      <button
        type="button"
        class="tool"
        aria-haspopup="dialog"
        aria-expanded={ui.filtersOpen}
        aria-controls="filters-panel"
        title="Filters"
        disabled={!isList}
        onclick={() => {
          ui.columnsOpen = false;
          ui.filtersOpen = !ui.filtersOpen;
        }}
      >
        <SlidersHorizontal size={16} aria-hidden="true" />
        <span class="tool-label">Filters</span>
        {#if browse.filterCount}<span class="badge">{browse.filterCount}<span class="visually-hidden"> active</span></span>{/if}
      </button>
      {#if ui.filtersOpen}
        <Popover id="filters-panel" label="Filters" onclose={() => (ui.filtersOpen = false)}><FiltersPanel /></Popover>
      {/if}
    </div>

    <div class="pop-anchor">
      <button
        type="button"
        class="tool"
        aria-haspopup="dialog"
        aria-expanded={ui.columnsOpen}
        aria-controls="columns-panel"
        title="Columns"
        disabled={!isList}
        onclick={() => {
          ui.filtersOpen = false;
          ui.columnsOpen = !ui.columnsOpen;
        }}
      >
        <Columns3 size={16} aria-hidden="true" />
        <span class="tool-label">Columns</span>
      </button>
      {#if ui.columnsOpen}
        <Popover id="columns-panel" label="Columns" onclose={() => (ui.columnsOpen = false)}><ColumnsPanel /></Popover>
      {/if}
    </div>

    {#if hasPi}
      <button
        type="button"
        class="tool"
        aria-pressed={browse.piMissing}
        disabled={!isList}
        title="Show only rows without a PI"
        onclick={() => browse.setPiMissing(!browse.piMissing)}
      >
        <UserRoundX size={16} aria-hidden="true" />
        <span class="tool-label">PI missing</span>
      </button>
    {/if}

    <button
      type="button"
      class="tool"
      class:primary={edits.unsent > 0}
      disabled={edits.unsent === 0 || edits.sending}
      title="Send your changes to the shared folder (⌘S / Ctrl+S)"
      onclick={() => edits.send()}
    >
      <Send size={16} aria-hidden="true" />
      <span class="tool-label">Send changes</span>
      {#if edits.unsent}<span class="badge">{edits.unsent}<span class="visually-hidden"> unsent</span></span>{/if}
    </button>

    <button
      type="button"
      class="tool"
      disabled={!isList || browse.total === 0 || browse.piMissing}
      title={browse.piMissing ? "Export is off while PI missing is on: it would export all rows. Turn PI missing off first." : "Export"}
      onclick={() => (ui.exportOpen = true)}
    >
      <Download size={16} aria-hidden="true" />
      <span class="tool-label">Export</span>
    </button>
  </div>
</header>
