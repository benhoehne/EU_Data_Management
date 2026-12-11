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
  import { defaultFieldTeam, ownerName } from "../lib/teams";
  import { teams } from "../lib/teams.svelte";
  import { ui } from "../lib/ui.svelte";
  import Sheet from "./Sheet.svelte";

  const TYPES: FieldType[] = ["text", "number", "date", "bool", "choice", "user"];

  let label = $state("");
  let key = $state("");
  let keyTouched = $state(false);
  let type = $state<FieldType>("text");
  let choices = $state("");
  let entities = $state<Entity[]>(["proposals"]);
  /** "" = shared (all); else the key of one of the user's own teams. */
  let team = $state("");
  /** B9a: a personal field (only the user can change it). Exclusive with a team; also for users in no team. */
  let personal = $state(false);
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
      team = defaultFieldTeam(teams.mine) ?? "";
      personal = false;
      problem = null;
    }
  });

  const keyProblem = $derived(key && !KEY_PATTERN.test(key) ? t("addfield.keyInvalid") : null);

  /**
   * A key clash: the core says "a field with the key 'x' already exists" (any field of the snapshot, also a
   * personal field the user does not see); the ingest says "key 'x' already exists as a personal field of alice".
   * The field catalogue tells whose field it is.
   */
  function collision(e: unknown): string | null {
    const text = errorText(e);
    const ingest = /key '([^']+)' already exists as a personal field of (.+)$/.exec(text);
    if (ingest) return t("addfield.keyTakenPersonal", { key: ingest[1], name: ownerName(ingest[2]) });
    const clash = /key '([^']+)' already exists/.exec(text);
    if (!clash) return null;
    const owner = teams.fields.find((f) => f.key === clash[1] && f.owner_user && f.scope !== "my_personal")?.owner_user;
    return owner ? t("addfield.keyTakenPersonal", { key: clash[1], name: ownerName(owner) }) : t("addfield.keyTaken", { key: clash[1] });
  }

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
      await api.defineField(entities, key, label.trim(), type, type === "choice" ? list : null, personal ? null : team || null, personal);
      ui.addFieldOpen = false;
      edits.notice = msg("info", "addfield.queued", { label: label.trim() });
      await edits.afterChange();
    } catch (e) {
      problem = collision(e) ?? errorText(e);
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
    {#if teams.all.length}
      <label class="field">{t("addfield.team")}
        <select bind:value={team} disabled={personal} aria-describedby="addfield-team-hint">
          {#each teams.mine as own (own.key)}<option value={own.key}>{own.label}</option>{/each}
          <option value="">{t("addfield.teamShared")}</option>
        </select>
      </label>
      <p id="addfield-team-hint" class="small muted">
        {personal ? t("addfield.teamOffPersonal") : team ? t("addfield.teamHint", { team: teams.label(team) }) : teams.mine.length ? t("addfield.sharedHint") : t("addfield.noTeamHint")}
      </p>
    {/if}
    <label class="check"><input type="checkbox" bind:checked={personal} aria-describedby="addfield-personal-hint" /> {t("addfield.personal")}</label>
    <p id="addfield-personal-hint" class="small muted">{t("addfield.personalHint")}</p>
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
