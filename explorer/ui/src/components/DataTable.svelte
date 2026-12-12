<script lang="ts">
  // HIG lists-and-tables.md > Desktop (macOS): sortable column headings (click again = reverse),
  // context menu per row (context-menus.md > Desktop). Column resizing and alternating rows are not
  // done in B5 (cut, listed in the status report).
  // Virtualised: only the rows in view (+ overscan) exist in the DOM; rows arrive in pages of 200.
  // ARIA grid with aria-rowcount/aria-rowindex and aria-activedescendant so focus survives recycling.
  import ArrowDown from "@lucide/svelte/icons/arrow-down";
  import ArrowUp from "@lucide/svelte/icons/arrow-up";
  import Check from "@lucide/svelte/icons/check";
  import Clock from "@lucide/svelte/icons/clock";
  import Hourglass from "@lucide/svelte/icons/hourglass";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import Users from "@lucide/svelte/icons/users";
  import { browse, MAX_WIDTH, MIN_WIDTH } from "../lib/browse.svelte";
  import { copyText, flash } from "../lib/clipboard";
  import { brussels, cellText, count, isNumeric } from "../lib/format";
  import { tick } from "svelte";
  import { columnLabel, t } from "../lib/i18n/index.svelte";
  import { ui } from "../lib/ui.svelte";
  import { TEAM_COLUMN } from "../lib/record-team";
  import TeamBadge from "./TeamBadge.svelte";

  /** D19: tooltip of a cell that carries (or waits with) other users' unpublished values (B14: also a team). */
  function peerTitle(pm: { applied: { author: string; at: string } | null; held: unknown[] }): string {
    const sent = pm.applied ? t("cell.peer", { author: pm.applied.author, when: brussels(pm.applied.at) }) : "";
    return pm.held.length ? [t("cell.peerConflict"), sent].filter(Boolean).join(" ") : sent;
  }

  const OVERSCAN = 8;
  const FALLBACK_VIEWPORT = 600; // jsdom has no layout

  let scroller = $state<HTMLDivElement>();
  let scrollTop = $state(0);
  let viewport = $state(0);
  let rowH = $state(28);
  let rootPx = $state(16);
  /** Cell focus inside the focused row (Left/Right); `null` = the row itself is the focus. */
  let focusCol = $state<number | null>(null);

  const view = $derived(viewport || FALLBACK_VIEWPORT);
  const bodyViewport = $derived(Math.max(rowH, view - rowH));
  const first = $derived(Math.max(0, Math.floor(scrollTop / rowH) - OVERSCAN));
  const last = $derived(Math.min(browse.total - 1, Math.ceil((scrollTop + bodyViewport) / rowH) + OVERSCAN));
  const indexes = $derived(last >= first ? Array.from({ length: last - first + 1 }, (_, i) => first + i) : []);
  const template = $derived(browse.shown.map((c) => `${browse.widthOf(c)}rem`).join(" "));
  const widthRem = $derived(browse.shown.reduce((sum, c) => sum + browse.widthOf(c), 0));

  function measure() {
    // row height follows the root font size (rem), so text scaling keeps the rows readable
    const root = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    rootPx = root;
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

  const isEmpty = $derived(browse.total === 0 && !browse.loading && browse.columnKeys.length > 0);
  const filtered = $derived(browse.chips.length > 0 || !!browse.search || browse.piMissing);
  const pageStep = $derived(Math.max(1, Math.floor(bodyViewport / rowH) - 1));

  function onKey(e: KeyboardEvent) {
    // keys on the header buttons keep their own behaviour (Enter/Space activate the sort)
    if (e.target !== e.currentTarget) return;
    const at = browse.selectedIndex ?? -1;
    switch (e.key) {
      case "ArrowDown":
        if (e.shiftKey && at >= 0) browse.markRange(at, at + 1);
        move(at + 1);
        break;
      case "ArrowUp":
        if (e.shiftKey && at > 0) browse.markRange(at, at - 1);
        move(at < 0 ? 0 : at - 1);
        break;
      case "ArrowRight":
      case "ArrowLeft":
        if (browse.selectedIndex === null || e.metaKey || e.ctrlKey || e.altKey) return;
        moveCell(e.key === "ArrowRight" ? direction() : -direction());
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
      case "F2":
        // edit (brief section 3): open the inspector and put the cursor in its first field
        if (browse.selectedIndex !== null) {
          ui.inspectorOpen = true;
          ui.editRequest++;
        }
        break;
      case " ":
        // tick the row for a bulk action
        if (browse.selectedIndex !== null) {
          const id = browse.rowAt(browse.selectedIndex)?.id;
          if (id) browse.toggleMark(id);
        }
        break;
      case "c":
      case "C": {
        // the native Copy item may or may not deliver this key (macOS menu accelerator); the `copy` event covers that
        if (!(e.metaKey || e.ctrlKey)) return;
        const source = copySource();
        if (!source) return;
        void copyText(source.text, source.key);
        break;
      }
      case "a":
      case "A":
        if (!(e.metaKey || e.ctrlKey)) return;
        void browse.markAll();
        break;
      case "ContextMenu":
      case "F10":
        if (e.key === "F10" && !e.shiftKey) return;
        if (browse.selectedIndex !== null) {
          const el = document.getElementById(`row-${browse.selectedIndex}`)?.getBoundingClientRect();
          ui.contextMenu = { x: (el?.left ?? 0) + 24, y: (el?.bottom ?? 0), index: browse.selectedIndex, col: focusCol };
        }
        break;
      case "Escape":
        if (ui.contextMenu) ui.contextMenu = null;
        else if (browse.marked.length) browse.clearMarks();
        else if (ui.inspectorOpen) ui.inspectorOpen = false;
        else return;
        break;
      default:
        return;
    }
    e.preventDefault();
  }

  // A5: the header row is one tab stop (roving tabindex): Left/Right/Home/End move between the sort buttons,
  // Enter/Space sort. Tab goes on to the next pane instead of walking through every column.
  let headCol = $state(0);
  const headStop = $derived(Math.max(0, Math.min(headCol, browse.shown.length - 1)));
  /** Screen-reader note after a column was moved (live region). */
  let moveNote = $state("");
  async function moveBy(delta: -1 | 1) {
    const column = browse.shown[headStop];
    if (!column) return;
    const at = await browse.shiftColumn(column.key, delta);
    if (at < 0) return;
    headCol = at;
    moveNote = t("table.moved", { column: columnLabel(column.key, column.label), n: at + 1, total: browse.shown.length });
    await tick();
    scroller?.querySelectorAll<HTMLElement>(".grid-head .sort")[at]?.focus();
  }
  function onHeadKey(e: KeyboardEvent) {
    // Alt+Left / Alt+Right moves the column (visually: in a right-to-left layout Left is later in the order)
    if (e.altKey && !e.ctrlKey && !e.metaKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      e.preventDefault();
      void moveBy(((e.key === "ArrowRight" ? 1 : -1) * direction()) as -1 | 1);
      return;
    }
    const last = browse.shown.length - 1;
    const to = e.key === "ArrowRight" ? headStop + 1 : e.key === "ArrowLeft" ? headStop - 1 : e.key === "Home" ? 0 : e.key === "End" ? last : null;
    if (to === null) return;
    e.preventDefault();
    const next = Math.max(0, Math.min(last, to));
    headCol = next;
    scroller?.querySelectorAll<HTMLElement>(".grid-head .sort")[next]?.focus();
  }

  // ---- cell focus and copying (B9a Part 3b) ----
  const direction = () => (scroller && getComputedStyle(scroller).direction === "rtl" ? -1 : 1);
  $effect(() => {
    if (focusCol !== null && focusCol >= browse.shown.length) focusCol = null;
  });
  const display = (c: number, rowIndex: number) => {
    const column = browse.shown[c];
    const cell = browse.rowAt(rowIndex)?.cells[c];
    return column ? (cellText(column, cell ?? null) ?? "") : "";
  };
  /** The text a copy takes: the focused cell, else the focused row as tab-separated text (as displayed). */
  function copySource(): { text: string; key: "copy.done" | "copy.rowDone" } | null {
    const i = browse.selectedIndex;
    if (i === null || !browse.rowAt(i)) return null;
    if (focusCol !== null) return { text: display(focusCol, i), key: "copy.done" };
    return { text: browse.shown.map((_, c) => display(c, i)).join("\t"), key: "copy.rowDone" };
  }
  function onCopy(e: ClipboardEvent) {
    // only with the grid itself focused: a text field or a button keeps its own copy
    if (e.target !== e.currentTarget) return;
    const source = copySource();
    if (!source) return;
    e.preventDefault();
    e.clipboardData?.setData("text/plain", source.text);
    flash(source.key);
  }
  function moveCell(dir: number) {
    const n = browse.shown.length;
    if (!n || browse.selectedIndex === null) return;
    focusCol = focusCol === null ? (dir > 0 ? 0 : n - 1) : Math.max(0, Math.min(n - 1, focusCol + dir));
    const at = browse.selectedIndex;
    void tick().then(() => document.getElementById(`cell-${at}-${focusCol}`)?.scrollIntoView?.({ block: "nearest", inline: "nearest" }));
  }
  function cellOf(e: Event): number | null {
    const el = (e.target as HTMLElement | null)?.closest<HTMLElement>('[role="gridcell"]');
    const n = Number(el?.getAttribute("aria-colindex"));
    return el && n ? n - 1 : null;
  }

  // ---- column widths (B9a Part 3a) ----
  const hint = "col-resize-hint";
  const px = (rem: number) => Math.round(rem * rootPx);
  /** Width that fits the header and the loaded rows of a column; `null` when nothing is loaded to measure. */
  function fitWidth(column: (typeof browse.shown)[number], c: number): number | null {
    const rows = Object.values(browse.pages).flat().slice(0, 600);
    if (!rows.length || !scroller) return null;
    const sample = scroller.querySelector<HTMLElement>('[role="gridcell"]');
    const head = scroller.querySelector<HTMLElement>('[role="columnheader"] .sort');
    const canvas = document.createElement("canvas").getContext?.("2d") ?? null;
    const cs = sample ? getComputedStyle(sample) : null;
    const hs = head ? getComputedStyle(head) : null;
    const measure = (text: string, weight: string, size: string, family: string) => {
      if (canvas) {
        canvas.font = `${weight} ${size} ${family}`;
        return canvas.measureText(text).width;
      }
      return text.length * (parseFloat(size) || 14) * 0.6; // no canvas (tests): a rough estimate
    };
    let widest = 0;
    for (const row of rows) {
      const text = cellText(column, row.cells[c] ?? null) ?? "";
      widest = Math.max(widest, measure(text, cs?.fontWeight ?? "400", cs?.fontSize ?? "14px", cs?.fontFamily ?? "sans-serif"));
    }
    const label = measure(columnLabel(column.key, column.label), hs?.fontWeight ?? "600", hs?.fontSize ?? "14px", hs?.fontFamily ?? "sans-serif") + 20;
    const padding = 2 * 8 + 4; // cell padding (--space-2 each side) and a little air
    return Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, (Math.max(widest, label) + padding) / rootPx));
  }
  /** Double click / Enter on the edge: fit to the content; reset to the default when there is nothing to measure. */
  function autoFit(column: (typeof browse.shown)[number], c: number) {
    const fit = fitWidth(column, c);
    browse.setWidth(column.key, fit);
  }
  function startDrag(e: PointerEvent, column: (typeof browse.shown)[number]) {
    if (e.button !== 0) return;
    e.preventDefault();
    const handle = e.currentTarget as HTMLElement;
    handle.setPointerCapture?.(e.pointerId);
    handle.focus();
    const startX = e.clientX;
    const startW = browse.widthOf(column);
    const sign = direction();
    const move = (ev: PointerEvent) => browse.setWidth(column.key, startW + (sign * (ev.clientX - startX)) / rootPx, false);
    const stop = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", stop);
      handle.removeEventListener("pointercancel", stop);
      browse.setWidth(column.key, browse.widthOf(column));
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
  }
  function onResizeKey(e: KeyboardEvent, column: (typeof browse.shown)[number], c: number) {
    const step = e.shiftKey ? 2 : 0.5;
    const w = browse.widthOf(column);
    if (e.key === "ArrowRight") browse.setWidth(column.key, w + direction() * step);
    else if (e.key === "ArrowLeft") browse.setWidth(column.key, w - direction() * step);
    else if (e.key === "Enter") autoFit(column, c);
    else if (e.key === "Home") browse.setWidth(column.key, null);
    else return;
    e.preventDefault();
  }

  // ---- reordering by dragging a header (pointer events; Alt+Left/Right is the keyboard way) ----
  const DRAG_THRESHOLD = 5; // px before a press on a header turns into a drag
  let dragKey = $state<string | null>(null);
  /** Insertion boundary among the shown columns (0 = before the first, n = after the last). */
  let dropAt = $state<number | null>(null);
  let swallowClick = false;
  const dropOffset = $derived(dropAt === null ? 0 : browse.shown.slice(0, dropAt).reduce((sum, c) => sum + browse.widthOf(c), 0));

  function boundaryAt(clientX: number): number {
    const heads = Array.from(scroller?.querySelectorAll<HTMLElement>('.grid-head [role="columnheader"]') ?? []);
    const sign = direction();
    for (let i = 0; i < heads.length; i++) {
      const r = heads[i].getBoundingClientRect();
      const mid = r.left + r.width / 2;
      if (sign > 0 ? clientX < mid : clientX > mid) return i;
    }
    return heads.length;
  }
  function startHeadDrag(e: PointerEvent, column: (typeof browse.shown)[number]) {
    // the edge handle resizes; only the primary button drags
    if (e.button !== 0 || (e.target as HTMLElement).closest(".col-resize")) return;
    const startX = e.clientX;
    let active = false;
    const move = (ev: PointerEvent) => {
      if (!active && Math.abs(ev.clientX - startX) < DRAG_THRESHOLD) return;
      active = true;
      dragKey = column.key;
      dropAt = boundaryAt(ev.clientX);
    };
    const end = (commit: boolean) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      window.removeEventListener("keydown", key, true);
      const at = dropAt;
      dragKey = null;
      dropAt = null;
      if (!active) return;
      swallowClick = true; // the click that ends the drag must not sort
      setTimeout(() => (swallowClick = false), 0);
      if (!commit || at === null) return;
      const shown = browse.shown;
      if (at >= shown.length) void browse.moveColumn(column.key, shown[shown.length - 1].key, "after");
      else void browse.moveColumn(column.key, shown[at].key, "before");
    };
    const up = () => end(true);
    const cancel = () => end(false);
    const key = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.stopPropagation();
        end(false);
      }
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
    window.addEventListener("keydown", key, true);
  }
  function onSortClick(key: string) {
    if (swallowClick) return;
    void browse.sortBy(key);
  }

  function sortState(key: string): "ascending" | "descending" | "none" {
    if (browse.sort?.key !== key) return "none";
    return browse.sort.dir === "asc" ? "ascending" : "descending";
  }
</script>

<div
  class="grid-scroll"
  class:is-empty={isEmpty}
  role="grid"
  tabindex="0"
  aria-multiselectable="true"
  aria-label={t(browse.entity === "projects" ? "table.projects" : "table.proposals")}
  aria-rowcount={browse.total + 1}
  aria-colcount={browse.shown.length}
  aria-busy={browse.loading}
  class:cell-mode={focusCol !== null}
  aria-activedescendant={browse.selectedIndex !== null && browse.selectedIndex >= first && browse.selectedIndex <= last
    ? focusCol !== null
      ? `cell-${browse.selectedIndex}-${focusCol}`
      : `row-${browse.selectedIndex}`
    : undefined}
  oncopy={onCopy}
  bind:this={scroller}
  onscroll={(e) => (scrollTop = e.currentTarget.scrollTop)}
  onkeydown={onKey}
>
  <div class="grid-inner" style:width="{widthRem}rem">
    <div class="grid-row grid-head" role="row" aria-rowindex="1" style:grid-template-columns={template} style:height="{rowH}px">
      {#each browse.shown as column, c (column.key)}
        <!-- pointer drag is an extra to Alt+Left/Right on the sort button, so the header needs no key handler -->
        <!-- svelte-ignore a11y_no_static_element_interactions, a11y_interactive_supports_focus -->
        <div role="columnheader" aria-colindex={c + 1} aria-sort={sortState(column.key)} class:num={isNumeric(column.kind)} class:dragging={dragKey === column.key} onpointerdown={(e) => startHeadDrag(e, column)}>
          <button type="button" class="sort" tabindex={c === headStop ? 0 : -1} onfocus={() => (headCol = c)} onkeydown={onHeadKey} onclick={() => onSortClick(column.key)} title={t("table.sortMoveTip", { column: columnLabel(column.key, column.label) })}>
            <span>{columnLabel(column.key, column.label)}</span>
            {#if browse.sort?.key === column.key}
              {#if browse.sort.dir === "asc"}<ArrowUp size={12} aria-hidden="true" />{:else}<ArrowDown size={12} aria-hidden="true" />{/if}
            {/if}
          </button>
          <!-- a focusable separator is a widget (ARIA window splitter pattern); Svelte only knows it as static -->
          <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
          <span
            class="col-resize"
            role="separator"
            aria-orientation="vertical"
            tabindex={c === headStop ? 0 : -1}
            aria-label={t("table.resize", { column: columnLabel(column.key, column.label) })}
            aria-describedby={hint}
            aria-valuenow={px(browse.widthOf(column))}
            aria-valuemin={px(MIN_WIDTH)}
            aria-valuemax={px(MAX_WIDTH)}
            onpointerdown={(e) => startDrag(e, column)}
            onkeydown={(e) => onResizeKey(e, column, c)}
            onfocus={() => (headCol = c)}
            ondblclick={() => autoFit(column, c)}
          ></span>
        </div>
      {/each}
      {#if dropAt !== null}<span class="col-drop" aria-hidden="true" style:inset-inline-start="{dropOffset}rem"></span>{/if}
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
            class:marked={row && browse.isMarked(row.id)}
            role="row"
            aria-rowindex={i + 2}
            aria-selected={browse.selectedIndex === i || (!!row && browse.isMarked(row.id))}
            style:grid-template-columns={template}
            style:height="{rowH}px"
            tabindex="-1"
            onclick={(e) => {
              ui.contextMenu = null;
              focusCol = null; // a click selects the row; the cell focus comes from Left/Right
              if ((e.metaKey || e.ctrlKey) && row) {
                // the row that was selected before counts as the first of the selection
                if (!browse.marked.length && browse.selectedId) browse.toggleMark(browse.selectedId);
                browse.toggleMark(row.id);
              } else if (e.shiftKey && browse.selectedIndex !== null) {
                browse.markRange(browse.selectedIndex, i);
              } else {
                browse.clearMarks();
              }
              browse.selectIndex(i);
              scroller?.focus({ preventScroll: true });
            }}
            oncontextmenu={(e) => {
              e.preventDefault();
              if (row && !browse.isMarked(row.id)) browse.clearMarks();
              browse.selectIndex(i);
              ui.contextMenu = { x: e.clientX, y: e.clientY, index: i, col: cellOf(e) };
            }}
          >
            {#each browse.shown as column, c (column.key)}
              {@const cell = row?.cells[c]}
              {@const shown = row ? cellText(column, cell ?? null) : ""}
              {@const isTeam = column.key === TEAM_COLUMN}
              {@const team = isTeam && row ? browse.teamOf(row) : null}
              {@const mark = row ? (isTeam ? browse.teamMarks[row.id] : browse.marks[`${row.id}|${column.key}`]) : undefined}
              {@const pm = row && !(mark && mark.state !== "conflict") ? (isTeam ? browse.teamPeerMarks[row.id] : browse.peerMarks[`${row.id}|${column.key}`]) : undefined}
              <div role="gridcell" id="cell-{i}-{c}" aria-colindex={c + 1} class:cell-focus={browse.selectedIndex === i && focusCol === c} class:num={isNumeric(column.kind)} class:cell-pending={mark && mark.state !== "conflict"} class:cell-peer={pm}
                title={mark ? (mark.state === "queued" ? t("cell.queued") : mark.state === "sent" ? t("cell.sent") : mark.state === "held" ? t("cell.held") : t("cell.conflict")) : pm ? peerTitle(pm) : team?.inherited ? t("team.inheritedTip") : (shown ?? undefined)}>
                {#if c === 0 && row && browse.isMarked(row.id)}<span class="mark-tick"><Check size={12} aria-hidden="true" /><span class="visually-hidden">{t("table.selectedForBulk")} </span></span>{/if}
                {#if mark && mark.state !== "conflict"}{#if mark.state === "held"}<Hourglass size={12} aria-hidden="true" />{:else}<Clock size={12} aria-hidden="true" />{/if}<span class="visually-hidden">{mark.state === "queued" ? t("cell.srQueued") : mark.state === "held" ? t("cell.srHeld") : t("cell.srSent")} </span>{:else if pm}{#if pm.held.length}<TriangleAlert size={12} aria-hidden="true" /><span class="visually-hidden">{t("cell.srPeerConflict")} </span>{:else}<Users size={12} aria-hidden="true" /><span class="visually-hidden">{t("cell.srPeer")} </span>{/if}{/if}
                {#if !row}
                  <span class="skeleton" aria-hidden="true"></span>
                {:else if shown === null}
                  <span class="blank" aria-hidden="true">&ndash;</span><span class="visually-hidden">{t("common.blank")}</span>
                {:else if team?.key}
                  <TeamBadge teamKey={team.key} inherited={team.inherited} />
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
<span id={hint} class="visually-hidden">{t("table.resizeHint")}</span>
{#if isEmpty}
  <div class="empty" role="status">
    <p class="empty-text">{t(filtered ? "table.emptyFiltered" : "table.empty", { total: browse.unfilteredTotal })}</p>
    {#if filtered}
      <button type="button" onclick={() => void browse.clearFilters()}>{t("table.clearFilters")}</button>
    {/if}
  </div>
{/if}
<span class="visually-hidden" role="status">{moveNote}</span>
