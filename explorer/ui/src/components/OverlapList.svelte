<script lang="ts">
  // The other open suggestions that an accepted merge would supersede (B6-core open point 1).
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { briefName, kindLabel } from "../lib/briefs";
  import { t } from "../lib/i18n/index.svelte";
  import type { Overlap } from "../lib/types";

  let { overlaps }: { overlaps: Overlap[] } = $props();
</script>

{#if overlaps.length}
  <div class="notice warn">
    <TriangleAlert size={16} aria-hidden="true" />
    <div>
      <p>
        <strong>{t("overlap.title", { n: overlaps.length })}</strong>
        {t("overlap.after")}
      </p>
      <ul class="plain">
        {#each overlaps as o (o.candidate_id)}
          <li>
            {t("overlap.item", { kind: kindLabel(o.kind), a: briefName(o.shared), b: briefName(o.other) })}
            {#if o.accept_queued}<span class="tag">{t("overlap.queued")}</span>{/if}
          </li>
        {/each}
      </ul>
      {#if overlaps.some((o) => o.accept_queued)}
        <p class="small">
          {t("overlap.conflictNote")}
        </p>
      {/if}
    </div>
  </div>
{/if}
