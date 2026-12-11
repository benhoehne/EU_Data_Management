<script lang="ts">
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { browse } from "../lib/browse.svelte";
  import { t } from "../lib/i18n/index.svelte";
</script>

{#if browse.error}
  <p class="status status-error" role="alert">
    <TriangleAlert size={16} aria-hidden="true" />
    <span><strong>{t("status.error")}</strong> {browse.error}</span>
  </p>
{/if}
