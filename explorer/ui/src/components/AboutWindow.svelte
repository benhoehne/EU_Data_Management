<script lang="ts">
  // Brief 10.2: the About window carries the large logo (seal a = 126 px) with margin d = 2c on all
  // sides; the brand headline uses bold + capitals (10.3). Branding stays out of the other windows
  // (HIG branding.md > Best practices).
  import { onMount } from "svelte";
  import { app } from "../lib/app-state.svelte";
  import { logoLarge } from "../lib/brand";
  import Logo from "./Logo.svelte";

  onMount(() => void app.init());
</script>

<main class="about">
  <div class="about-logo"><Logo logo={logoLarge} alt="Universität Heidelberg" /></div>
  <h1 class="brand-headline">EU Data Explorer</h1>
  <p class="muted">Version {app.settings?.app_version ?? ""}</p>
  <p>
    Proposals and projects from the EU funding portals, match suggestions and your team's own fields, read from the
    shared folder's snapshot.
  </p>
  <p class="muted small">
    Logo: &copy; Universit&auml;t Heidelberg. Used only for university purposes and not covered by the licence of
    this software.
  </p>
</main>
