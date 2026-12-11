<script lang="ts">
  // HIG lists-and-tables.md > Desktop (macOS): sortable column headings (click again = reverse),
  // context menu per row (context-menus.md > Desktop). Column resizing and alternating rows are not
  // done in B5 (cut, listed in the status report).
  // Virtualised: only the rows in view (+ overscan) exist in the DOM; rows arrive in pages of 200.
  // ARIA grid with aria-rowcount/aria-rowindex and aria-activedescendant so focus survives recycling.
  import ArrowDown from "@lucide/svelte/icons/arrow-down";
  import ArrowUp from "@lucide/svelte/icons/arrow-up";
  import { browse } from "../lib/browse.svelte";
  import { cellText, columnWidth, count, isNumeric } from "../lib/format";
  import { ui } from "../lib/ui.svelte";

  const OVERSCAN = 8;
  const FALLBACK_VIEWPORT = 600; // jsdom has no layout

  let scroller = $state<HTMLDivElement>();
  let scrollTop = $state(0);
  let viewport = $state(0);
  let rowH = $state(28);

  const view = $derived(viewport || FALLBACK_VIEWPORT);
  const bodyViewport = $derived(Math.max(rowH, view - rowH));
  const first = $derived(Math.max(0, Math.floor(scrollTop / rowH) - OVERSCAN));
  const last = $derived(Math.min(browse.total - 1, Math.ceil((scrollTop + bodyViewport) / rowH) + OVERSCAN));
  const indexes = $derived(last >= first ? Array.from({ length: last - first + 1 }, (_, i) => first + i) : []);
  const template = $derived(browse.shown.map((c) => `${columnWidth(c)}rem`).join(" "));
  const widthRem = $derived(browse.shown.reduce((sum, c) => sum + columnWidth(c), 0));

  function measure() {
    // row height follows the root font size (rem), so text scaling keeps the rows readable
    const root = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    rowH = Math.round(root * 1.75);
    if (scroller?.clientHeight) viewport = scroller.clientHeight;
  }

  $effect(() => {
    measure();
    window.addEventListener("resize", measure);
    const ro = scroller && typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    if (scroller) ro?.observe(scroller);
    return () => {
      window.removeEventListener("resize", measure);
      ro?.disconnect();
    };
  });

  // load the pages that cover the rows in view
  $effect(() => {
    browse.ensureRange(first, last);
  });

  // a new filter or sort starts at the top
  $effect(() => {
    void browse.generation;
    if (scroller) scroller.scrollTop = 0;
    scrollTop = 0;
  });

  // keyboard selection by index: resolve the id once the page is there
  $effect(() => {
    const i = browse.selectedIndex;
    if (i === null) return;
    const row = browse.rowAt(i);
    if (row && row.id !== browse.selectedId) browse.setSelected(i, row.id);
  });

  function reveal(index: number) {
    if (!scroller) return;
    const top = index * rowH;
    const bottom = top + rowH;
    if (top < scroller.scrollTop) scroller.scrollTop = top;
    else if (bottom > scroller.scrollTop + bodyViewport) scroller.scrollTop = bottom - bodyViewport;
  }

  function move(to: number) {
    if (browse.total === 0) return;
    const index = Math.max(0, Math.min(browse.total - 1, to));
    browse.selectIndex(index);
    reveal(index);
  }

  const pageStep = $derived(Math.max(1, Math.floor(bodyViewport / rowH) - 1));

  function onKey(e: KeyboardEvent) {
    // keys on the header buttons keep their own behaviour (Enter/Space activate the sort)
    if (e.target !== e.currentTarget) return;
    const at = browse.selectedIndex ?? -1;
    switch (e.key) {
      case "ArrowDown":
        move(at + 1);
        break;
      case "ArrowUp":
        move(at < 0 ? 0 : at - 1);
        break;
      case "PageDown":
        move(at + pageStep);
        break;
      case "PageUp":
        move(at - pageStep);
        break;
      case "Home":
        move(0);
        break;
      case "End":
        move(browse.total - 1);
        break;
      case "Enter":
        if (browse.selectedIndex !== null) ui.inspectorOpen = true;
        break;
      case "ContextMenu":
      case "F10":
        if (e.key === "F10" && !e.shiftKey) return;
        if (browse.selectedIndex !== null) {
          const el = document.getElementById(`row-${browse.selectedIndex}`)?.getBoundingClientRect();
          ui.contextMenu = { x: (el?.left ?? 0) + 24, y: (el?.bottom ?? 0), index: browse.selectedIndex };
        }
        break;
      case "Escape":
        if (ui.contextMenu) ui.contextMenu = null;
        else if (ui.inspectorOpen) ui.inspectorOpen = false;
        else return;
        break;
      default:
        return;
    }
    e.preventDefault();
  }

  function sortState(key: string): "ascending" | "descending" | "none" {
    if (browse.sort?.key !== key) return "none";
    return browse.sort.dir === "asc" ? "ascending" : "descending";
  }
</script>

<div
  class="grid-scroll"
  role="grid"
  tabindex="0"
  aria-label="{browse.entity === 'projects' ? 'Projects' : 'Proposals'} table"
  aria-rowcount={browse.total + 1}
  aria-colcount={browse.shown.length}
  aria-busy={browse.loading}
  aria-activedescendant={browse.selectedIndex !== null && browse.selectedIndex >= first && browse.selectedIndex <= last
    ? `row-${browse.selectedIndex}`
    : undefined}
  bind:this={scroller}
  onscroll={(e) => (scrollTop = e.currentTarget.scrollTop)}
  onkeydown={onKey}
>
  <div class="grid-inner" style:width="{widthRem}rem">
    <div class="grid-row grid-head" role="row" aria-rowindex="1" style:grid-template-columns={template} style:height="{rowH}px">
      {#each browse.shown as column, c (column.key)}
        <div role="columnheader" aria-colindex={c + 1} aria-sort={sortState(column.key)} class:num={isNumeric(column.kind)}>
          <button type="button" class="sort" onclick={() => browse.sortBy(column.key)} title="Sort by {column.label}">
            <span>{column.label}</span>
            {#if browse.sort?.key === column.key}
              {#if browse.sort.dir === "asc"}<ArrowUp size={12} aria-hidden="true" />{:else}<ArrowDown size={12} aria-hidden="true" />{/if}
            {/if}
          </button>
        </div>
      {/each}
    </div>

    <div class="grid-body" role="rowgroup" style:height="{browse.total * rowH}px">
      <div class="grid-window" style:transform="translateY({first * rowH}px)">
        {#each indexes as i (i)}
          {@const row = browse.rowAt(i)}
          <!-- keyboard access is on the grid (arrow keys, aria-activedescendant); rows only add the pointer -->
          <!-- svelte-ignore a11y_click_events_have_key_events -->
          <div
            id="row-{i}"
            class="grid-row"
            class:selected={browse.selectedIndex === i}
            role="row"
            aria-rowindex={i + 2}
            aria-selected={browse.selectedIndex === i}
            style:grid-template-columns={template}
            style:height="{rowH}px"
            tabindex="-1"
            onclick={() => {
              ui.contextMenu = null;
              browse.selectIndex(i);
              scroller?.focus({ preventScroll: true });
            }}
            oncontextmenu={(e) => {
              e.preventDefault();
              browse.selectIndex(i);
              ui.contextMenu = { x: e.clientX, y: e.clientY, index: i };
            }}
          >
            {#each browse.shown as column, c (column.key)}
              {@const cell = row?.cells[c]}
              {@const shown = row ? cellText(column, cell ?? null) : ""}
              <div role="gridcell" aria-colindex={c + 1} class:num={isNumeric(column.kind)} title={shown ?? undefined}>
                {#if !row}
                  <span class="skeleton" aria-hidden="true"></span>
                {:else if shown === null}
                  <span class="blank" aria-hidden="true">&ndash;</span><span class="visually-hidden">(blank)</span>
                {:else}
                  {shown}
                {/if}
              </div>
            {/each}
          </div>
        {/each}
      </div>
    </div>
  </div>
</div>
{#if browse.total === 0 && !browse.loading && browse.columnKeys.length}
  <p class="empty" role="status">
    No rows match{browse.chips.length ? " the filter" : ""}. {count(browse.unfilteredTotal)} rows in this collection.
  </p>
{/if}
