<script lang="ts">
  // "Add choice…" on a choice field (contract v1.2 `add_choices`): values can be added, never
  // removed or renamed. The new value is usable at once (before the operator publishes it).
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { api, errorText } from "../lib/api";
  import { edits } from "../lib/edit.svelte";
  import { msg, t } from "../lib/i18n/index.svelte";
  import { ui } from "../lib/ui.svelte";
  import Sheet from "./Sheet.svelte";

  let text = $state("");
  let problem = $state<string | null>(null);
  const field = $derived(edits.state?.fields.find((f) => f.field.id === ui.addChoiceFor)?.field ?? null);

  $effect(() => {
    if (ui.addChoiceFor) {
      text = "";
      problem = null;
    }
  });

  async function submit(ev: SubmitEvent) {
    ev.preventDefault();
    if (!field) return;
    const name = field.label; // `field` follows the open sheet and is gone once it closes
    problem = null;
    try {
      const added = await api.addChoices(field.id, text.split("\n"));
      if (!added.length) {
        problem = t("addchoice.exists");
        return;
      }
      ui.addChoiceFor = null;
      edits.notice = msg("info", "addchoice.added", { values: added.map((a) => `“${a}”`).join(", "), field: name });
      await edits.afterChange();
    } catch (e) {
      problem = errorText(e);
    }
  }
</script>

<Sheet open={ui.addChoiceFor !== null} title={field ? t("addchoice.title", { field: field.label }) : t("addchoice.titleBare")} id="addchoice" onclose={() => (ui.addChoiceFor = null)}>
  <form onsubmit={submit} novalidate>
    <p class="muted">{t("addchoice.intro")}</p>
    <label class="field">{t("addchoice.newValue")}
      <textarea rows="3" bind:value={text}></textarea>
    </label>
    {#if problem}
      <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>{t("status.error")}</strong> {problem}</span></p>
    {/if}
    <div class="sheet-actions">
      <button type="button" onclick={() => (ui.addChoiceFor = null)}>{t("common.cancel")}</button>
      <button type="submit" class="primary">{t("addchoice.titleBare")}</button>
    </div>
  </form>
</Sheet>
