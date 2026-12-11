<script lang="ts">
  // "Match with…": the user found a pair the matcher missed (B6a manual match, `create_match`).
  // The record is the one selected in the list; the other one is searched here.
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { api, errorText } from "../lib/api";
  import { browse } from "../lib/browse.svelte";
  import { briefName, KIND_EFFECT, KIND_LABEL, MERGING } from "../lib/briefs";
  import { edits } from "../lib/edit.svelte";
  import type { Entity, MatchKind, Overlap, QueryRequest, Row } from "../lib/types";
  import { ui } from "../lib/ui.svelte";
  import OverlapList from "./OverlapList.svelte";
  import Sheet from "./Sheet.svelte";

  const base = $derived(browse.selectedId);
  const baseEntity = $derived(browse.entity);
  const kinds = $derived<MatchKind[]>(
    baseEntity === "projects" ? ["proposal_project"] : ["duplicate", "same_proposal", "resubmission", "proposal_project"],
  );
  let kind = $state<MatchKind>("duplicate");
  const otherEntity = $derived<Entity>(kind === "proposal_project" ? (baseEntity === "projects" ? "proposals" : "projects") : "proposals");

  let search = $state("");
  let results = $state<{ id: string; acronym: string; title: string; number: string }[]>([]);
  let other = $state<string | null>(null);
  let note = $state("");
  let overlaps = $state<Overlap[]>([]);
  let problem = $state<string | null>(null);
  let timer: ReturnType<typeof setTimeout> | undefined;

  const baseName = $derived(browse.detail?.fields.find((f) => f.key === "acronym")?.value ?? base ?? "");

  $effect(() => {
    if (ui.matchWithOpen) {
      kind = ui.matchKind ?? (baseEntity === "projects" ? "proposal_project" : "duplicate");
      search = "";
      results = [];
      other = null;
      note = "";
      overlaps = [];
      problem = null;
    }
  });

  function request(text: string): QueryRequest {
    return {
      entity: otherEntity, search: text, multi: [], contains: [], ranges: [], sort: "acronym", direction: "asc",
      page: 1, page_size: 8, columns: ["acronym", "title", "source_number"],
    };
  }

  async function find(text: string) {
    if (!text.trim()) {
      results = [];
      return;
    }
    try {
      const answer = await api.runQuery(request(text), false);
      const cols = answer.columns;
      const at = (r: Row, k: string) => String(r.cells[cols.indexOf(k)] ?? "");
      results = answer.rows
        .filter((r) => r.id !== base)
        .map((r) => ({ id: r.id, acronym: at(r, "acronym"), title: at(r, "title"), number: at(r, "source_number") }));
    } catch (e) {
      problem = errorText(e);
    }
  }

  // another kind may mean another collection (proposal or project): start the search again
  let lastEntity: Entity | null = null;
  $effect(() => {
    const e = otherEntity;
    if (lastEntity !== null && lastEntity !== e) {
      other = null;
      results = [];
      if (search.trim()) void find(search);
    }
    lastEntity = e;
  });

  const pair = $derived.by(() => {
    if (!base || !other) return null;
    // for proposal_project the proposal is on the left, the project on the right
    if (kind === "proposal_project") return baseEntity === "projects" ? { left: other, right: base } : { left: base, right: other };
    return { left: base, right: other };
  });

  $effect(() => {
    const p = pair;
    const k = kind;
    overlaps = [];
    if (!p || !MERGING.includes(k)) return;
    api.pairOverlaps(k, p.left, p.right).then((o) => (overlaps = o)).catch(() => (overlaps = []));
  });

  async function submit(ev: SubmitEvent) {
    ev.preventDefault();
    if (!pair) return (problem = "Choose the other record first.");
    problem = null;
    try {
      await api.createManualMatch(kind, pair.left, pair.right, note.trim() || null);
      ui.matchWithOpen = false;
      edits.notice = { kind: "info", text: `${KIND_EFFECT[kind]} queued. Send changes to share it; it takes effect with the next snapshot.` };
      await edits.afterChange();
    } catch (e) {
      problem = errorText(e);
    }
  }
</script>

<Sheet open={ui.matchWithOpen} title="Match {baseName} with…" id="matchwith" onclose={() => (ui.matchWithOpen = false)} wide>
  <form onsubmit={submit} novalidate>
    <fieldset>
      <legend>What do the two records have to do with each other?</legend>
      {#each kinds as k (k)}
        <label class="check">
          <input type="radio" name="kind" value={k} bind:group={kind} />
          {KIND_LABEL[k]} <span class="muted small">{KIND_EFFECT[k]}</span>
        </label>
      {/each}
    </fieldset>

    <label class="field">Search the other {otherEntity === "projects" ? "project" : "proposal"} (acronym, title, number)
      <input type="search" bind:value={search} autocomplete="off" oninput={() => { clearTimeout(timer); timer = setTimeout(() => find(search), 150); }} />
    </label>
    <div role="status" class="small muted">{search.trim() ? `${results.length} found` : ""}</div>
    {#if results.length}
      <fieldset>
        <legend>Other record</legend>
        {#each results as r (r.id)}
          <label class="check">
            <input type="radio" name="other" value={r.id} bind:group={other} />
            <span><strong>{r.acronym}</strong> {r.title} <span class="muted small">{r.number}</span></span>
          </label>
        {/each}
      </fieldset>
    {/if}

    <OverlapList {overlaps} />

    <label class="field">Note (optional)
      <input type="text" bind:value={note} autocomplete="off" />
    </label>
    {#if problem}
      <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>Error:</strong> {problem}</span></p>
    {/if}
    <div class="sheet-actions">
      <button type="button" onclick={() => (ui.matchWithOpen = false)}>Cancel</button>
      <button type="submit" class="primary" disabled={!pair}>Queue: {KIND_EFFECT[kind]}</button>
    </div>
  </form>
</Sheet>
