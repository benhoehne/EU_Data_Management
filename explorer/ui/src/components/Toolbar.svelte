<script lang="ts">
  import Search from "@lucide/svelte/icons/search";
  import { app } from "../lib/app-state.svelte";
</script>

<header class="toolbar">
  <div role="search" class="search">
    <Search size={16} aria-hidden="true" />
    <input
      type="search"
      aria-label="Search"
      placeholder="Search proposals and projects"
      bind:value={app.search}
      disabled
    />
  </div>
  <!-- Filters, columns and export arrive with B5. -->
</header>
