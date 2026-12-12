<script lang="ts">
  // Record detail as a right pane (brief section 4/6; HIG split-views.md > Desktop (macOS): panes can
  // be hidden, several ways to restore, thin divider). Below 68.75 rem (1100 px) it is a modal sheet over the content
  // (sheets.md > Desktop). The pane slides in over --dur-base with --ease-sheet (the one motion).
  import Info from "@lucide/svelte/icons/info";
  import X from "@lucide/svelte/icons/x";
  import { app } from "../lib/app-state.svelte";
  import { browse } from "../lib/browse.svelte";
  import { edits } from "../lib/edit.svelte";
  import { tick } from "svelte";
  import CopyButton from "./CopyButton.svelte";
  import FieldEditor from "./FieldEditor.svelte";
  import TeamPicker from "./TeamPicker.svelte";
  import { brussels, cellText } from "../lib/format";
  import { columnLabel, t, tOptional } from "../lib/i18n/index.svelte";
  import { TEAM_COLUMN, TEAM_INHERITED_COLUMN } from "../lib/record-team";
  import { groupFields } from "../lib/teams";
  import { teams } from "../lib/teams.svelte";
  import { INSPECTOR_MIN, ui } from "../lib/ui.svelte";

  const relation = (key: string) => tOptional(`relation.${key}`) ?? key;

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
    // the team has its own picker in the header; its published key, label and flag are not shown as plain facts
    (detail?.fields ?? []).filter((f) => !["acronym", "title", TEAM_COLUMN, "assigned_team_label", TEAM_INHERITED_COLUMN].includes(f.key)),
  );

  // B9 / B9a: my team(s), my personal fields, the shared fields, then one collapsed read-only section per
  // other team and per other creator of personal fields. "My fields" follows "My team": the team's fields are
  // the shared daily work, personal ones are a side notebook; both are "mine", so they sit together at the top.
  const groups = $derived(
    groupFields(edits.state && edits.stateFor === browse.selectedId ? edits.state.fields : [], teams.mineKeys, teams.all),
  );
  const hasTeamFields = $derived(groups.mine.length > 0 || groups.others.length > 0 || groups.personal.length > 0);

  // B14: the team of the record and what the user may do with it (absent in an older core: no picker)
  const teamInfo = $derived(edits.state && edits.stateFor === browse.selectedId && edits.state.team ? edits.state.team : null);

  let panel: HTMLElement;

  // ---- width of the docked inspector (drag, arrow keys, double-click) ----
  const rootPx = () => parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  const rtl = () => getComputedStyle(panel).direction === "rtl";
  function startResize(e: PointerEvent) {
    if (e.button !== 0) return;
    e.preventDefault();
    const handle = e.currentTarget as HTMLElement;
    handle.setPointerCapture?.(e.pointerId);
    handle.focus();
    ui.resizingInspector = true;
    const root = rootPx();
    const move = (ev: PointerEvent) => {
      const rect = panel.getBoundingClientRect();
      // the pane grows when its left edge moves left (right edge fixed to the window)
      ui.setInspectorWidth((rtl() ? ev.clientX - rect.left : rect.right - ev.clientX) / root, false);
    };
    const stop = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", stop);
      handle.removeEventListener("pointercancel", stop);
      ui.resizingInspector = false;
      ui.setInspectorWidth(ui.inspectorRem);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
  }
  function onResizeKey(e: KeyboardEvent) {
    const step = e.shiftKey ? 4 : 1;
    // Left moves the separator left, which widens the pane (mirrored in a right-to-left layout)
    const grow = rtl() ? "ArrowRight" : "ArrowLeft";
    const shrink = rtl() ? "ArrowLeft" : "ArrowRight";
    if (e.key === grow) ui.setInspectorWidth(ui.inspectorRem + step);
    else if (e.key === shrink) ui.setInspectorWidth(ui.inspectorRem - step);
    else if (e.key === "Home") ui.setInspectorWidth(null);
    else if (e.key === "End") ui.setInspectorWidth(ui.inspectorMax);
    else return;
    e.preventDefault();
    e.stopPropagation();
  }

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
      const field =
        panel?.querySelector<HTMLElement>('.uf[data-key="pi"] input, .uf[data-key="pi"] select') ??
        panel?.querySelector<HTMLElement>(".uf input, .uf select");
      if (!field) return;
      wantFocus = false;
      field.focus();
    });
  });
  // sheet mode (below 68.75 rem, ui.sheetMode): the inspector is modal. The sidebar and the content are inert
  // (no focus, no clicks, hidden from screen readers), focus moves into the pane, Tab wraps inside it, Esc and
  // the scrim close it, and focus returns to the table (the selected row is its active descendant).
  const modal = $derived(open && ui.sheetMode);
  let wasModal = false;
  $effect(() => {
    if (!modal) {
      if (wasModal) {
        wasModal = false;
        // the cleanup below has already removed `inert`; focus the grid afterwards
        queueMicrotask(() => document.querySelector<HTMLElement>(".grid-scroll")?.focus({ preventScroll: true }));
      }
      return;
    }
    wasModal = true;
    const behind = [...document.querySelectorAll<HTMLElement>(".sidebar, .content")];
    for (const el of behind) el.setAttribute("inert", "");
    panel?.focus();
    return () => {
      for (const el of behind) el.removeAttribute("inert");
    };
  });

  function close() {
    ui.inspectorOpen = false;
    // not modal: the table keeps or takes the focus right away
    if (!ui.sheetMode) document.querySelector<HTMLElement>(".grid-scroll")?.focus();
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.stopPropagation();
      close();
    } else if (e.key === "Tab" && modal) {
      const items = [...panel.querySelectorAll<HTMLElement>("button, input, select, textarea, summary, [tabindex]:not([tabindex='-1'])")].filter(
        (el) => !el.hasAttribute("disabled") && el.offsetParent !== null,
      );
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || active === panel)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      }
    }
  }

  function money(v: number | string | null) {
    return cellText({ kind: "money" }, v) ?? "–";
  }
</script>

{#if modal}
  <!-- a click on the dimmed content closes the sheet; the keyboard has Esc and the close button -->
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="scrim" aria-hidden="true" onclick={close}></div>
{/if}
<!-- a div, not <aside>: `dialog` is not an allowed role for <aside>; the docked pane keeps the complementary landmark -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div
  class="inspector"
  class:open
  aria-label={t("inspector.aria")}
  role={modal ? "dialog" : "complementary"}
  aria-modal={modal ? "true" : undefined}
  inert={!open}
  tabindex="-1"
  bind:this={panel}
  onkeydown={onKeydown}
>
  {#if open && !modal}
    <!-- a focusable separator is a widget (ARIA window splitter pattern); Svelte only knows it as static -->
    <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
    <div
      class="inspector-resize"
      role="separator"
      aria-orientation="vertical"
      tabindex="0"
      aria-label={t("inspector.resize")}
      title={t("inspector.resizeTip")}
      aria-valuenow={Math.round(ui.inspectorRem * rootPx())}
      aria-valuemin={Math.round(INSPECTOR_MIN * rootPx())}
      aria-valuemax={Math.round(ui.inspectorMax * rootPx())}
      onpointerdown={startResize}
      onkeydown={onResizeKey}
      ondblclick={() => ui.setInspectorWidth(null)}
    ></div>
  {/if}
  <div class="inspector-inner">
    <div class="inspector-head">
      <button type="button" class="icon-btn" aria-label={t("inspector.close")} onclick={close}>
        <X size={16} aria-hidden="true" />
      </button>
    </div>

    {#if browse.detailError}
      <p class="status status-error" role="alert"><strong>{t("status.error")}</strong> {browse.detailError}</p>
    {:else if !detail}
      <p class="muted">{browse.selectedId ? t("common.loading") : t("inspector.select")}</p>
    {:else}
      <div class="inspector-titlerow">
        <h2 class="inspector-title">{header?.acronym ?? t("inspector.noAcronym")}</h2>
        {#if teamInfo}<TeamPicker info={teamInfo} name={header?.acronym ?? detail.id} />{/if}
      </div>
      <p class="muted">{detail.entity === "projects" ? t("inspector.project") : t("inspector.proposal")} · {header?.number ?? ""}</p>
      <p class="inspector-subtitle">{header?.title ?? ""}</p>

      {#if detail.merged_into}
        <p class="notice">
          <Info size={16} aria-hidden="true" />
          <span><strong>{t("inspector.merged")}</strong> {t("inspector.mergedText")}</span>
        </p>
      {/if}

      <section aria-labelledby="i-details">
        <h3 id="i-details">{t("inspector.details")}</h3>
        <dl>
          {#each fields as field (field.key)}
            {@const col = columns.find((c) => c.key === field.key)}
            {@const text = col ? cellText(col, field.value) : (field.value as string | null)}
            <dt>{columnLabel(field.key, field.label)}</dt>
            <dd class:num={col?.kind === "money" || col?.kind === "int" || col?.kind === "year"}>
              {#if text === null}<span class="muted">{t("common.blank")}</span>{:else}{text}{/if}
              <CopyButton field={columnLabel(field.key, field.label)} text={text ?? ""} />
            </dd>
          {/each}
        </dl>
      </section>

      <section aria-labelledby="i-user">
        <h3 id="i-user">{t("inspector.userFields")}</h3>
        {#if edits.state && edits.stateFor === browse.selectedId && edits.state.fields.length}
          {#each groups.mine as group (group.team_key)}
            <div class="team-group" role="group" aria-labelledby="tg-{group.team_key}">
              <h4 id="tg-{group.team_key}">{t("teams.myTeam", { team: group.label })}{#if teams.pendingJoin === group.team_key} <span class="uf-state small">· {t("teams.pendingJoin")}</span>{/if}</h4>
              {#each group.items as f (f.field.id)}<FieldEditor field={f} />{/each}
            </div>
          {/each}
          {#if groups.personal.length}
            <div class="team-group" role="group" aria-labelledby="tg-personal">
              <h4 id="tg-personal">{t("teams.myFields")}</h4>
              <p class="small muted team-hint">{t("teams.myFieldsHint")}</p>
              {#each groups.personal as f (f.field.id)}<FieldEditor field={f} />{/each}
            </div>
          {/if}
          {#if groups.shared.length}
            <div class="team-group" role="group" aria-labelledby="tg-shared">
              {#if hasTeamFields}<h4 id="tg-shared">{t("teams.shared")}</h4>{/if}
              {#each groups.shared as f (f.field.id)}<FieldEditor field={f} />{/each}
            </div>
          {/if}
          {#if groups.others.length}
            {#each groups.others as group (group.team_key)}
              <details class="team-others">
                <summary>{t("teams.otherTeam", { team: group.label })} <span class="muted small">· {t("teams.readOnlyShort")}</span></summary>
                {#each group.items as f (f.field.id)}<FieldEditor field={f} />{/each}
              </details>
            {/each}
          {/if}
          {#each groups.othersPersonal as group (group.owner)}
            <details class="team-others">
              <summary>{t("teams.otherPersonal", { name: group.label })} <span class="muted small">· {t("teams.readOnlyShort")}</span></summary>
              {#each group.items as f (f.field.id)}<FieldEditor field={f} />{/each}
            </details>
          {/each}
        {:else if edits.state && edits.stateFor === browse.selectedId}
          <p class="muted">{t("inspector.noUserFields")}</p>
        {:else}
          <p class="muted">{t("common.loading")}</p>
        {/if}
        <button type="button" class="link small" onclick={() => (ui.addFieldOpen = true)}>{t("inspector.addField")}</button>
      </section>

      <section aria-labelledby="i-partners">
        <h3 id="i-partners">{t("inspector.partners", { n: detail.partners.length })}</h3>
        {#if detail.partners.length}
          <ul class="plain">
            {#each detail.partners as p, i (i)}
              <li>
                <strong>{p.name ?? t("inspector.unnamed")}</strong>{#if p.own} <span class="tag">{t("inspector.ownOrg")}</span>{/if}
                <div class="muted small">
                  {[p.role, p.country, p.pic].filter(Boolean).join(" · ")}
                  {#if p.total_cost !== null} · {t("inspector.cost", { value: money(p.total_cost) })}{/if}
                  {#if p.requested_ec !== null} · {t("inspector.ec", { value: money(p.requested_ec) })}{/if}
                </div>
              </li>
            {/each}
          </ul>
        {:else}
          <p class="muted">{t("inspector.noPartners")}</p>
        {/if}
      </section>

      <section aria-labelledby="i-links">
        <h3 id="i-links">{t("inspector.links")}</h3>
        {#if detail.links.length}
          <ul class="plain">
            {#each detail.links as l (l.relation + l.id)}
              <li>
                <span class="muted small">{relation(l.relation)}</span><br />
                <button type="button" class="link" onclick={() => app.openRecord(l.entity, l.id, l.acronym)}>
                  {l.acronym ?? l.id}
                </button>
                {#if l.title}<span class="muted small"> {l.title}</span>{/if}
              </li>
            {/each}
          </ul>
        {:else}
          <p class="muted">{t("inspector.noLinks")}</p>
        {/if}
      </section>

      <section aria-labelledby="i-history">
        <h3 id="i-history">{t("inspector.history")}</h3>
        {#if detail.history.length}
          <ul class="plain">
            {#each detail.history as h, i (i)}
              <li>
                <span class="muted small">{brussels(h.at)}{h.by ? ` · ${h.by}` : ""}</span><br />
                {#if h.kind === "edit"}
                  {t("inspector.historyEdit", { field: h.field ?? "", old: h.old ?? t("common.blank"), new: h.new ?? t("common.blank") })}
                {:else}
                  {h.detail}
                {/if}
              </li>
            {/each}
          </ul>
        {:else}
          <p class="muted">{t("inspector.noHistory")}</p>
        {/if}
      </section>

      <section aria-labelledby="i-acr">
        <h3 id="i-acr">{t("inspector.acronyms")}</h3>
        {#if detail.acronyms.length}
          <ul class="plain">
            {#each detail.acronyms as a (a.acronym)}
              <li>{a.acronym} <span class="muted small">· {t("inspector.acronymRange", { from: brussels(a.first_seen_at), to: brussels(a.last_seen_at) })}</span></li>
            {/each}
          </ul>
        {:else}
          <p class="muted">{t("inspector.noAcronyms")}</p>
        {/if}
      </section>
    {/if}
  </div>
</div>
