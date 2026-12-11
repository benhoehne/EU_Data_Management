<script lang="ts">
  // The unsent changes as a list, each one can be discarded (plan B6; sheets.md). Sent changes are
  // with the operator and conflicts are resolved in the Conflicts view, so neither has a discard.
  import Clock from "@lucide/svelte/icons/clock";
  import Send from "@lucide/svelte/icons/send";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import { app } from "../lib/app-state.svelte";
  import { edits } from "../lib/edit.svelte";
  import { statusText, t } from "../lib/i18n/index.svelte";
  import { ui } from "../lib/ui.svelte";
  import Sheet from "./Sheet.svelte";

  const unsent = $derived((edits.summary?.items ?? []).filter((i) => i.state === "unsent"));
  const sent = $derived((edits.summary?.items ?? []).filter((i) => i.state === "sent"));
  const conflicts = $derived((edits.summary?.items ?? []).filter((i) => i.state === "conflict"));
</script>

<Sheet open={ui.pendingOpen} title={t("pending.title")} id="pending" onclose={() => (ui.pendingOpen = false)} wide>
  <p class="muted">{t("pending.intro")}</p>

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
            <span class="pending-text"><Clock size={14} aria-hidden="true" /> {item.text}</span>
            <button type="button" class="small" onclick={() => edits.discard([item.id])} aria-label={t("pending.discardAria", { text: item.text })}>{t("pending.discard")}</button>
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
    <button type="button" class="primary" disabled={edits.sending || unsent.length === 0} onclick={() => edits.send()}>
      {edits.sending ? t("pending.sending") : t("toolbar.send")}
    </button>
  </div>
</Sheet>
