// The only place that calls Tauri's invoke. Components import `api`, so tests mock the IPC
// layer (`mockIPC` from @tauri-apps/api/mocks) and never touch a real backend.
import { invoke } from "@tauri-apps/api/core";
import type { AssignOutcome, RecordTeamInfo } from "./record-team";
import type {
  BulkOutcome,
  CandidateGroupEntry,
  ConflictAction,
  ConflictView,
  Counts,
  EditOutcome,
  EditState,
  FieldDef,
  FieldType,
  MatchKind,
  MergeView,
  Overlap,
  PeerStatus,
  PendingSummary,
  PiSuggestion,
  QueryAnswer,
  Resolution,
  SendOutcome,
  Entity,
  ExportOutcome,
  FolderCheck,
  InstallStarted,
  LoadedSnapshot,
  ManifestPeek,
  QueryRequest,
  RecordDetail,
  SettingsView,
  SnapshotInfo,
  Team,
  TeamState,
  TeamView,
  UpdateCheck,
  UpdateOffer,
  ViewMeta,
  WrittenChangeset,
} from "./types";

export const api = {
  getSettings: () => invoke<SettingsView>("get_settings"),
  pickFolder: () => invoke<string | null>("pick_folder"),
  /** B12: native save / open dialogs for the saved-filters file (null = cancelled). */
  saveJsonFile: (suggestedName: string, content: string) => invoke<string | null>("save_json_file", { suggestedName, content }),
  openJsonFile: () => invoke<string | null>("open_json_file"),
  checkFolder: (path: string) => invoke<FolderCheck>("check_folder", { path }),
  createSubfolder: (path: string) => invoke<string>("create_subfolder", { path }),
  saveSettings: (sharedRoot: string | null, userName: string | null) =>
    invoke<SettingsView>("save_settings", { sharedRoot, userName }),
  saveCsvOptions: (separator: string, decimal: string) =>
    invoke<SettingsView>("save_csv_options", { separator, decimal }),
  saveLanguage: (language: string) => invoke<SettingsView>("save_language", { language }),
  setUiLanguage: (language: string) => invoke<void>("set_ui_language", { language }),
  saveAutoUpdateCheck: (enabled: boolean) => invoke<SettingsView>("save_auto_update_check", { enabled }),
  loadSnapshot: () => invoke<LoadedSnapshot>("load_snapshot"),
  snapshotInfo: () => invoke<SnapshotInfo | null>("snapshot_info"),
  peekSnapshot: () => invoke<ManifestPeek>("peek_snapshot"),
  collectionCounts: () => invoke<Counts>("collection_counts"),
  viewColumns: (entity: Entity) => invoke<ViewMeta>("view_columns", { entity }),
  runQuery: (request: QueryRequest, withFacets: boolean, piMissing = false) =>
    invoke<QueryAnswer>("run_query", { request, withFacets, piMissing }),
  getRecord: (entity: Entity, id: string) => invoke<RecordDetail>("get_record", { entity, id }),
  exportRows: (request: QueryRequest, format: "xlsx" | "csv", headers?: Record<string, string>, piMissing = false) =>
    invoke<ExportOutcome>("export_rows", { request, format, headers, piMissing }),
  // ---- B6 / B6a ----
  /** D19: rescan the other users' sent changes (read only). `force` recomputes. */
  refreshPeers: (force = false) => invoke<PeerStatus>("refresh_peers", { force }),
  pendingSummary: () => invoke<PendingSummary>("pending_summary"),
  discardPending: (ids: string[]) => invoke<number>("discard_pending", { ids }),
  dismissHeldOutcomes: () => invoke<number>("dismiss_held_outcomes"),
  sendChanges: () => invoke<SendOutcome>("send_changes"),
  editState: (entity: Entity, id: string) => invoke<EditState | null>("edit_state", { entity, id }),
  setFieldValue: (entity: Entity, id: string, fieldId: string, input: string) =>
    invoke<EditOutcome>("set_field_value", { entity, id, fieldId, input }),
  setFieldValues: (entity: Entity, ids: string[], fieldId: string, input: string) =>
    invoke<BulkOutcome>("set_field_values", { entity, ids, fieldId, input }),
  setPi: (entity: Entity, ids: string[], text: string) => invoke<BulkOutcome>("set_pi", { entity, ids, text }),
  piSuggestions: (entity: Entity, input: string) =>
    invoke<PiSuggestion[]>("pi_suggestion_list", { entity, input }),
  listConflicts: () => invoke<ConflictView[]>("list_conflicts"),
  resolveConflict: (entryId: string, action: ConflictAction) =>
    invoke<Resolution>("resolve_pending_conflict", { entryId, action }),
  undoConflictDiscard: () => invoke<string[]>("undo_conflict_discard"),
  listFields: () => invoke<FieldDef[]>("list_fields"),
  defineField: (
    entities: Entity[],
    key: string,
    label: string,
    fieldType: FieldType,
    choices: string[] | null,
    team: string | null = null,
    /** B9a: a personal field (only its creator can change it); exclusive with `team`. */
    personal = false,
  ) => invoke<string[]>("define_field", { entities, key, label, fieldType, choices, team, personal }),
  listTeams: () => invoke<TeamView[]>("list_teams"),
  myTeams: () => invoke<Team[]>("my_teams"),
  /** B14: assign records to a team (`null` = release); partial: rows the user may not change come back in `refused`. */
  assignTeam: (entity: Entity, ids: string[], teamKey: string | null) =>
    invoke<AssignOutcome>("assign_team", { entity, ids, teamKey }),
  /** B14: the team of records and what the user may do with it (picker, bulk preview). */
  recordTeamInfo: (entity: Entity, ids: string[]) => invoke<RecordTeamInfo[]>("record_team_info", { entity, ids }),
  /** B11: names for "Your name" (team members and authors of ingested changesets). */
  listKnownNames: () => invoke<string[]>("list_known_names"),
  /** B11: the user's team in the snapshot and a queued join/leave. */
  teamStatus: () => invoke<TeamState>("team_status"),
  /** B11: join a team (`null` = leave every team); queued, sent with the other changes. */
  setTeam: (teamKey: string | null) => invoke<{ outcome: string; entry_id?: string }>("set_team", { teamKey }),
  addChoices: (fieldId: string, values: string[]) => invoke<string[]>("add_choices", { fieldId, values }),
  listCandidates: () => invoke<CandidateGroupEntry[]>("list_candidates"),
  decideCandidate: (candidateId: string, decision: "accept" | "reject") =>
    invoke<string>("decide_candidate", { candidateId, decision }),
  pairOverlaps: (kind: MatchKind, leftId: string, rightId: string) =>
    invoke<Overlap[]>("pair_overlaps", { kind, leftId, rightId }),
  createManualMatch: (kind: MatchKind, leftId: string, rightId: string, note: string | null) =>
    invoke<string>("create_manual_match", { kind, leftId, rightId, note }),
  mergeHistory: (includeUndone: boolean) => invoke<MergeView[]>("merge_history", { includeUndone }),
  undoMerge: (mergeId: string) => invoke<string>("undo_merge", { mergeId }),
  openSettings: () => invoke<void>("open_settings"),
  openAbout: () => invoke<void>("open_about"),
  writeTestChangeset: (baseSnapshotSeq: number) =>
    invoke<WrittenChangeset>("write_test_changeset", { baseSnapshotSeq }),
  checkUpdate: () => invoke<UpdateCheck>("check_update"),
  installUpdate: (offer: UpdateOffer) => invoke<InstallStarted>("install_update", { offer }),
};

export type Api = typeof api;

/** Backend errors arrive as plain strings. */
export function errorText(e: unknown): string {
  return typeof e === "string" ? e : e instanceof Error ? e.message : String(e);
}
