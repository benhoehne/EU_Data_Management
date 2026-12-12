<script lang="ts">
  // HIG popovers.md > Best practices / > Desktop (macOS): transient, closes on outside click and Esc.
  // Non-modal dialog; focus moves in on open and returns to the trigger on close.
  import type { Snippet } from "svelte";

  let {
    id,
    label,
    onclose,
    children,
  }: { id: string; label: string; onclose: () => void; children: Snippet } = $props();

  let panel: HTMLDivElement;

  function close(restoreFocus: boolean) {
    onclose();
    if (restoreFocus) (document.querySelector(`[aria-controls="${id}"]`) as HTMLElement | null)?.focus();
  }

  $effect(() => {
    const focusable = panel.querySelector<HTMLElement>("summary") ?? panel.querySelector<HTMLElement>("input:not([disabled]), button:not([disabled])");
    focusable?.focus();
    const outside = (e: MouseEvent) => {
      const anchor = panel.parentElement;
      if (anchor && !anchor.contains(e.target as Node)) close(false);
    };
    window.addEventListener("mousedown", outside);
    return () => window.removeEventListener("mousedown", outside);
  });
</script>

<div
  {id}
  class="popover"
  role="dialog"
  aria-label={label}
  bind:this={panel}
  tabindex="-1"
  onkeydown={(e) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      close(true);
    }
  }}
>
  {@render children()}
</div>
