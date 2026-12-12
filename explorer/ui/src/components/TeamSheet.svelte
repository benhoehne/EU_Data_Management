<script lang="ts">
  // B14 bulk assignment: one team for all selected rows (or the release), one changeset file. The sheet asks the
  // core what it would allow (`record_team_info`) and says how many rows will change and which cannot, with the
  // reason; then the core's own answer is shown, because it decides (the assignment is partial: refused rows are
  // skipped, the rest is queued).
  import { untrack } from "svelte";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { api, errorText } from "../lib/api";
  import { browse } from "../lib/browse.svelte";
  import { count } from "../lib/format";
  import { edits } from "../lib/edit.svelte";
  import { msg, t } from "../lib/i18n/index.svelte";
  import { bulkPreview, refusalReason, summarizeOutcome, type AssignOutcome, type RecordTeamInfo } from "../lib/record-team";
  import { teamReasonText } from "../lib/team-text";
  import { teams } from "../lib/teams.svelte";
  import { ui } from "../lib/ui.svelte";
  import Sheet from "./Sheet.svelte";

  /** Rows listed before "and n more" (the list can be long). */
  const SHOWN = 12;
  const NONE = "__none";

  let ids = $state<string[]>([]);
  let entity = $state(browse.entity);
  let infos = $state<RecordTeamInfo[] | null>(null);
  let chosen = $state<string | null>(null); // a team key, NONE for "no team", null = nothing chosen yet
  let problem = $state<string | null>(null);
  let busy = $state(false);
  let result = $state<{ outcome: AssignOutcome; target: string | null } | null>(null);

  $effect(() => {
    if (!ui.teamOpen) return;
    // only opening starts over: clearing the ticked rows after the assignment must not reset the result
    untrack(() => {
      ids = browse.targetIds();
      entity = browse.entity;
      infos = null;
      chosen = null;
      problem = null;
      result = null;
      void api
        .recordTeamInfo(entity, ids)
        .then((list) => (infos = list))
        .catch((e) => (problem = errorText(e)));
    });
  });

  const target = $derived(chosen === null ? undefined : chosen === NONE ? null : chosen);
  const preview = $derived(infos && target !== undefined ? bulkPreview(infos, target) : null);
  const label = $derived(chosen && chosen !== NONE ? (teams.all.find((x) => x.key === chosen)?.label ?? chosen) : "");

  /** The acronym of a loaded row (the list cache), else its id. */
  function nameOf(id: string): string {
    const at = browse.answerColumns.indexOf("acronym");
    if (at >= 0) {
      for (const page of Object.values(browse.pages)) {
        const row = page.find((r) => r.id === id);
        if (row && typeof row.cells[at] === "string" && row.cells[at]) return row.cells[at] as string;
      }
    }
    return id;
  }

  async function submit(ev: SubmitEvent) {
    ev.preventDefault();
    if (target === undefined) return;
    busy = true;
    problem = null;
    const outcome = await edits.assignTeam(ids, target, entity);
    busy = false;
    if (typeof outcome === "string") return (problem = outcome);
    result = { outcome, target };
    browse.clearMarks();
    const s = summarizeOutcome(outcome);
    edits.notice =
      s.refused > 0
        ? msg("warning", "team.noticeRefused", { n: count(s.changed), refused: count(s.refused) })
        : msg("info", "team.notice", { n: count(s.changed) });
  }

  function reasonOf(entityId: string, raw: string): string {
    return teamReasonText(result ? refusalReason(infos ?? [], entityId, result.target) : null, raw);
  }
</script>

<Sheet open={ui.teamOpen} title={ids.length === 1 ? t("team.sheetTitle") : t("team.sheetTitleN", { n: count(ids.length) })} id="team" onclose={() => (ui.teamOpen = false)}>
  {#if result}
    {@const s = summarizeOutcome(result.outcome)}
    <div role="status">
      <p>{s.changed > 0 ? t("team.resultChanged", { n: count(s.changed) }) : t("team.resultNone")}</p>
      {#if s.reverted + s.unchanged > 0}<p class="muted">{t("team.resultSame", { n: count(s.reverted + s.unchanged) })}</p>{/if}
      {#if s.refused > 0}
        <p><strong>{t("team.resultRefused", { n: count(s.refused) })}</strong></p>
        <ul class="plain team-refused">
          {#each result.outcome.refused.slice(0, SHOWN) as r (r.entity_id)}
            <li><strong>{nameOf(r.entity_id)}</strong> <span class="muted">{reasonOf(r.entity_id, r.reason)}</span></li>
          {/each}
        </ul>
        {#if s.refused > SHOWN}<p class="small muted">{t("team.more", { n: count(s.refused - SHOWN) })}</p>{/if}
      {/if}
      {#if s.changed > 0}<p class="small muted">{t("team.sendHint")}</p>{/if}
    </div>
    <div class="sheet-actions">
      <button type="button" class="primary" onclick={() => (ui.teamOpen = false)}>{t("team.done")}</button>
    </div>
  {:else}
    <form onsubmit={submit} novalidate>
      <p class="muted">{ids.length === 1 ? t("team.introOne") : t("team.introMany", { n: count(ids.length) })}</p>
      <fieldset class="team-choices">
        <legend>{t("team.label")}</legend>
        {#each teams.all as team (team.key)}
          <label class="team-choice"><input type="radio" name="team-target" value={team.key} bind:group={chosen} /> {team.label}</label>
        {/each}
        <label class="team-choice"><input type="radio" name="team-target" value={NONE} bind:group={chosen} /> {t("team.release")}</label>
      </fieldset>

      <div class="team-preview" aria-live="polite">
        {#if target === undefined}
          <p class="small muted">{t("team.choose")}</p>
        {:else if !preview}
          <p class="small muted" role="status">{t("common.loading")}</p>
        {:else}
          <p>
            {target === null ? t("team.previewRelease", { n: count(preview.assign.length) }) : t("team.previewAssign", { n: count(preview.assign.length), team: label })}
            {#if preview.same.length}<span class="muted"> {t("team.previewSame", { n: count(preview.same.length) })}</span>{/if}
          </p>
          {#if preview.refused.length}
            <p><strong>{t("team.previewRefused", { n: count(preview.refused.length) })}</strong></p>
            <ul class="plain team-refused">
              {#each preview.refused.slice(0, SHOWN) as r (r.id)}
                <li><strong>{nameOf(r.id)}</strong> <span class="muted">{teamReasonText(r.reason)}</span></li>
              {/each}
            </ul>
            {#if preview.refused.length > SHOWN}<p class="small muted">{t("team.more", { n: count(preview.refused.length - SHOWN) })}</p>{/if}
          {/if}
        {/if}
      </div>

      {#if problem}
        <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>{t("status.error")}</strong> {problem}</span></p>
      {/if}
      <div class="sheet-actions">
        <button type="button" onclick={() => (ui.teamOpen = false)}>{t("common.cancel")}</button>
        <button type="submit" class="primary" disabled={busy || ids.length === 0 || target === undefined || !preview || preview.assign.length === 0}>
          {target === null ? t("team.releaseAction") : t("team.assign")}
        </button>
      </div>
    </form>
  {/if}
</Sheet>
