<script lang="ts">
  // B14: "Team: HRS ▾" next to the title in the inspector header. A menu button (ARIA menu button pattern):
  // Enter / Space / Down open it, Up / Down / Home / End move, Enter chooses, Esc closes and returns to the button.
  // A team the user may not pick stays in the list, disabled, with the reason as text (aria-disabled items remain
  // reachable, so a screen reader announces why). The core decides in the end; this only mirrors its rule.
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import Check from "@lucide/svelte/icons/check";
  import Clock from "@lucide/svelte/icons/clock";
  import Hourglass from "@lucide/svelte/icons/hourglass";
  import TriangleAlert from "@lucide/svelte/icons/triangle-alert";
  import Users from "@lucide/svelte/icons/users";
  import { browse } from "../lib/browse.svelte";
  import { edits } from "../lib/edit.svelte";
  import { msg, t } from "../lib/i18n/index.svelte";
  import { choiceFor, type RecordTeamInfo } from "../lib/record-team";
  import { teamReasonText } from "../lib/team-text";
  import { teams } from "../lib/teams.svelte";
  import TeamBadge from "./TeamBadge.svelte";

  let { info, name }: { info: RecordTeamInfo; name: string } = $props();

  let open = $state(false);
  let menu = $state<HTMLUListElement>();
  let button = $state<HTMLButtonElement>();
  let busy = $state(false);

  const isProject = $derived(info.entity_type === "project");
  /** Every choice of the menu: the teams in the operator's order, then "no team". */
  const choices = $derived([
    ...teams.all.map((team) => ({ key: team.key as string | null, label: team.label, choice: choiceFor(info, team.key) })),
    { key: null as string | null, label: isProject ? t("team.releaseOwn") : t("team.release"), choice: choiceFor(info, null) },
  ]);
  const fromName = $derived(
    info.inherited_from
      ? (browse.detail?.links.find((l) => l.id === info.inherited_from)?.acronym ?? info.inherited_from)
      : null,
  );
  const mark = $derived(info.pending && info.pending.state !== "conflict" ? info.pending : null);
  const stateText = $derived(
    mark ? (mark.state === "queued" ? t("cell.queued") : mark.state === "held" ? t("cell.held") : t("cell.sent")) : info.peer?.applied ? t("cell.peer", { author: info.peer.applied.author, when: "" }).trim() : "",
  );
  const summary = $derived(
    [
      info.team_label ?? t("team.none"),
      info.inherited ? (fromName ? t("team.inheritedFrom", { proposal: fromName }) : t("team.inheritedSr")) : "",
      stateText,
    ]
      .filter(Boolean)
      .join(", "),
  );

  const items = () => [...(menu?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? [])];

  function show(at: "first" | "last" | "checked" = "checked") {
    open = true;
    queueMicrotask(() => {
      const list = items();
      const target = at === "first" ? list[0] : at === "last" ? list.at(-1) : (list.find((el) => el.getAttribute("aria-checked") === "true") ?? list[0]);
      target?.focus();
    });
  }
  function close(focusButton = true) {
    open = false;
    if (focusButton) button?.focus();
  }

  $effect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (!menu?.contains(e.target as Node) && !button?.contains(e.target as Node)) open = false;
    };
    window.addEventListener("mousedown", away);
    return () => window.removeEventListener("mousedown", away);
  });

  function onButtonKey(e: KeyboardEvent) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      show(e.key === "ArrowDown" ? "first" : "last");
    }
  }

  function onMenuKey(e: KeyboardEvent) {
    const list = items();
    const at = list.indexOf(document.activeElement as HTMLElement);
    if (e.key === "ArrowDown") list[(at + 1) % list.length]?.focus();
    else if (e.key === "ArrowUp") list[(at - 1 + list.length) % list.length]?.focus();
    else if (e.key === "Home") list[0]?.focus();
    else if (e.key === "End") list.at(-1)?.focus();
    else if (e.key === "Escape") close();
    else if (e.key === "Tab") close(false);
    else return;
    e.preventDefault();
    // the inspector closes on Esc and traps Tab; the menu has dealt with the key
    e.stopPropagation();
  }

  async function choose(key: string | null, label: string, allowed: boolean) {
    if (!allowed || busy) return;
    close();
    busy = true;
    const result = await edits.assignTeam([info.id], key);
    busy = false;
    if (typeof result === "string") {
      edits.notice = { kind: "error", text: result };
    } else if (result.refused.length) {
      edits.notice = { kind: "error", text: result.refused[0].reason };
    } else if (result.queued + result.replaced > 0) {
      edits.notice = key
        ? msg("info", "team.queuedOne", { record: name, team: label })
        : msg("info", "team.releasedOne", { record: name });
    }
  }
</script>

<div class="team-picker">
  <button
    type="button"
    class="team-trigger"
    bind:this={button}
    aria-haspopup="menu"
    aria-expanded={open}
    aria-controls="team-menu"
    aria-label="{t("team.label")}: {summary}"
    title={info.inherited ? t("team.inheritedTip") : undefined}
    disabled={busy}
    onclick={() => (open ? close(false) : show())}
    onkeydown={onButtonKey}
  >
    <span class="team-trigger-label">{t("team.label")}:</span>
    {#if mark}{#if mark.state === "held"}<Hourglass size={12} aria-hidden="true" />{:else}<Clock size={12} aria-hidden="true" />{/if}
    {:else if info.peer?.applied}{#if info.peer.held.length}<TriangleAlert size={12} aria-hidden="true" />{:else}<Users size={12} aria-hidden="true" />{/if}{/if}
    {#if info.team_key}<TeamBadge teamKey={info.team_key} inherited={info.inherited} />{:else}<span class="team-none">{t("team.none")}</span>{/if}
    <ChevronDown size={14} aria-hidden="true" />
  </button>

  {#if open}
    <ul id="team-menu" class="team-menu" role="menu" aria-label={t("team.menuAria")} bind:this={menu} onkeydown={onMenuKey} tabindex="-1">
      {#each choices as c (c.key ?? "__none")}
        {@const allowed = c.choice.status === "allowed"}
        {@const current = c.choice.status === "current" && c.key !== null}
        {@const disabled = !allowed && !current}
        {@const reason = c.choice.status === "refused" ? c.choice.reason : { code: "noRelease" as const }}
        {#if c.key === null}<li role="separator" aria-hidden="true"></li>{/if}
        <li role="none">
          <button
            type="button"
            role={c.key === null ? "menuitem" : "menuitemradio"}
            aria-checked={c.key === null ? undefined : current}
            aria-disabled={disabled ? "true" : undefined}
            class="team-item"
            class:refused={disabled}
            tabindex="-1"
            onclick={() => choose(c.key, c.label, allowed)}
          >
            <span class="team-item-main">
              <span class="team-check" aria-hidden="true">{#if current}<Check size={14} />{/if}</span>
              {#if c.key !== null}<TeamBadge teamKey={c.key} />{:else}{c.label}{/if}
            </span>
            {#if disabled}<span class="team-reason">{teamReasonText(reason, info.reason ?? "")}</span>{/if}
            {#if c.key !== null && current && info.inherited}<span class="team-reason">{fromName ? t("team.inheritedFrom", { proposal: fromName }) : t("team.inheritedSr")}</span>{/if}
          </button>
        </li>
      {/each}
    </ul>
  {/if}
</div>
