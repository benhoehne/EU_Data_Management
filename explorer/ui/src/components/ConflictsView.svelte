<script lang="ts">
  // Conflicts: changes of the user that the operator could not apply (plan B6). Base = the value
  // the user saw, yours = what the user entered, current = the value now. "Re-apply on current"
  // exists for value edits only; everything else can be discarded (re-decide afterwards).
  import Hourglass from "@lucide/svelte/icons/hourglass";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { briefName, kindEffect, kindLabel } from "../lib/briefs";
  import { t, tOptional } from "../lib/i18n/index.svelte";
  import { edits } from "../lib/edit.svelte";
  import { brussels } from "../lib/format";
  import { ownerName } from "../lib/teams";
  import { teams } from "../lib/teams.svelte";
  import type { ConflictView } from "../lib/types";

  const kindText = (kind: string) => tOptional(`conflicts.kind.${kind}`) ?? kind;

  let problem = $state<string | null>(null);
  const heldItems = $derived((edits.summary?.items ?? []).filter((i) => i.state === "held"));
  const shown = (v: string | null | undefined) => (v === null || v === undefined || v === "" ? t("common.blank") : v);

  async function act(c: ConflictView, action: "reapply_on_current" | "discard") {
    problem = (await edits.resolve(c.entry_id, action)) ?? null;
  }
</script>

<div class="view wide-view">
  <p class="muted">{t("conflicts.intro")}</p>
  {#if problem}
    <p class="status status-error" role="alert"><TriangleAlert size={16} aria-hidden="true" /> <span><strong>{t("status.error")}</strong> {problem}</span></p>
  {/if}

  {#if edits.conflicts.length === 0}
    <p class="empty-note" role="status">{t("conflicts.none")}</p>
  {/if}

  <!-- B10: clashes the operator decides. Read only: no re-apply, no discard, and not counted as conflicts. -->
  {#if heldItems.length}
    <section class="held-group" aria-labelledby="held-title" data-testid="held-group">
      <h2 class="conflict-title" id="held-title">{t("conflicts.heldTitle", { n: heldItems.length })}</h2>
      <p class="muted small">{t("conflicts.heldIntro")}</p>
      <ul class="plain pending-list">
        {#each heldItems as item (item.id)}
          <li><span class="pending-text"><Hourglass size={14} aria-hidden="true" /> {item.held_other ? t("pending.heldItem", { text: item.text, other: item.held_other }) : t("pending.heldItemUnknown", { text: item.text })}</span></li>
        {/each}
      </ul>
    </section>
  {/if}

  {#each edits.conflicts as c (c.entry_id)}
    <section class="conflict" aria-labelledby="conf-{c.entry_id}">
      <h2 class="conflict-title" id="conf-{c.entry_id}">
        {kindText(c.kind)}:
        {#if c.kind === "decide_match" && c.candidate}
          {briefName(c.candidate.left)} and {briefName(c.candidate.right)}
        {:else if c.record}
          {briefName(c.record)}{c.field ? `, ${c.field.label}` : ""}
        {:else if c.field}
          {c.field.label}
        {/if}
      </h2>
      <p class="conflict-reason"><TriangleAlert size={14} aria-hidden="true" /> <strong>{t("conflicts.why")}</strong> {c.reason}
        <span class="muted small"> · {brussels(c.detected_at)}</span></p>

      {#if c.kind === "set_value"}
        <table class="three">
          <caption class="visually-hidden">{t("conflicts.valuesOf", { field: c.field?.label ?? t("conflicts.theField") })}</caption>
          <thead><tr><th scope="col">{t("conflicts.base")}</th><th scope="col">{t("conflicts.yours")}</th><th scope="col">{t("conflicts.current")}</th></tr></thead>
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
        {#if c.yours}<p>{t("conflicts.addChoices")} <strong>{c.yours}</strong></p>{/if}
      {:else if c.kind === "decide_match" && c.candidate}
        <p>
          {c.decision === "accept"
            ? t("conflicts.acceptedMatch", { kind: kindLabel(c.candidate.kind), effect: kindEffect(c.candidate.kind) })
            : t("conflicts.rejectedMatch", { kind: kindLabel(c.candidate.kind) })}
        </p>
      {/if}

      <div class="conflict-actions">
        {#if c.actions.includes("reapply_on_current")}
          <button type="button" class="primary" onclick={() => act(c, "reapply_on_current")}>{t("conflicts.reapply")}</button>
        {/if}
        {#if c.actions.includes("discard")}
          <button type="button" onclick={() => act(c, "discard")}>{t("conflicts.discard")}</button>
        {/if}
      </div>
      {#if c.kind === "define_field" && /already exists/.test(c.reason)}
        <p class="small muted">{t("conflicts.keyHint")}</p>
      {:else if c.kind !== "define_field" && c.field?.owner_user && teams.fields.find((f) => f.id === c.field?.id)?.scope !== "my_personal" && !c.actions.includes("reapply_on_current")}
        <p class="small muted">{t("conflicts.personalHint", { name: ownerName(c.field.owner_user) })}</p>
      {:else if c.field?.team_key && !teams.mineKeys.includes(c.field.team_key) && !c.actions.includes("reapply_on_current")}
        <p class="small muted">{t("conflicts.teamHint", { team: teams.label(c.field.team_key) })}</p>
      {:else if !c.actions.includes("reapply_on_current")}
        <p class="small muted">{t("conflicts.discardHint")}</p>
      {/if}
    </section>
  {/each}
</div>
