<script lang="ts">
  // "Add field" (plan D13: everyone may create). The key comes from the label and follows the
  // contract pattern; archiving is not offered here (operator action).
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { api, errorText } from "../lib/api";
  import { browse } from "../lib/browse.svelte";
  import { edits } from "../lib/edit.svelte";
  import { keyFromLabel, KEY_PATTERN } from "../lib/fieldkey";
  import type { Entity, FieldType } from "../lib/types";
  import { msg, t } from "../lib/i18n/index.svelte";
  import { ui } from "../lib/ui.svelte";
  import Sheet from "./Sheet.svelte";

  const TYPES: FieldType[] = ["text", "number", "date", "bool", "choice", "user"];

  let label = $state("");
  let key = $state("");
  let keyTouched = $state(false);
  let type = $state<FieldType>("text");
  let choices = $state("");
  let entities = $state<Entity[]>(["proposals"]);
  let problem = $state<string | null>(null);
  let busy = $state(false);

  $effect(() => {
    if (ui.addFieldOpen) {
      label = "";
      key = "";
      keyTouched = false;
      type = "text";
      choices = "";
      entities = [browse.entity];
      problem = null;
    }
  });

  const keyProblem = $derived(key && !KEY_PATTERN.test(key) ? t("addfield.keyInvalid") : null);

  function toggle(e: Entity) {
    entities = entities.includes(e) ? entities.filter((x) => x !== e) : [...entities, e];
  }

  async function submit(ev: SubmitEvent) {
    ev.preventDefault();
    problem = null;
    if (!label.trim()) return (problem = t("addfield.needName"));
    if (!KEY_PATTERN.test(key)) return (problem = keyProblem ?? t("addfield.needKey"));
    if (!entities.length) return (problem = t("addfield.needEntity"));
    const list = choices.split("\n").map((c) => c.trim()).filter(Boolean);
    if (type === "choice" && !list.length) return (problem = t("addfield.needValues"));
    busy = true;
    try {
      await api.defineField(entities, key, label.trim(), type, type === "choice" ? list : null);
      ui.addFieldOpen = false;
      edits.notice = msg("info", "addfield.queued", { label: label.trim() });
      await edits.afterChange();
    } catch (e) {
      problem = errorText(e);
    } finally {
      busy = false;
    }
  }
</script>

<Sheet open={ui.addFieldOpen} title={t("addfield.title")} id="addfield" onclose={() => (ui.addFieldOpen = false)}>
  <form onsubmit={submit} novalidate>
    <p class="muted">{t("addfield.intro")}</p>
    <label class="field">{t("addfield.name")}
      <input
        type="text"
        bind:value={label}
        autocomplete="off"
        oninput={() => { if (!keyTouched) key = keyFromLabel(label); }}
      />
    </label>
    <label class="field">{t("addfield.key")}
      <input
        type="text"
        bind:value={key}
        autocomplete="off"
        spellcheck="false"
        aria-invalid={keyProblem ? "true" : undefined}
        aria-describedby="addfield-key-hint"
        oninput={() => (keyTouched = true)}
      />
    </label>
    <p id="addfield-key-hint" class="small muted">{keyProblem ?? t("addfield.keyHint")}</p>
    <label class="field">{t("addfield.type")}
      <select bind:value={type}>
        {#each TYPES as ft (ft)}<option value={ft}>{t("addfield.typeOption", { label: t(`addfield.type.${ft}`), hint: t(`addfield.type.${ft}.hint`) })}</option>{/each}
      </select>
    </label>
    {#if type === "choice"}
      <label class="field">{t("addfield.values")}
        <textarea rows="4" bind:value={choices}></textarea>
      </label>
    {/if}
    <fieldset>
      <legend>{t("addfield.for")}</legend>
      <label class="check"><input type="checkbox" checked={entities.includes("proposals")} onchange={() => toggle("proposals")} /> {t("nav.proposals")}</label>
      <label class="check"><input type="checkbox" checked={entities.includes("projects")} onchange={() => toggle("projects")} /> {t("nav.projects")}</label>
    </fieldset>
    {#if problem}
      <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>{t("status.error")}</strong> {problem}</span></p>
    {/if}
    <div class="sheet-actions">
      <button type="button" onclick={() => (ui.addFieldOpen = false)}>{t("common.cancel")}</button>
      <button type="submit" class="primary" disabled={busy}>{t("addfield.title")}</button>
    </div>
  </form>
</Sheet>
