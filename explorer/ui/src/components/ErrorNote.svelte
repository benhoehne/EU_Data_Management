<script lang="ts">
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { browse } from "../lib/browse.svelte";
</script>

{#if browse.error}
  <p class="status status-error" role="alert">
    <TriangleAlert size={16} aria-hidden="true" />
    <span><strong>Error:</strong> {browse.error}</span>
  </p>
{/if}
