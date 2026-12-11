<script lang="ts">
  // "Add field" (plan D13: everyone may create). The key comes from the label and follows the
  // contract pattern; archiving is not offered here (operator action).
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { api, errorText } from "../lib/api";
  import { browse } from "../lib/browse.svelte";
  import { edits } from "../lib/edit.svelte";
  import { keyFromLabel, KEY_PATTERN } from "../lib/fieldkey";
  import type { Entity, FieldType } from "../lib/types";
  import { ui } from "../lib/ui.svelte";
  import Sheet from "./Sheet.svelte";

  const TYPES: { value: FieldType; label: string; hint: string }[] = [
    { value: "text", label: "Text", hint: "free text" },
    { value: "number", label: "Number", hint: "amounts, counts" },
    { value: "date", label: "Date", hint: "a calendar day" },
    { value: "bool", label: "Yes / no", hint: "a checkbox" },
    { value: "choice", label: "Choice", hint: "one value of a list; values can be added later, never removed" },
    { value: "user", label: "Person", hint: "a name, suggested from earlier entries" },
  ];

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

  const keyProblem = $derived(key && !KEY_PATTERN.test(key) ? "Start with a letter; then only a-z, 0-9 and _ (64 characters at most)." : null);

  function toggle(e: Entity) {
    entities = entities.includes(e) ? entities.filter((x) => x !== e) : [...entities, e];
  }

  async function submit(ev: SubmitEvent) {
    ev.preventDefault();
    problem = null;
    if (!label.trim()) return (problem = "Give the field a name.");
    if (!KEY_PATTERN.test(key)) return (problem = keyProblem ?? "Give the field a key.");
    if (!entities.length) return (problem = "Choose proposals, projects or both.");
    const list = choices.split("\n").map((c) => c.trim()).filter(Boolean);
    if (type === "choice" && !list.length) return (problem = "A choice field needs at least one value, one per line.");
    busy = true;
    try {
      await api.defineField(entities, key, label.trim(), type, type === "choice" ? list : null);
      ui.addFieldOpen = false;
      edits.notice = { kind: "info", text: `Field “${label.trim()}” is queued. Send changes to share it; it becomes available to everyone after the operator publishes it.` };
      await edits.afterChange();
    } catch (e) {
      problem = errorText(e);
    } finally {
      busy = false;
    }
  }
</script>

<Sheet open={ui.addFieldOpen} title="Add field" id="addfield" onclose={() => (ui.addFieldOpen = false)}>
  <form onsubmit={submit} novalidate>
    <p class="muted">
      Everyone can add fields. A new field is shared when you send it and active for all after the operator publishes it.
      Fields cannot be deleted here; ask the operator to archive one.
    </p>
    <label class="field">Name
      <input
        type="text"
        bind:value={label}
        autocomplete="off"
        oninput={() => { if (!keyTouched) key = keyFromLabel(label); }}
      />
    </label>
    <label class="field">Key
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
    <p id="addfield-key-hint" class="small muted">{keyProblem ?? "Made from the name. It is the field's technical name in exports and cannot change later."}</p>
    <label class="field">Type
      <select bind:value={type}>
        {#each TYPES as t (t.value)}<option value={t.value}>{t.label} - {t.hint}</option>{/each}
      </select>
    </label>
    {#if type === "choice"}
      <label class="field">Values, one per line
        <textarea rows="4" bind:value={choices}></textarea>
      </label>
    {/if}
    <fieldset>
      <legend>For</legend>
      <label class="check"><input type="checkbox" checked={entities.includes("proposals")} onchange={() => toggle("proposals")} /> Proposals</label>
      <label class="check"><input type="checkbox" checked={entities.includes("projects")} onchange={() => toggle("projects")} /> Projects</label>
    </fieldset>
    {#if problem}
      <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>Error:</strong> {problem}</span></p>
    {/if}
    <div class="sheet-actions">
      <button type="button" onclick={() => (ui.addFieldOpen = false)}>Cancel</button>
      <button type="submit" class="primary" disabled={busy}>Add field</button>
    </div>
  </form>
</Sheet>
