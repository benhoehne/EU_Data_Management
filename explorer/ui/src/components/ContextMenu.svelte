<script lang="ts">
  // HIG context-menus.md > Best practices: few items, unavailable items are hidden, not dimmed, and every
  // command is also in the menu bar: Edit Value / Set PI / Match with are in Edit, Show inspector in View.
  // Copy ID / Copy row are own judgement (not in the menu bar). "Match with..." is hidden for a bulk selection
  // (it needs exactly one record) and Set PI says how many rows it applies to.
  import { browse } from "../lib/browse.svelte";
  import { columnLabel, t } from "../lib/i18n/index.svelte";
  import { ui } from "../lib/ui.svelte";
  import { runCommand } from "../lib/commands";
  import { copyText, flash } from "../lib/clipboard";
  import { cellText } from "../lib/format";

  let menu = $state<HTMLUListElement>();
  const target = $derived(ui.contextMenu);
  const row = $derived(target ? browse.rowAt(target.index) : undefined);

  $effect(() => {
    if (!target) return;
    menu?.querySelector<HTMLElement>('[role="menuitem"]:not([aria-disabled="true"])')?.focus();
    const away = (e: MouseEvent) => {
      if (!menu?.contains(e.target as Node)) ui.contextMenu = null;
    };
    window.addEventListener("mousedown", away);
    return () => window.removeEventListener("mousedown", away);
  });

  /** The cell the menu was opened on (right click, or the focused cell with the keyboard). */
  const column = $derived(target?.col !== undefined && target.col !== null ? browse.shown[target.col] : undefined);
  const cell = $derived(column && row ? row.cells[target!.col!] : undefined);
  const shownText = $derived(column ? (cellText(column, cell ?? null) ?? "") : "");
  const canFilter = $derived(!!column && column.filter !== "none" && cell !== null && cell !== undefined);

  async function copy(text: string | undefined, done: "copy.done" | "copy.rowDone" = "copy.done") {
    ui.contextMenu = null;
    if (text) await copyText(text, done);
    document.querySelector<HTMLElement>(".grid-scroll")?.focus();
  }

  async function filterBy() {
    const col = column;
    const value = shownText;
    const raw = cell ?? null; // read before the menu closes: these are derived from it
    ui.contextMenu = null;
    if (col && (await browse.filterByValue(col, raw))) flash("filter.added", { column: columnLabel(col.key, col.label), value });
    document.querySelector<HTMLElement>(".grid-scroll")?.focus();
  }

  function run(id: string) {
    ui.contextMenu = null;
    runCommand(id, performance.now(), true);
  }

  function onKey(e: KeyboardEvent) {
    const items = [...(menu?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([aria-disabled="true"])') ?? [])];
    const at = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "ArrowDown") items[(at + 1) % items.length]?.focus();
    else if (e.key === "ArrowUp") items[(at - 1 + items.length) % items.length]?.focus();
    else if (e.key === "Escape" || e.key === "Tab") {
      ui.contextMenu = null;
      document.querySelector<HTMLElement>(".grid-scroll")?.focus();
    } else return;
    e.preventDefault();
    e.stopPropagation();
  }
</script>

{#if target}
  <ul
    class="context-menu"
    role="menu"
    aria-label={t("ctx.aria")}
    bind:this={menu}
    style:left="{target.x}px"
    style:top="{target.y}px"
    onkeydown={onKey}
    tabindex="-1"
  >
    <li role="none"><button role="menuitem" type="button" onclick={() => run("edit-value")}>{t("ctx.edit")}</button></li>
    <li role="none">
      <button role="menuitem" type="button" onclick={() => run("set-pi")}>
        {browse.marked.length > 1 ? t("ctx.setPiN", { n: browse.marked.length }) : t("ctx.setPi")}
      </button>
    </li>
    <li role="none">
      <button role="menuitem" type="button" onclick={() => run("assign-team")}>
        {browse.marked.length > 1 ? t("ctx.assignTeamN", { n: browse.marked.length }) : t("ctx.assignTeam")}
      </button>
    </li>
    {#if browse.marked.length <= 1}
      <li role="none"><button role="menuitem" type="button" onclick={() => run("match-with")}>{t("ctx.matchWith")}</button></li>
    {/if}
    <li role="separator" aria-hidden="true"></li>
    {#if column}
      <li role="none"><button role="menuitem" type="button" onclick={() => copy(shownText)}>{t("ctx.copyValue")}</button></li>
    {/if}
    <li role="none">
      <button role="menuitem" type="button" onclick={() => copy(row ? browse.shown.map((c, i) => cellText(c, row.cells[i] ?? null) ?? "").join("\t") : undefined, "copy.rowDone")}>{t("ctx.copyRow")}</button>
    </li>
    <li role="none"><button role="menuitem" type="button" onclick={() => copy(row?.id)}>{t("ctx.copyId")}</button></li>
    {#if canFilter}
      <li role="none"><button role="menuitem" type="button" onclick={filterBy}>{t("ctx.filterBy")}</button></li>
    {/if}
    <li role="none">
      <button role="menuitem" type="button" onclick={() => { ui.inspectorOpen = true; ui.contextMenu = null; }}>{t("ctx.showInspector")}</button>
    </li>
  </ul>
{/if}
