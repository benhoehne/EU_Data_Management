<script lang="ts">
  // A small "Copy <field>" button next to an inspector value (B9a Part 3b). The value is copied as shown.
  import Copy from "@lucide/svelte/icons/copy";
  import { copyText } from "../lib/clipboard";
  import { t } from "../lib/i18n/index.svelte";

  let { field, text }: { field: string; text: string } = $props();
</script>

<button type="button" class="icon-btn copy-btn" aria-label={t("copy.field", { field })} title={t("copy.field", { field })} onclick={() => copyText(text, "copy.fieldDone", { field })}>
  <Copy size={14} aria-hidden="true" />
</button>
