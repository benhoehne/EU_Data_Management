// Contract v1.8 (B14): the team of a proposal or project. Types of the IPC answers (the two
// commands live in `api.ts`, the only place that calls `invoke`) and the pure helpers behind the
// Team column badge, the inspector picker, the bulk sheet and the sidebar views. No state here.
import type { Entity, EntityType, MarkState, Team } from "./types";

export interface PeerTeam {
  /** The team a peer assigned (`null` = the peer released the record). */
  team_key: string | null;
  author: string;
  at: string;
}

export interface PeerTeamMark {
  applied: PeerTeam | null;
  held: PeerTeam[];
}

export interface PendingTeamMark {
  entry_id: string;
  state: MarkState;
  /** The team the user asked for (`null` = release). */
  team_key: string | null;
}

/** `edit_state.team` and `record_team_info`: the team of a record and what the user may do. */
export interface RecordTeamInfo {
  id: string;
  entity_type: EntityType;
  /** The predicted effective team (snapshot + the user's own pending assignments); `null` = unassigned. */
  team_key: string | null;
  team_label: string | null;
  /** A project that takes the team of its linked proposal (show greyed). */
  inherited: boolean;
  inherited_from: string | null;
  /** The record's own team incl. pending; for a project `null` means "inherits". */
  own_team_key: string | null;
  pending: PendingTeamMark | null;
  peer: PeerTeamMark | null;
  may_change: boolean;
  reason: string | null;
  /** Unassigned: only the user's own team can be chosen. */
  claim_only: boolean;
  /** Team keys the user may pick now. */
  allowed_teams: string[];
  can_release: boolean;
}

export interface TeamRefusal {
  entity_id: string;
  reason: string;
}

export interface AssignOutcome {
  queued: number;
  replaced: number;
  reverted: number;
  unchanged: number;
  /** Rows the user may not change (skipped, nothing queued for them). */
  refused: TeamRefusal[];
}

/** Row marks of the list: the user's own pending assignment / a peer's unpublished one. */
export interface TeamListMark extends PendingTeamMark {
  row: string;
}
export interface TeamListPeerMark extends PeerTeamMark {
  row: string;
}

/** Column keys of the team (core): the key (visible by default), its label and the inherited flag (hidden). */
export const TEAM_COLUMN = "assigned_team";
export const TEAM_INHERITED_COLUMN = "assigned_team_inherited";
/** The facet value of a record without a team (the core's "blank"). */
export const UNASSIGNED = "(blank)";

// ---- badge colour ----
/** Size of the fixed palette (tokens `--team-1` ... `--team-6` in tokens.css). */
export const TEAM_COLORS = 6;

/**
 * The palette slot (1..6) of a team: its position in the teams list (the operator's order, the same for
 * everybody) modulo the palette; 0 = unknown team (neutral). Deterministic: a team keeps its colour.
 */
export function teamColor(key: string | null | undefined, teams: readonly Pick<Team, "key">[]): number {
  if (!key) return 0;
  const at = teams.findIndex((t) => t.key === key);
  return at < 0 ? 0 : (at % TEAM_COLORS) + 1;
}

/** The label of a team key (the key itself when the list does not know it). */
export function teamLabelOf(key: string, teams: readonly Team[]): string {
  return teams.find((t) => t.key === key)?.label ?? key;
}

// ---- what the user may do (picker and bulk preview) ----
/** Why a team cannot be chosen; the text is `teamReasonText` (the core's English `reason` is only the fallback). */
export type TeamReason =
  | { code: "join" }
  | { code: "members"; team: string }
  | { code: "claimOwn" }
  | { code: "noRelease" };

export type ChoiceStatus = "current" | "allowed" | "refused";

export interface Choice {
  status: ChoiceStatus;
  reason: TeamReason | null;
}

/** Does the record carry a team of its own (a project that only inherits one does not)? */
export function hasOwnTeam(info: RecordTeamInfo): boolean {
  return info.entity_type === "project" ? info.own_team_key !== null : info.team_key !== null;
}

/** Why the user may not change a record at all (`may_change` false), from the data, not from the English text. */
function whyNot(info: RecordTeamInfo): TeamReason {
  return info.team_key ? { code: "members", team: info.team_label ?? info.team_key } : { code: "join" };
}

/**
 * What choosing `target` (a team key, `null` = release) does for one record: it already is so (`current`),
 * is allowed, or is refused with the reason. Mirrors the core's rule (claim an unassigned record for your own
 * team; a member may reassign or release); the core decides in the end and the bulk result says what it refused.
 */
export function choiceFor(info: RecordTeamInfo, target: string | null): Choice {
  if (target === null) {
    if (!info.may_change) return { status: "refused", reason: whyNot(info) };
    if (!hasOwnTeam(info)) return { status: "current", reason: null };
    return info.can_release ? { status: "allowed", reason: null } : { status: "refused", reason: { code: "noRelease" } };
  }
  if (info.team_key === target && (info.entity_type === "proposal" || info.own_team_key === target)) {
    return { status: "current", reason: null };
  }
  if (info.allowed_teams.includes(target)) return { status: "allowed", reason: null };
  if (info.team_key === target) return { status: "current", reason: null }; // inherited: already what the user sees
  return { status: "refused", reason: info.may_change ? { code: "claimOwn" } : whyNot(info) };
}

export interface BulkPreview {
  /** Records the core would change. */
  assign: string[];
  /** Records that already are so. */
  same: string[];
  refused: { id: string; reason: TeamReason }[];
}

/** The preview of a bulk assignment from the records' `record_team_info`. */
export function bulkPreview(infos: readonly RecordTeamInfo[], target: string | null): BulkPreview {
  const out: BulkPreview = { assign: [], same: [], refused: [] };
  for (const info of infos) {
    const choice = choiceFor(info, target);
    if (choice.status === "allowed") out.assign.push(info.id);
    else if (choice.status === "current") out.same.push(info.id);
    else out.refused.push({ id: info.id, reason: choice.reason ?? { code: "claimOwn" } });
  }
  return out;
}

export interface OutcomeSummary {
  /** Assignments queued or replaced. */
  changed: number;
  /** Earlier unsent changes taken back (the record is back at its published team). */
  reverted: number;
  /** Rows that already were so. */
  unchanged: number;
  refused: number;
}

export function summarizeOutcome(outcome: AssignOutcome): OutcomeSummary {
  return {
    changed: outcome.queued + outcome.replaced,
    reverted: outcome.reverted,
    unchanged: outcome.unchanged,
    refused: outcome.refused.length,
  };
}

/** The reason of a refused row: the one derived from the info we had before, else `null` (the UI shows the core's text). */
export function refusalReason(infos: readonly RecordTeamInfo[], entityId: string, target: string | null): TeamReason | null {
  const info = infos.find((i) => i.id === entityId);
  if (!info) return null;
  const choice = choiceFor(info, target);
  return choice.status === "refused" ? choice.reason : null;
}

// ---- sidebar views: filter presets on the team column ----
export type TeamPreset = "mine" | "unassigned";

/** The values of the team filter a sidebar view (preset) stands for (`null` = "My team" without a team: not available). */
export function teamViewValues(preset: TeamPreset, mineKeys: readonly string[]): string[] | null {
  if (preset === "unassigned") return [UNASSIGNED];
  return mineKeys.length ? [...mineKeys] : null;
}

/** Which view the current filters on the team column amount to, if any. */
export function activeTeamView(multi: Record<string, string[]>, mineKeys: readonly string[]): TeamPreset | null {
  const values = multi[TEAM_COLUMN] ?? [];
  if (!values.length) return null;
  const same = (a: readonly string[], b: readonly string[]) => a.length === b.length && a.every((v) => b.includes(v));
  if (same(values, [UNASSIGNED])) return "unassigned";
  if (mineKeys.length && same(values, mineKeys)) return "mine";
  return null;
}
