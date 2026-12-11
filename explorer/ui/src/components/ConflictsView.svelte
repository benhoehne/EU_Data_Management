<script lang="ts">
  // Conflicts: changes of the user that the operator could not apply (plan B6). Base = the value
  // the user saw, yours = what the user entered, current = the value now. "Re-apply on current"
  // exists for value edits only; everything else can be discarded (re-decide afterwards).
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { briefName, KIND_EFFECT, KIND_LABEL } from "../lib/briefs";
  import { edits } from "../lib/edit.svelte";
  import { brussels } from "../lib/format";
  import type { ConflictView } from "../lib/types";

  const KIND_TEXT: Record<string, string> = {
    set_value: "Edit",
    define_field: "New field",
    archive_field: "Archive field",
    add_choices: "New choices",
    decide_match: "Match decision",
    create_match: "Manual match",
    undo_merge: "Undo merge",
  };

  let problem = $state<string | null>(null);
  const shown = (v: string | null | undefined) => (v === null || v === undefined || v === "" ? "(blank)" : v);

  async function act(c: ConflictView, action: "reapply_on_current" | "discard") {
    problem = (await edits.resolve(c.entry_id, action)) ?? null;
  }
</script>

<div class="view wide-view">
  <h2>Conflicts</h2>
  <p class="muted">
    These changes were sent but could not be applied, usually because someone else changed the same thing first.
    Nothing is lost: pick what happens to each one.
  </p>
  {#if problem}
    <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>Error:</strong> {problem}</span></p>
  {/if}

  {#if edits.conflicts.length === 0}
    <p class="empty-note" role="status">No conflicts. Everything you sent was applied or is still waiting.</p>
  {/if}

  {#each edits.conflicts as c (c.entry_id)}
    <section class="conflict" aria-labelledby="conf-{c.entry_id}">
      <h3 id="conf-{c.entry_id}">
        {KIND_TEXT[c.kind] ?? c.kind}:
        {#if c.kind === "decide_match" && c.candidate}
          {briefName(c.candidate.left)} and {briefName(c.candidate.right)}
        {:else if c.record}
          {briefName(c.record)}{c.field ? `, ${c.field.label}` : ""}
        {:else if c.field}
          {c.field.label}
        {/if}
      </h3>
      <p class="conflict-reason"><TriangleAlert size={14} aria-hidden="true" /> <strong>Why:</strong> {c.reason}
        <span class="muted small"> · {brussels(c.detected_at)}</span></p>

      {#if c.kind === "set_value"}
        <table class="three">
          <caption class="visually-hidden">Values of {c.field?.label ?? "the field"}</caption>
          <thead><tr><th scope="col">Base (what you saw)</th><th scope="col">Yours</th><th scope="col">Current</th></tr></thead>
          <tbody>
            <tr>
              <td>{shown(c.base)}</td>
              <td>{shown(c.yours)}</td>
              <td>
                {shown(c.current?.value)}
                {#if c.current?.updated_by}<span class="muted small"><br />{c.current.updated_by}, {brussels(c.current.updated_at)}</span>{/if}
              </td>
            </tr>
          </tbody>
        </table>
      {:else if c.kind === "add_choices"}
        {#if c.yours}<p>Values you wanted to add: <strong>{c.yours}</strong></p>{/if}
      {:else if c.kind === "decide_match" && c.candidate}
        <p>
          You chose to <strong>{c.decision === "accept" ? "accept" : "reject"}</strong> this {KIND_LABEL[c.candidate.kind].toLowerCase()} suggestion
          ({KIND_EFFECT[c.candidate.kind].toLowerCase()}).
        </p>
      {/if}

      <div class="conflict-actions">
        {#if c.actions.includes("reapply_on_current")}
          <button type="button" class="primary" onclick={() => act(c, "reapply_on_current")}>Re-apply on current</button>
        {/if}
        {#if c.actions.includes("discard")}
          <button type="button" onclick={() => act(c, "discard")}>Discard my change</button>
        {/if}
      </div>
      {#if !c.actions.includes("reapply_on_current")}
        <p class="small muted">Discard it, then decide again on the current state if you still want this.</p>
      {/if}
    </section>
  {/each}
</div>
