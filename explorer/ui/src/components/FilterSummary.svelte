<script lang="ts">
  // Signature element (brief section 5): the filter summary that is also the export header.
  // Own judgement; the chips are removable, the text is selectable and copyable.
  import Copy from "@lucide/svelte/icons/copy";
  import X from "@lucide/svelte/icons/x";
  import { app } from "../lib/app-state.svelte";
  import { browse } from "../lib/browse.svelte";
  import { brussels, count } from "../lib/format";

  let copied = $state(false);

  const line = $derived(
    `${browse.summary || "No filters"} · ${count(browse.total)} of ${count(browse.unfilteredTotal)} rows` +
      (app.snapshot ? ` · Snapshot ${app.snapshot.seq}, ${brussels(app.snapshot.published_at)} (Europe/Brussels)` : ""),
  );

  async function copy() {
    try {
      await navigator.clipboard.writeText(line);
      copied = true;
      setTimeout(() => (copied = false), 1500);
    } catch {
      /* clipboard unavailable */
    }
  }
</script>

<section class="summary" aria-label="Filter summary">
  <ul class="chips">
    {#each browse.chips as chip (chip.key)}
      <li class="chip">
        <span class="chip-text"><strong>{chip.label}:</strong> {chip.text}</span>
        <button type="button" class="chip-x" aria-label="Remove filter {chip.label}" onclick={() => browse.removeChip(chip.key)}>
          <X size={12} aria-hidden="true" />
        </button>
      </li>
    {:else}
      <li class="muted">No filters</li>
    {/each}
  </ul>
  <p class="summary-line">
    <span aria-live="polite" class="rowcount">{count(browse.total)} of {count(browse.unfilteredTotal)} rows</span>
    {#if app.snapshot}
      <span class="muted">Snapshot {app.snapshot.seq} · {brussels(app.snapshot.published_at)} · Europe/Brussels</span>
    {/if}
    <button type="button" class="link" onclick={copy} title="Copy the filter summary as text">
      <Copy size={12} aria-hidden="true" /> {copied ? "Copied" : "Copy summary"}
    </button>
  </p>
</section>
