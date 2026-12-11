<script lang="ts">
  // Record detail as a right pane (brief section 4/6; HIG split-views.md > Desktop (macOS): panes can
  // be hidden, several ways to restore, thin divider). Below 900 px it is a sheet over the content
  // (sheets.md > Desktop). The pane slides in over --dur-base with --ease-sheet (the one motion).
  import Info from "@lucide/svelte/icons/info";
  import X from "@lucide/svelte/icons/x";
  import { app } from "../lib/app-state.svelte";
  import { browse } from "../lib/browse.svelte";
  import { edits } from "../lib/edit.svelte";
  import { tick } from "svelte";
  import FieldEditor from "./FieldEditor.svelte";
  import { brussels, cellText } from "../lib/format";
  import { ui } from "../lib/ui.svelte";

  const RELATION: Record<string, string> = {
    project: "Linked project",
    proposal: "Linked proposal",
    resubmission: "Resubmission",
    merged_from: "Merged into this record",
    merged_into: "Merged into",
  };

  const detail = $derived(browse.detail);
  const open = $derived(ui.inspectorOpen);
  const columns = $derived(browse.meta?.columns ?? []);
  const header = $derived(
    detail
      ? {
          acronym: detail.fields.find((f) => f.key === "acronym")?.value as string | null,
          title: detail.fields.find((f) => f.key === "title")?.value as string | null,
          number: detail.fields.find((f) => f.key === "source_number")?.value as string | null,
        }
      : null,
  );
  const fields = $derived(
    (detail?.fields ?? []).filter((f) => !["acronym", "title"].includes(f.key)),
  );

  let panel: HTMLElement;

  // the record as an editing form follows the selection
  $effect(() => {
    void edits.loadState(browse.selectedId);
  });

  // Enter in the table / "Edit Value": focus the first field (PI) as soon as the form is there
  let wantFocus = $state(false);
  $effect(() => {
    void ui.editRequest;
    if (ui.editRequest > 0) wantFocus = true;
  });
  $effect(() => {
    // the form exists once the record's detail and its editing state are both there
    if (!wantFocus || !ui.inspectorOpen || !browse.detail || browse.detail.id !== browse.selectedId) return;
    if (!edits.state || edits.stateFor !== browse.selectedId) return;
    void tick().then(() => {
      const field = panel?.querySelector<HTMLElement>(".uf input, .uf select");
      if (!field) return;
      wantFocus = false;
      field.focus();
    });
  });
  // sheet mode: move focus into the pane when it opens
  $effect(() => {
    if (open && window.matchMedia?.("(max-width: 900px)").matches) panel?.focus();
  });

  function money(v: number | string | null) {
    return cellText({ kind: "money" }, v) ?? "–";
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<aside
  class="inspector"
  class:open
  aria-label="Inspector"
  inert={!open}
  tabindex="-1"
  bind:this={panel}
  onkeydown={(e) => {
    if (e.key === "Escape") {
      ui.inspectorOpen = false;
      document.querySelector<HTMLElement>(".grid-scroll")?.focus();
    }
  }}
>
  <div class="inspector-inner">
    <div class="inspector-head">
      <button type="button" class="icon-btn" aria-label="Close inspector" onclick={() => (ui.inspectorOpen = false)}>
        <X size={16} aria-hidden="true" />
      </button>
    </div>

    {#if browse.detailError}
      <p class="status status-error" role="alert"><strong>Error:</strong> {browse.detailError}</p>
    {:else if !detail}
      <p class="muted">{browse.selectedId ? "Loading…" : "Select a row to see its details."}</p>
    {:else}
      <h2 class="inspector-title">{header?.acronym ?? "(no acronym)"}</h2>
      <p class="muted">{detail.entity === "projects" ? "Project" : "Proposal"} · {header?.number ?? ""}</p>
      <p class="inspector-subtitle">{header?.title ?? ""}</p>

      {#if detail.merged_into}
        <p class="notice">
          <Info size={16} aria-hidden="true" />
          <span><strong>Merged:</strong> this record was merged into another one and is hidden from the list.</span>
        </p>
      {/if}

      <section aria-labelledby="i-details">
        <h3 id="i-details">Details</h3>
        <dl>
          {#each fields as field (field.key)}
            {@const col = columns.find((c) => c.key === field.key)}
            {@const t = col ? cellText(col, field.value) : (field.value as string | null)}
            <dt>{field.label}</dt>
            <dd class:num={col?.kind === "money" || col?.kind === "int"}>
              {#if t === null}<span class="muted">(blank)</span>{:else}{t}{/if}
            </dd>
          {/each}
        </dl>
      </section>

      <section aria-labelledby="i-user">
        <h3 id="i-user">User fields</h3>
        {#if edits.state && edits.stateFor === browse.selectedId && edits.state.fields.length}
          {#each edits.state.fields as f (f.field.id)}
            <FieldEditor field={f} />
          {/each}
        {:else if edits.state && edits.stateFor === browse.selectedId}
          <p class="muted">No user fields defined.</p>
        {:else}
          <p class="muted">Loading…</p>
        {/if}
        <button type="button" class="link small" onclick={() => (ui.addFieldOpen = true)}>Add field…</button>
      </section>

      <section aria-labelledby="i-partners">
        <h3 id="i-partners">Partners ({detail.partners.length})</h3>
        {#if detail.partners.length}
          <ul class="plain">
            {#each detail.partners as p, i (i)}
              <li>
                <strong>{p.name ?? "(unnamed)"}</strong>{#if p.own} <span class="tag">our organisation</span>{/if}
                <div class="muted small">
                  {[p.role, p.country, p.pic].filter(Boolean).join(" · ")}
                  {#if p.total_cost !== null} · cost {money(p.total_cost)}{/if}
                  {#if p.requested_ec !== null} · EC {money(p.requested_ec)}{/if}
                </div>
              </li>
            {/each}
          </ul>
        {:else}
          <p class="muted">No partners listed.</p>
        {/if}
      </section>

      <section aria-labelledby="i-links">
        <h3 id="i-links">Linked records</h3>
        {#if detail.links.length}
          <ul class="plain">
            {#each detail.links as l (l.relation + l.id)}
              <li>
                <span class="muted small">{RELATION[l.relation] ?? l.relation}</span><br />
                <button type="button" class="link" onclick={() => app.openRecord(l.entity, l.id, l.acronym)}>
                  {l.acronym ?? l.id}
                </button>
                {#if l.title}<span class="muted small"> {l.title}</span>{/if}
              </li>
            {/each}
          </ul>
        {:else}
          <p class="muted">No linked records.</p>
        {/if}
      </section>

      <section aria-labelledby="i-history">
        <h3 id="i-history">Version history</h3>
        {#if detail.history.length}
          <ul class="plain">
            {#each detail.history as h, i (i)}
              <li>
                <span class="muted small">{brussels(h.at)}{h.by ? ` · ${h.by}` : ""}</span><br />
                {#if h.kind === "edit"}
                  {h.field}: {h.old ?? "(blank)"} → {h.new ?? "(blank)"}
                {:else}
                  {h.detail}
                {/if}
              </li>
            {/each}
          </ul>
        {:else}
          <p class="muted">No recorded changes. Portal versions are shown above (Version, First imported, Changed).</p>
        {/if}
      </section>

      <section aria-labelledby="i-acr">
        <h3 id="i-acr">Acronym history</h3>
        {#if detail.acronyms.length}
          <ul class="plain">
            {#each detail.acronyms as a (a.acronym)}
              <li>{a.acronym} <span class="muted small">· {brussels(a.first_seen_at)} to {brussels(a.last_seen_at)}</span></li>
            {/each}
          </ul>
        {:else}
          <p class="muted">No earlier acronyms.</p>
        {/if}
      </section>
    {/if}
  </div>
</aside>
