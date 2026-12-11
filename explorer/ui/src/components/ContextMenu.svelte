<script lang="ts">
  // HIG context-menus.md > Best practices: the same commands as elsewhere, unavailable ones disabled
  // rather than hidden. Editing and matching arrive with B6/B6a (placeholders).
  import { browse } from "../lib/browse.svelte";
  import { ui } from "../lib/ui.svelte";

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

  async function copy(text: string | undefined) {
    ui.contextMenu = null;
    if (text) await navigator.clipboard?.writeText(text).catch(() => {});
    document.querySelector<HTMLElement>(".grid-scroll")?.focus();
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
    aria-label="Row actions"
    bind:this={menu}
    style:left="{target.x}px"
    style:top="{target.y}px"
    onkeydown={onKey}
    tabindex="-1"
  >
    <li role="none"><button role="menuitem" type="button" onclick={() => copy(row?.id)}>Copy ID</button></li>
    <li role="none">
      <button role="menuitem" type="button" onclick={() => copy(row?.cells.map((c) => c ?? "").join("\t"))}>Copy row</button>
    </li>
    <li role="none">
      <button role="menuitem" type="button" onclick={() => { ui.inspectorOpen = true; ui.contextMenu = null; }}>Show inspector</button>
    </li>
    <li role="separator"></li>
    <li role="none"><button role="menuitem" type="button" aria-disabled="true">Edit… (later release)</button></li>
    <li role="none"><button role="menuitem" type="button" aria-disabled="true">Match with… (later release)</button></li>
  </ul>
{/if}
