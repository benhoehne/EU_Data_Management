<script lang="ts">
  // A modal sheet over the window (HIG sheets.md > Best practices / > Desktop (macOS)): one task,
  // a clear default action, Esc cancels. The content is only rendered while open, so the form
  // starts fresh every time and ids never repeat.
  import type { Snippet } from "svelte";

  let {
    open,
    title,
    id,
    onclose,
    children,
    wide = false,
  }: { open: boolean; title: string; id: string; onclose: () => void; children: Snippet; wide?: boolean } = $props();

  let dialog: HTMLDialogElement;
  $effect(() => {
    if (open && !dialog.open) dialog.showModal();
    else if (!open && dialog.open) dialog.close();
  });
</script>

<dialog bind:this={dialog} class="sheet" class:wide aria-labelledby="{id}-title" {onclose}>
  {#if open}
    <h2 id="{id}-title">{title}</h2>
    {@render children()}
  {/if}
</dialog>
