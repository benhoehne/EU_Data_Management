// Contract v1.8 (step B14-backend): the team of a proposal or project. Types of the IPC answers
// and the two commands the UI uses (team column badge, inspector picker, bulk assign). Kept in
// its own file so the UI step can import it without touching `types.ts` / `api.ts` more than once.
import { invoke } from "@tauri-apps/api/core";
import type { Entity, EntityType, MarkState } from "./types";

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

export const recordTeamApi = {
  /** Assign records to a team (`null` = release). One queue save, one changeset file when sent. */
  assignTeam: (entity: Entity, ids: string[], teamKey: string | null) =>
    invoke<AssignOutcome>("assign_team", { entity, ids, teamKey }),
  recordTeamInfo: (entity: Entity, ids: string[]) =>
    invoke<RecordTeamInfo[]>("record_team_info", { entity, ids }),
};
