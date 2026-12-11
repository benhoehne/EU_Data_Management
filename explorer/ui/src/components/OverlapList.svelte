<script lang="ts">
  // The other open suggestions that an accepted merge would supersede (B6-core open point 1).
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { briefName, KIND_LABEL } from "../lib/briefs";
  import type { Overlap } from "../lib/types";

  let { overlaps }: { overlaps: Overlap[] } = $props();
</script>

{#if overlaps.length}
  <div class="notice warn">
    <TriangleAlert size={16} aria-hidden="true" />
    <div>
      <p>
        <strong>{overlaps.length} other open suggestion{overlaps.length === 1 ? "" : "s"} involve{overlaps.length === 1 ? "s" : ""} one of these records.</strong>
        Once the merge is applied they are superseded and disappear from the list.
      </p>
      <ul class="plain">
        {#each overlaps as o (o.candidate_id)}
          <li>
            {KIND_LABEL[o.kind]}: {briefName(o.shared)} and {briefName(o.other)}
            {#if o.accept_queued}<span class="tag">you queued an accept for it</span>{/if}
          </li>
        {/each}
      </ul>
      {#if overlaps.some((o) => o.accept_queued)}
        <p class="small">
          Two accepts that touch the same record cannot both be applied; the later one ends up in Conflicts.
        </p>
      {/if}
    </div>
  </div>
{/if}
