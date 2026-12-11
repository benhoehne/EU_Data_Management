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
  import { briefName, humanSignal, KIND_LABEL } from "../lib/briefs";
  import { edits } from "../lib/edit.svelte";
  import { brussels } from "../lib/format";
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

  const FIELDS: [string, (b: RecordBrief) => string | null][] = [
    ["Acronym", (b) => b.acronym],
    ["Title", (b) => b.title],
    ["Number", (b) => b.source_number],
    ["Status", (b) => b.status_code],
    ["Call", (b) => b.call_identifier],
    ["PI", (b) => b.pi],
  ];

  async function decide(c: CandidateEntry, decision: "accept" | "reject") {
    problem = null;
    try {
      await api.decideCandidate(c.id, decision);
      confirm = null;
      edits.notice = {
        kind: "info",
        text: `${decision === "accept" ? c.effect : "Rejection"} queued for ${briefName(c.left)} and ${briefName(c.right)}. Send changes to share it.`,
      };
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
      edits.notice = {
        kind: "info",
        text: `Undo requested for ${briefName(m.merged)} and ${briefName(m.survivor)}. Send changes to share it. The pair will not be suggested again.`,
      };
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
  <h2>Match suggestions</h2>
  <p class="muted">
    {total === 0 ? "No open suggestions." : `${total} open suggestion${total === 1 ? "" : "s"}.`}
    Your decisions are queued and applied with the next snapshot. Not sure? Skip it: nothing is sent.
  </p>
  <p>
    <button type="button" class="link" onclick={showMissingPi}>Show proposals without a PI</button>
    {#if edits.skipped.length}
      · <button type="button" class="link" onclick={() => (showSkipped = !showSkipped)}>
        {showSkipped ? "Hide" : "Show"} {edits.skipped.length} skipped
      </button>
    {/if}
  </p>
  {#if problem}
    <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>Error:</strong> {problem}</span></p>
  {/if}

  {#each groups as group (group.kind)}
    <h3 class="kind-title">{KIND_LABEL[group.kind]} ({group.candidates.length})</h3>
    {#each group.candidates as c (c.id)}
      <article class="candidate" aria-labelledby="cand-{c.id}">
        <div class="candidate-head">
          <h4 id="cand-{c.id}">{briefName(c.left)} and {briefName(c.right)}</h4>
          <span class="muted small">Score {c.score.toFixed(2)}{c.created_by_user ? " · made by hand" : ""}</span>
        </div>
        <div class="pair">
          {#each [c.left, c.right] as rec, side (side)}
            <div>
              <h5 class="visually-hidden">{side === 0 ? "First record" : "Second record"}</h5>
              <dl>
                {#each FIELDS as [label, get] (label)}
                  <dt>{label}</dt>
                  <dd>{rec ? (get(rec) ?? "(blank)") : "(not found)"}</dd>
                {/each}
              </dl>
            </div>
          {/each}
        </div>
        {#if c.signals.length}
          <ul class="signals" aria-label="Why this was suggested">
            {#each c.signals as s (s.name)}<li>{humanSignal(s.name, s.value)}</li>{/each}
          </ul>
        {/if}
        {#if c.pending}
          <p class="status status-info" role="status">
            <Clock size={14} aria-hidden="true" />
            <span>
              {c.pending.sent ? "Sent" : "Queued"}: {c.pending.decision === "accept" ? c.effect : "Reject"}.
              {c.pending.sent ? "Waiting for the operator." : "You can still change it."}
            </span>
          </p>
        {/if}
        {#if c.merges && c.overlaps.length && !c.pending}
          <p class="small muted"><TriangleAlert size={14} aria-hidden="true" /> Accepting also supersedes {c.overlaps.length} other suggestion{c.overlaps.length === 1 ? "" : "s"}.</p>
        {/if}
        {#if c.already_merged}
          <p class="small muted"><TriangleAlert size={14} aria-hidden="true" /> These records already resolve to one record, so there is nothing left to accept. You can reject the suggestion.</p>
        {/if}
        <div class="candidate-actions">
          <button type="button" class="primary" disabled={c.pending?.sent || c.already_merged} onclick={() => accept(c)}>Accept: {c.effect}</button>
          <button type="button" disabled={c.pending?.sent} onclick={() => decide(c, "reject")}>Reject</button>
          {#if !c.pending}<button type="button" onclick={() => skip(c)}>Skip</button>{/if}
        </div>
      </article>
    {:else}
      <p class="muted">None.</p>
    {/each}
  {/each}

  <h3 class="kind-title">Merge history</h3>
  <p class="muted small">
    <label class="check"><input type="checkbox" bind:checked={showUndone} /> Show merges that were undone</label>
  </p>
  {#if merges.length === 0}
    <p class="muted">No merges.</p>
  {:else}
    <ul class="plain">
      {#each merges as m (m.id)}
        <li class="candidate">
          <div class="candidate-head">
            <span><GitMerge size={14} aria-hidden="true" /> <strong>{briefName(m.merged)}</strong> was merged into <strong>{briefName(m.survivor)}</strong></span>
            <span class="muted small">{m.merged_by ?? "operator"}, {brussels(m.merged_at)}</span>
          </div>
          {#if m.undone_at}
            <p class="muted small">Undone by {m.undone_by ?? "operator"}, {brussels(m.undone_at)}. The pair is not suggested again.</p>
          {:else}
            <button type="button" onclick={() => (undoing = m)}>Undo merge…</button>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</div>

<Sheet open={confirm !== null} title="Accept this merge?" id="confirm-accept" onclose={() => (confirm = null)}>
  {#if confirm}
    <p>
      <strong>{briefName(confirm.left)}</strong> and <strong>{briefName(confirm.right)}</strong> become one record.
    </p>
    <OverlapList overlaps={confirm.overlaps} />
    <div class="sheet-actions">
      <button type="button" onclick={() => (confirm = null)}>Cancel</button>
      <button type="button" class="primary" onclick={() => confirm && decide(confirm, "accept")}>Accept and merge</button>
    </div>
  {/if}
</Sheet>

<Sheet open={undoing !== null} title="Undo this merge?" id="confirm-undo" onclose={() => (undoing = null)}>
  {#if undoing}
    <p>
      <strong>{briefName(undoing.merged)}</strong> comes back as its own record, separate from <strong>{briefName(undoing.survivor)}</strong>,
      once the operator has applied your request.
    </p>
    <p class="muted">
      The pair will not be suggested again: the suggestion that led to this merge is closed as rejected. If it was a mistake, use
      "Match with…" on one of the records to link them again.
    </p>
    <div class="sheet-actions">
      <button type="button" onclick={() => (undoing = null)}>Cancel</button>
      <button type="button" class="primary" onclick={() => undoing && undo(undoing)}>Request undo</button>
    </div>
  {/if}
</Sheet>
