<script lang="ts">
  // The unsent changes as a list, each one can be discarded (plan B6; sheets.md). Sent changes are
  // with the operator and conflicts are resolved in the Conflicts view, so neither has a discard.
  import Clock from "@lucide/svelte/icons/clock";
  import Send from "@lucide/svelte/icons/send";
  import Hourglass from "@lucide/svelte/icons/hourglass";
  import CircleCheck from "@lucide/svelte/icons/circle-check";
  import Undo2 from "@lucide/svelte/icons/undo-2";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { tick } from "svelte";
  import { app } from "../lib/app-state.svelte";
  import { edits } from "../lib/edit.svelte";
  import { statusText, t } from "../lib/i18n/index.svelte";
  import { ui } from "../lib/ui.svelte";
  import Sheet from "./Sheet.svelte";

  const unsent = $derived((edits.summary?.items ?? []).filter((i) => i.state === "unsent"));
  const sent = $derived((edits.summary?.items ?? []).filter((i) => i.state === "sent"));
  const held = $derived((edits.summary?.items ?? []).filter((i) => i.state === "held"));
  const conflicts = $derived((edits.summary?.items ?? []).filter((i) => i.state === "conflict"));

  // C6: Discard is undoable for a few seconds (store: `edits.discardSoon`). The row turns into "Discarded - Undo"
  // in place; the change leaves the queue when the time is up, the sheet closes or any send starts.
  const discarded = $derived(edits.discarding);
  /** A live region that exists from the start, so the screen reader announces the text when it changes. */
  let announce = $state("");

  async function discardSoon(id: string) {
    edits.discardSoon(id);
    announce = t("pending.discarded", { text: unsent.find((i) => i.id === id)?.text ?? "" });
    await tick();
    document.querySelector<HTMLElement>(`[data-undo="${id}"]`)?.focus();
  }
  function undo(id: string) {
    edits.undoDiscard(id);
    announce = "";
    void tick().then(() => document.querySelector<HTMLElement>(`[data-discard="${id}"]`)?.focus());
  }
  // B10: the operator's decisions are shown once; closing the sheet (or "Got it") dismisses them.
  let sawOutcomes = false;
  $effect(() => {
    if (!ui.pendingOpen) {
      void edits.flushDiscards();
      if (sawOutcomes) {
        sawOutcomes = false;
        void edits.dismissOutcomes();
      }
    } else if (edits.outcomes.length) sawOutcomes = true;
  });
  const outcomeText = (o: (typeof edits.outcomes)[number]) =>
    t(o.decision === "keep_held" ? "pending.outcomeKeepHeld" : o.decision === "keep_current" ? "pending.outcomeKeepCurrent" : "pending.outcomeValue", {
      text: o.text,
      value: o.resolved_value === null || o.resolved_value === "" ? t("common.blank") : o.resolved_value,
    });
</script>

<Sheet open={ui.pendingOpen} title={t("pending.title")} id="pending" onclose={() => (ui.pendingOpen = false)} wide>
  <p class="muted">{t("pending.intro")}</p>
  <p class="visually-hidden" role="status">{announce}</p>

  {#if edits.notice}
    <p class="status status-{edits.notice.kind}" role="status">
      {#if edits.notice.kind === "warning" || edits.notice.kind === "error"}<TriangleAlert size={16} aria-hidden="true" />{/if}
      <span>{statusText(edits.notice)}</span>
    </p>
  {/if}

  <section aria-labelledby="pend-unsent">
    <h3 id="pend-unsent">{t("pending.notSent", { n: unsent.length })}</h3>
    {#if unsent.length}
      <ul class="plain pending-list">
        {#each unsent as item (item.id)}
          <li>
            {#if discarded[item.id]}
              <span class="pending-text muted"><Undo2 size={14} aria-hidden="true" /> {t("pending.discarded", { text: item.text })}</span>
              <button type="button" class="small" data-undo={item.id} onclick={() => undo(item.id)} aria-label={t("pending.undoAria", { text: item.text })}>{t("pending.undo")}</button>
            {:else}
              <span class="pending-text"><Clock size={14} aria-hidden="true" /> {item.text}</span>
              <button type="button" class="small" data-discard={item.id} onclick={() => discardSoon(item.id)} aria-label={t("pending.discardAria", { text: item.text })}>{t("pending.discard")}</button>
            {/if}
          </li>
        {/each}
      </ul>
    {:else}
      <p class="muted">{t("pending.nothing")}</p>
    {/if}
  </section>

  {#if sent.length}
    <section aria-labelledby="pend-sent">
      <h3 id="pend-sent">{t("pending.sentTitle", { n: sent.length })}</h3>
      <ul class="plain pending-list">
        {#each sent as item (item.id)}<li><span class="pending-text"><Send size={14} aria-hidden="true" /> {item.text}</span></li>{/each}
      </ul>
    </section>
  {/if}

  {#if edits.outcomes.length}
    <section aria-labelledby="pend-out" data-testid="held-outcomes">
      <h3 id="pend-out">{t("pending.outcomesTitle", { n: edits.outcomes.length })}</h3>
      <ul class="plain pending-list">
        {#each edits.outcomes as o (o.id)}<li><span class="pending-text"><CircleCheck size={14} aria-hidden="true" /> {outcomeText(o)}</span></li>{/each}
      </ul>
      <button type="button" class="small" onclick={() => edits.dismissOutcomes()}>{t("pending.outcomesDismiss")}</button>
    </section>
  {/if}

  {#if held.length}
    <section aria-labelledby="pend-held">
      <h3 id="pend-held">{t("pending.heldTitle", { n: held.length })}</h3>
      <p class="muted small">{t("pending.heldIntro")}</p>
      <ul class="plain pending-list">
        {#each held as item (item.id)}<li><span class="pending-text"><Hourglass size={14} aria-hidden="true" /> {item.held_other ? t("pending.heldItem", { text: item.text, other: item.held_other }) : t("pending.heldItemUnknown", { text: item.text })}</span></li>{/each}
      </ul>
    </section>
  {/if}

  {#if conflicts.length}
    <section aria-labelledby="pend-conf">
      <h3 id="pend-conf">{t("pending.notApplied", { n: conflicts.length })}</h3>
      <ul class="plain pending-list">
        {#each conflicts as item (item.id)}<li><span class="pending-text"><TriangleAlert size={14} aria-hidden="true" /> {item.text}</span></li>{/each}
      </ul>
      <button type="button" class="link" onclick={() => { ui.pendingOpen = false; void app.show("conflicts"); }}>{t("pending.openConflicts")}</button>
    </section>
  {/if}

  <div class="sheet-actions">
    <button type="button" onclick={() => (ui.pendingOpen = false)}>{t("common.close")}</button>
    <button type="button" class="primary" disabled={edits.sending || unsent.length === 0 || unsent.every((i) => discarded[i.id])} onclick={() => edits.send()}>
      {edits.sending ? t("pending.sending") : t("toolbar.send")}
    </button>
  </div>
</Sheet>
