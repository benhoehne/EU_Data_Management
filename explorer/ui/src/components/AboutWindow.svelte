<script lang="ts">
  // Brief 10.2: the About window carries the large logo (seal a = 126 px) with margin d = 2c on all
  // sides; the brand headline uses bold + capitals (10.3). Branding stays out of the other windows
  // (HIG branding.md > Best practices).
  import { onMount } from "svelte";
  import { app } from "../lib/app-state.svelte";
  import { logoLarge } from "../lib/brand";
  import { t } from "../lib/i18n/index.svelte";
  import Logo from "./Logo.svelte";

  onMount(() => {
    void app.init();
    let stop: (() => void) | undefined;
    app.listenSettings().then((off) => (stop = off));
    return () => stop?.();
  });
</script>

<main class="about">
  <div class="about-logo"><Logo logo={logoLarge} alt="Universität Heidelberg" /></div>
  <h1 class="brand-headline">EU Data Explorer</h1>
  <p class="muted">{t("about.version", { version: app.settings?.app_version ?? "" })}</p>
  <p>{t("about.text")}</p>
  <p class="muted small">{t("about.logo")}</p>
</main>
