<script lang="ts">
  // Match review (plan B6a): open suggestions by kind, the two records side by side with the
  // signals behind the score, and the effect of each decision in words. A decision is queued
  // (like an edit) and applied by the operator. Accepting a merge supersedes every other open
  // suggestion that touches one of the two records, so that is said BEFORE the decision.
  import GitMerge from "@lucide/svelte/icons/git-merge";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import Clock from "@lucide/svelte/icons/clock";
  import { errorText } from "../lib/api";
  import { api } from "../lib/api";
  import { app } from "../lib/app-state.svelte";
  import { browse } from "../lib/browse.svelte";
  import { briefName, humanSignal, kindEffect, kindLabel } from "../lib/briefs";
  import { edits } from "../lib/edit.svelte";
  import { brussels } from "../lib/format";
  import { columnLabel, intlTag, msg, t } from "../lib/i18n/index.svelte";
  import type { CandidateEntry, MergeView, RecordBrief } from "../lib/types";
  import OverlapList from "./OverlapList.svelte";
  import Sheet from "./Sheet.svelte";

  let confirm = $state<CandidateEntry | null>(null);
  let undoing = $state<MergeView | null>(null);
  let showSkipped = $state(false);
  let problem = $state<string | null>(null);
  let showUndone = $state(false);

  const groups = $derived(
    (edits.candidates ?? []).map((g) => ({
      ...g,
      candidates: g.candidates.filter((c) => showSkipped || !edits.skipped.includes(c.id)),
    })),
  );
  const total = $derived((edits.candidates ?? []).reduce((n, g) => n + g.candidates.length, 0));
  const merges = $derived(edits.merges.filter((m) => showUndone || !m.undone_at));

  const FIELDS: [string, string, (b: RecordBrief) => string | null][] = [
    ["acronym", "Acronym", (b) => b.acronym],
    ["title", "Title", (b) => b.title],
    ["source_number", "Number", (b) => b.source_number],
    ["status_code", "Status", (b) => b.status_code],
    ["call_identifier", "Call", (b) => b.call_identifier],
    ["pi", "PI", (b) => b.pi],
  ];

  async function decide(c: CandidateEntry, decision: "accept" | "reject") {
    problem = null;
    try {
      await api.decideCandidate(c.id, decision);
      confirm = null;
      edits.notice = msg("info", "matches.queuedNotice", {
        what: decision === "accept" ? kindEffect(c.kind) : t("matches.rejection"),
        left: briefName(c.left),
        right: briefName(c.right),
      });
      await edits.afterChange();
    } catch (e) {
      problem = errorText(e);
      confirm = null;
    }
  }

  function accept(c: CandidateEntry) {
    if (c.merges && c.overlaps.length) confirm = c;
    else void decide(c, "accept");
  }

  function skip(c: CandidateEntry) {
    edits.skipped = [...edits.skipped, c.id];
  }

  async function undo(m: MergeView) {
    problem = null;
    try {
      await api.undoMerge(m.id);
      undoing = null;
      edits.notice = msg("info", "matches.undoNotice", { merged: briefName(m.merged), survivor: briefName(m.survivor) });
      await edits.afterChange();
    } catch (e) {
      problem = errorText(e);
      undoing = null;
    }
  }

  async function showMissingPi() {
    await app.show("proposals");
    await browse.setPiMissing(true);
  }
</script>

<div class="view wide-view">
  <h2>{t("matches.title")}</h2>
  <p class="muted">
    {total === 0 ? t("matches.noneOpen") : t("matches.open", { n: total })}
    {t("matches.hint")}
  </p>
  <p>
    <button type="button" class="link" onclick={showMissingPi}>{t("matches.showMissingPi")}</button>
    {#if edits.skipped.length}
      · <button type="button" class="link" onclick={() => (showSkipped = !showSkipped)}>
        {t(showSkipped ? "matches.hideSkipped" : "matches.showSkipped", { n: edits.skipped.length })}
      </button>
    {/if}
  </p>
  {#if problem}
    <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>{t("status.error")}</strong> {problem}</span></p>
  {/if}

  {#each groups as group (group.kind)}
    <h3 class="kind-title">{kindLabel(group.kind)} ({group.candidates.length})</h3>
    {#each group.candidates as c (c.id)}
      <article class="candidate" aria-labelledby="cand-{c.id}">
        <div class="candidate-head">
          <h4 id="cand-{c.id}">{t("matches.pair", { left: briefName(c.left), right: briefName(c.right) })}</h4>
          <span class="muted small">{t("matches.score", { score: new Intl.NumberFormat(intlTag(), { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(c.score) })}{c.created_by_user ? ` · ${t("matches.byHand")}` : ""}</span>
        </div>
        <div class="pair">
          {#each [c.left, c.right] as rec, side (side)}
            <div>
              <h5 class="visually-hidden">{side === 0 ? t("matches.first") : t("matches.second")}</h5>
              <dl>
                {#each FIELDS as [key, label, get] (key)}
                  <dt>{columnLabel(key, label)}</dt>
                  <dd>{rec ? (get(rec) ?? t("common.blank")) : t("common.notFound")}</dd>
                {/each}
              </dl>
            </div>
          {/each}
        </div>
        {#if c.signals.length}
          <ul class="signals" aria-label={t("matches.why")}>
            {#each c.signals as s (s.name)}<li>{humanSignal(s.name, s.value)}</li>{/each}
          </ul>
        {/if}
        {#if c.pending}
          <p class="status status-info" role="status">
            <Clock size={14} aria-hidden="true" />
            <span>
              {c.pending.sent
                ? c.pending.decision === "accept"
                  ? t("matches.sentAccept", { effect: kindEffect(c.kind) })
                  : t("matches.sentReject")
                : c.pending.decision === "accept"
                  ? t("matches.queuedAccept", { effect: kindEffect(c.kind) })
                  : t("matches.queuedReject")}
            </span>
          </p>
        {/if}
        {#if c.merges && c.overlaps.length && !c.pending}
          <p class="small muted"><TriangleAlert size={14} aria-hidden="true" /> {t("matches.supersedes", { n: c.overlaps.length })}</p>
        {/if}
        {#if c.already_merged}
          <p class="small muted"><TriangleAlert size={14} aria-hidden="true" /> {t("matches.alreadyMerged")}</p>
        {/if}
        <div class="candidate-actions">
          <button type="button" class="primary" disabled={c.pending?.sent || c.already_merged} onclick={() => accept(c)}>{t("matches.accept", { effect: kindEffect(c.kind) })}</button>
          <button type="button" disabled={c.pending?.sent} onclick={() => decide(c, "reject")}>{t("matches.reject")}</button>
          {#if !c.pending}<button type="button" onclick={() => skip(c)}>{t("matches.skip")}</button>{/if}
        </div>
      </article>
    {:else}
      <p class="muted">{t("common.none")}</p>
    {/each}
  {/each}

  <h3 class="kind-title">{t("matches.history")}</h3>
  <p class="muted small">
    <label class="check"><input type="checkbox" bind:checked={showUndone} /> {t("matches.showUndone")}</label>
  </p>
  {#if merges.length === 0}
    <p class="muted">{t("matches.noMerges")}</p>
  {:else}
    <ul class="plain">
      {#each merges as m (m.id)}
        <li class="candidate">
          <div class="candidate-head">
            <span><GitMerge size={14} aria-hidden="true" /> <strong>{t("matches.mergedInto", { merged: briefName(m.merged), survivor: briefName(m.survivor) })}</strong></span>
            <span class="muted small">{t("matches.byAt", { by: m.merged_by ?? t("matches.operator"), when: brussels(m.merged_at) })}</span>
          </div>
          {#if m.undone_at}
            <p class="muted small">{t("matches.undone", { by: m.undone_by ?? t("matches.operator"), when: brussels(m.undone_at) })}</p>
          {:else}
            <button type="button" onclick={() => (undoing = m)}>{t("matches.undoButton")}</button>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</div>

<Sheet open={confirm !== null} title={t("matches.confirmTitle")} id="confirm-accept" onclose={() => (confirm = null)}>
  {#if confirm}
    <p>{t("matches.confirmText", { left: briefName(confirm.left), right: briefName(confirm.right) })}</p>
    <OverlapList overlaps={confirm.overlaps} />
    <div class="sheet-actions">
      <button type="button" onclick={() => (confirm = null)}>{t("common.cancel")}</button>
      <button type="button" class="primary" onclick={() => confirm && decide(confirm, "accept")}>{t("matches.confirmButton")}</button>
    </div>
  {/if}
</Sheet>

<Sheet open={undoing !== null} title={t("matches.undoTitle")} id="confirm-undo" onclose={() => (undoing = null)}>
  {#if undoing}
    <p>{t("matches.undoText", { merged: briefName(undoing.merged), survivor: briefName(undoing.survivor) })}</p>
    <p class="muted">{t("matches.undoHint")}</p>
    <div class="sheet-actions">
      <button type="button" onclick={() => (undoing = null)}>{t("common.cancel")}</button>
      <button type="button" class="primary" onclick={() => undoing && undo(undoing)}>{t("matches.undoConfirm")}</button>
    </div>
  {/if}
</Sheet>
