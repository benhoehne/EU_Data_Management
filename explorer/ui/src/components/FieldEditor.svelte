<script lang="ts">
  // One user field of the record in the inspector, typed (HIG text-fields.md > Best practices,
  // pop-up-buttons.md, toggles.md, pickers.md, combo-boxes.md). Edits are committed on Enter
  // / leaving the field / choosing; Escape puts the old value back. The value on screen is the
  // pending one until a snapshot confirms it, marked with icon + words (never colour alone).
  import Lock from "@lucide/svelte/icons/lock";
  import Clock from "@lucide/svelte/icons/clock";
  import Hourglass from "@lucide/svelte/icons/hourglass";
  import Plus from "@lucide/svelte/icons/plus";
  import Send from "@lucide/svelte/icons/send";
  import Users from "@lucide/svelte/icons/users";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { api } from "../lib/api";
  import { app } from "../lib/app-state.svelte";
  import { browse } from "../lib/browse.svelte";
  import { edits } from "../lib/edit.svelte";
  import { editableNumber, parseNumberInput } from "../lib/number";
  import type { EditField } from "../lib/types";
  import { brussels } from "../lib/format";
  import { t } from "../lib/i18n/index.svelte";
  import { ownerName } from "../lib/teams";
  import CopyButton from "./CopyButton.svelte";
  import { ui } from "../lib/ui.svelte";

  let { field }: { field: EditField } = $props();

  const def = $derived(field.field);
  const type = $derived(def.field_type);
  const live = $derived(field.pending && field.pending.state !== "conflict" ? field.pending : null);
  // D19: what others sent and the operator has not published yet is shown on top of the published value
  const peerApplied = $derived(!live && field.peer?.applied ? field.peer.applied : null);
  const peerHeld = $derived(!live && field.peer ? field.peer.held : []);
  const own = $derived(live ? live.value : peerApplied ? peerApplied.value : field.value);
  const inherited = $derived(own === null && !field.pending && field.inherited_value !== null);
  /** What the field shows when nothing is being typed. */
  const source = $derived<string | null>(inherited ? field.inherited_value : own);
  const shownText = $derived(type === "number" ? editableNumber(source) : (source ?? ""));

  let draft = $state<string | null>(null);
  let problem = $state<string | null>(null);
  const text = $derived(draft ?? shownText);
  const inputId = $derived(`uf-${def.id}`);
  const hintId = $derived(`uf-hint-${def.id}`);
  const isPi = $derived(def.key === "pi");

  // autocomplete: PI from the snapshot (original spelling), person fields from the values used so far
  let piOptions = $state<string[]>([]);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const options = $derived(
    isPi
      ? piOptions
      : [...new Set([...(app.settings?.user ? [app.settings.user] : []), ...field.suggestions])],
  );
  function suggest(value: string) {
    if (!isPi) return;
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        piOptions = (await api.piSuggestions(browse.entity, value)).map((s) => s.value);
      } catch {
        piOptions = [];
      }
    }, 120);
  }

  async function commit(raw: string) {
    if (draft === null && raw === shownText) return; // untouched: nothing to parse or queue
    let canonical = raw.trim();
    if (type === "number") {
      const parsed = parseNumberInput(raw);
      if (!parsed.ok) {
        problem = parsed.reason;
        return;
      }
      canonical = parsed.text;
    }
    const current = type === "number" ? (source ?? "") : (source ?? "");
    const same = type === "number" ? Number(canonical || NaN) === Number(current || NaN) || canonical === current : canonical === current;
    if (same) {
      draft = null;
      problem = null;
      return;
    }
    const failed = await edits.setValue(def.id, canonical);
    if (failed) {
      problem = failed;
      return;
    }
    draft = null;
    problem = null;
  }

  function onkeydown(e: KeyboardEvent) {
    if (e.key === "Enter" && (type === "text" || type === "number" || type === "user")) {
      e.preventDefault();
      void commit(e.currentTarget instanceof HTMLInputElement ? e.currentTarget.value : text);
    } else if (e.key === "Escape" && (draft !== null || problem)) {
      // cancel the edit first; a second Escape closes the pane
      e.stopPropagation();
      draft = null;
      problem = null;
    }
  }

  // B9: a team field of another team is shown, not edited (the core refuses the edit anyway). Plain
  // text, not a disabled input that looks editable. There are no logins, so the note says who can.
  const readOnly = $derived(field.editable_by_me === false);
  const teamName = $derived(field.team_label ?? def.team_key ?? "");
  const readText = $derived(
    source === null
      ? null
      : type === "bool"
        ? source === "true"
          ? t("common.yes")
          : t("common.no")
        : type === "number"
          ? editableNumber(source)
          : source,
  );

  const stateLabel = $derived(
    field.pending?.state === "queued"
      ? t("field.unsent")
      : field.pending?.state === "sent"
        ? t("field.sent")
        : field.pending?.state === "held"
          ? field.pending.held_other
            ? t("field.held", { other: field.pending.held_other })
            : t("field.heldUnknown")
          : field.pending?.state === "conflict"
          ? t("field.conflict")
          : null,
  );

  // K4: the hint line exists only while it has something to say (no reserved empty line under every field)
  const hasHint = $derived(
    !!(problem || stateLabel || peerApplied || peerHeld.length || inherited || def.pending || field.updated_by),
  );
  const describedBy = $derived(hasHint ? hintId : undefined);
</script>

{#snippet peerNote()}
  {#if peerApplied}
    <span class="uf-peer"><Users size={14} aria-hidden="true" /> {t("field.peerSent", { author: peerApplied.author, when: brussels(peerApplied.at) })} · {t("field.peerPublished", { value: field.value ?? t("common.blank") })}</span>
  {/if}
  {#if peerHeld.length}
    <span class="uf-peer uf-peer-conflict"><TriangleAlert size={14} aria-hidden="true" /> {t("field.peerConflict")}</span>
    {#each peerHeld as h (h.author + h.at)}
      <span class="uf-peer-held muted">{t("field.peerHeld", { value: h.value ?? t("common.blank"), author: h.author, when: brussels(h.at) })}</span>
    {/each}
  {/if}
{/snippet}

{#if readOnly}
  <div class="uf uf-readonly" data-key={def.key} role="group" aria-labelledby="{inputId}-label">
    <div class="uf-head"><div class="uf-label" id="{inputId}-label">{def.label}</div><CopyButton field={def.label} text={readText ?? ""} /></div>
    <div class="uf-value" aria-describedby={hintId}>{#if readText === null}<span class="muted">{t("common.blank")}</span>{:else}{readText}{/if}</div>
    <div id={hintId} class="uf-hint small muted"><Lock size={14} aria-hidden="true" /> {def.owner_user ? t("teams.readonlyPersonal", { name: ownerName(def.owner_user) }) : t("teams.readonly", { team: teamName })}</div>
    {#if peerApplied || peerHeld.length}<div class="uf-hint small">{@render peerNote()}</div>{/if}
  </div>
{:else}
<div class="uf" class:uf-pending={live} class:uf-peer-wrap={peerApplied} class:uf-inherited={inherited} data-key={def.key}>
  <div class="uf-head"><label for={inputId} class="uf-label">{def.label}</label><CopyButton field={def.label} text={readText ?? ""} /></div>

  {#if type === "choice"}
    <div class="uf-row">
      <select
        id={inputId}
        value={source ?? ""}
        aria-describedby={describedBy}
        aria-invalid={problem ? "true" : undefined}
        onchange={(e) => commit(e.currentTarget.value)}
        {onkeydown}
      >
        <option value="">{t("common.blank")}</option>
        {#each def.choices ?? [] as choice (choice)}<option value={choice}>{choice}</option>{/each}
        {#if source && !(def.choices ?? []).includes(source)}<option value={source}>{source}</option>{/if}
      </select>
      <button type="button" class="icon-btn" aria-label={t("field.addChoiceAria", { label: def.label })} title={t("field.addChoiceTip")} onclick={() => (ui.addChoiceFor = def.id)}>
        <Plus size={14} aria-hidden="true" />
      </button>
    </div>
  {:else if type === "bool"}
    <div class="uf-row">
      <label class="check uf-check">
        <input
          id={inputId}
          type="checkbox"
          checked={source === "true"}
          indeterminate={source === null}
          aria-describedby={describedBy}
          onchange={(e) => commit(e.currentTarget.checked ? "true" : "false")}
          {onkeydown}
        />
        {source === "true" ? t("common.yes") : source === "false" ? t("common.no") : t("common.notSet")}
      </label>
      {#if source !== null}<button type="button" class="link small" onclick={() => commit("")}>{t("common.clear")}</button>{/if}
    </div>
  {:else if type === "date"}
    <input
      id={inputId}
      type="date"
      value={source ?? ""}
      aria-describedby={describedBy}
      aria-invalid={problem ? "true" : undefined}
      onchange={(e) => commit(e.currentTarget.value)}
      {onkeydown}
    />
  {:else}
    <input
      id={inputId}
      type="text"
      inputmode={type === "number" ? "decimal" : undefined}
      autocomplete="off"
      list={type === "user" || isPi ? `${inputId}-list` : undefined}
      value={text}
      aria-describedby={describedBy}
      aria-invalid={problem ? "true" : undefined}
      class:num={type === "number"}
      oninput={(e) => {
        draft = e.currentTarget.value;
        problem = null;
        suggest(e.currentTarget.value);
      }}
      onfocus={(e) => isPi && suggest(e.currentTarget.value)}
      onblur={(e) => {
        if (draft !== null) void commit(e.currentTarget.value);
      }}
      {onkeydown}
    />
    {#if type === "user" || isPi}
      <datalist id="{inputId}-list">{#each options as option (option)}<option value={option}></option>{/each}</datalist>
    {/if}
  {/if}

  {#if hasHint}
  <div id={hintId} class="uf-hint small">
    {#if problem}
      <span class="uf-problem" role="alert"><TriangleAlert size={14} aria-hidden="true" /> {problem}</span>
    {:else if stateLabel}
      <span class="uf-state" class:uf-conflict={field.pending?.state === "conflict"}>
        {#if field.pending?.state === "sent"}<Send size={14} aria-hidden="true" />{:else if field.pending?.state === "held"}<Hourglass size={14} aria-hidden="true" />{:else if field.pending?.state === "conflict"}<TriangleAlert size={14} aria-hidden="true" />{:else}<Clock size={14} aria-hidden="true" />{/if}
        {stateLabel}{#if live}{" "}· {t("field.savedValue", { value: field.value ?? t("common.blank") })}{/if}
      </span>
    {:else if peerApplied || peerHeld.length}
      {@render peerNote()}
    {:else if inherited}
      <span class="muted">{t(browse.entity === "projects" ? "field.inheritedProject" : "field.inheritedRecord")}</span>
    {:else if def.pending}
      <span class="muted">{t("field.newField")}</span>
    {:else if field.updated_by}
      <span class="muted">{t("field.updatedBy", { by: field.updated_by, when: brussels(field.updated_at) })}</span>
    {/if}
  </div>
  {/if}
</div>
{/if}
