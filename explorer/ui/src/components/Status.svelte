<script lang="ts">
  // Status is always icon + word + text, never colour alone (brief; plan accessibility rule).
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import CircleX from "@lucide/svelte/icons/circle-x";
  import Info from "@lucide/svelte/icons/info";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { statusText, t } from "../lib/i18n/index.svelte";
  import type { StatusMessage } from "../lib/types";

  let { status }: { status: StatusMessage | null } = $props();

  const WORDS = { ok: "status.ok", info: "status.info", warning: "status.warning", error: "status.error" } as const;
  const ICONS = { ok: CircleCheck, info: Info, warning: TriangleAlert, error: CircleX } as const;
  const Icon = $derived(status ? ICONS[status.kind] : null);
</script>

<p class="status" role="status">
  {#if status && Icon}
    <span class="status-{status.kind}">
      <Icon size={16} aria-hidden="true" />
    </span>
    <span><strong>{t(WORDS[status.kind])}</strong> {statusText(status)}</span>
  {/if}
</p>
