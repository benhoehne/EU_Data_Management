<script lang="ts">
  // Brief section 10.2: <picture> with the colour logo, the negative logo in dark mode, srcset
  // @1x/@2x, width/height = CSS size. No filter, opacity, object-fit or transform on the image.
  import type { LogoSet } from "../lib/brand";

  let { logo, alt = "" }: { logo: LogoSet; alt?: string } = $props();
</script>

<picture class="logo">
  <source media="(prefers-color-scheme: dark)" srcset={logo.negative} />
  <img src={logo.src} srcset={logo.colour} width={logo.width} height={logo.height} {alt} />
</picture>
