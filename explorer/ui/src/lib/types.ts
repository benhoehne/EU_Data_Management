// Shapes returned by the Tauri commands in explorer/src-tauri/src/commands.rs.
// Keep in step with the Rust structs; there is no generated binding yet.

export interface SettingsView {
  shared_root: string | null;
  user: string;
  app_version: string;
  config_dir: string;
  cache_dir: string;
  csv_separator: string;
  csv_decimal: string;
  /** `system`, `en`, `de`, `fr` or `es`. */
  language: string;
  /** B7: check for a new app version at start and daily (default true). */
  auto_update_check: boolean;
}

export interface FolderCheck {
  exists: boolean;
  has_subfolder: boolean;
  has_manifest: boolean;
}

export type SnapshotSource = { kind: "verified" } | { kind: "cached"; reason: string };

export interface LoadedSnapshot {
  seq: number;
  snapshot: string;
  published_at: string;
  counts: { proposals: number; projects: number };
  path: string;
  source: SnapshotSource;
}

export interface WrittenChangeset {
  path: string;
}

export interface UpdateOffer {
  version: string;
  source: "github" | "shared-folder" | string;
  [key: string]: unknown;
}

export interface UpdateCheck {
  offer: UpdateOffer | null;
  github_unreachable: string | null;
}

export interface InstallStarted {
  message: string;
}

export type StatusKind = "ok" | "info" | "warning" | "error";
export interface StatusMessage {
  kind: StatusKind;
  text: string;
  /** Set for our own texts: they are translated again when shown (`statusText`), so a language switch reaches them. */
  i18n?: { key: import("./i18n/en").MessageKey; params?: Record<string, string | number> };
}

// ---- B5: query, detail, export (mirror explorer-core `query::view` / `query::detail`) ----

export type Entity = "proposals" | "projects";
export type ColumnKind =
  | "text"
  | "enum"
  | "date_ms"
  | "date_iso"
  | "money"
  | "int"
  | "year"
  | "flag"
  | "number"
  | "day";
export type FilterKind = "none" | "multi" | "contains" | "range";

export interface Column {
  key: string;
  label: string;
  kind: ColumnKind;
  filter: FilterKind;
  default: boolean;
  /** B9: the team of a team field's column; absent for every other column. */
  team_key?: string;
  /** B9a (contract v1.4): the creator of a personal field's column; absent for every other column. */
  owner_user?: string;
}

export interface ViewMeta {
  entity: Entity;
  columns: Column[];
  user_fields: { id: string; key: string; label: string; type: string; team_key?: string; owner_user?: string }[];
  total: number;
}

export type Cell = string | number | null;
export interface Row {
  id: string;
  cells: Cell[];
}
export interface FacetItem {
  value: string;
  count: number;
}
export interface Facet {
  key: string;
  items: FacetItem[];
}
export interface FilterChip {
  /** `q` for the search, else the column key. */
  key: string;
  label: string;
  text: string;
}

export interface QueryRequest {
  entity: Entity;
  search: string;
  multi: { key: string; values: string[] }[];
  contains: { key: string; value: string }[];
  ranges: { key: string; min: string | null; max: string | null }[];
  sort: string | null;
  direction: "asc" | "desc" | null;
  page: number;
  page_size: number;
  columns: string[];
}

export interface ViewResult {
  total: number;
  unfiltered_total: number;
  page: number;
  page_size: number;
  rows: Row[];
  columns: string[];
  facets: Facet[] | null;
  chips: FilterChip[];
  summary: string;
}

export interface Counts {
  proposals: number;
  projects: number;
  matches_open: number | null;
}

export interface RecordDetail {
  id: string;
  entity: Entity;
  merged_into: string | null;
  fields: { key: string; label: string; value: Cell }[];
  partners: {
    name: string | null;
    role: string | null;
    status: string | null;
    country: string | null;
    pic: string | null;
    total_cost: Cell;
    requested_ec: Cell;
    own: boolean;
  }[];
  history: {
    at: string | null;
    by: string | null;
    kind: string;
    field: string | null;
    old: string | null;
    new: string | null;
    detail: string | null;
  }[];
  links: {
    relation: "project" | "proposal" | "resubmission" | "merged_from" | "merged_into";
    entity: Entity;
    id: string;
    acronym: string | null;
    title: string | null;
    note: string | null;
  }[];
  acronyms: { acronym: string; first_seen_at: string | null; last_seen_at: string | null }[];
  user_fields: {
    id: string;
    key: string;
    label: string;
    type: string;
    value: string | null;
    value_version: number;
    updated_by: string | null;
    updated_at: string | null;
    /** Projects: no own value, `value` is the one of this (single linked) proposal; shown greyed out. */
    inherited_from: string | null;
    /** B9, team fields only (all three are absent for a global field; `editable_by_me` also when the user is unknown). */
    team_key?: string;
    team_label?: string;
    editable_by_me?: boolean;
    /** B9a, personal fields only: the creator. `scope` is set for team and personal fields when the user is known. */
    owner_user?: string;
    scope?: FieldScope;
  }[];
}

export interface ExportOutcome {
  saved: string | null;
  companion: string | null;
  rows: number;
}

export interface SnapshotInfo {
  seq: number;
  snapshot: string;
  published_at: string;
  path: string;
}

export interface ManifestPeek {
  seq: number;
  published_at: string;
}

// ---- B6 / B6a: editing, pending queue, conflicts, fields, PI, match review ----
// Mirror `explorer_core::editing_view`, `overlay`, `reconcile`, `matches`, `pi` and the commands in
// `src-tauri/src/edits.rs`. Keys are pinned by `ipc-shapes.json`.

/** Entity names of the core's `EntityType` (singular) as they appear inside the editing JSON. */
export type EntityType = "proposal" | "project";
export type FieldType = "text" | "number" | "date" | "bool" | "choice" | "user";
export type MatchKind = "same_proposal" | "duplicate" | "resubmission" | "proposal_project";
export type MarkState = "queued" | "sent" | "held" | "conflict";

export interface FieldDef {
  id: string;
  entity_type: EntityType;
  key: string;
  label: string;
  field_type: FieldType;
  is_match_key: boolean;
  choices: string[] | null;
  owner: string;
  archived: boolean;
  /** Only defined by an unsent `define_field`. */
  pending: boolean;
  /** B9: the team that owns the field (only its members can change it); absent = global field. */
  team_key?: string;
  /** B9a (contract v1.4): the (sanitised) name of the creator of a personal field; only they can change it. */
  owner_user?: string;
  /** B9a: whose field it is for the current user; only in `list_fields`, absent for a shared field. */
  scope?: FieldScope;
}

/** B9a: shared (no team, not personal), my team's, another team's, my personal, someone else's personal field. */
export type FieldScope = "shared" | "my_team" | "other_team" | "my_personal" | "others_personal";

export interface PendingMark {
  entry_id: string;
  state: MarkState;
  /** `null` = pending clear. */
  value: string | null;
  /** B10: `held` only: whose change the value clashed with, when the snapshot says. */
  held_other?: string;
}

/** D19: a value another user sent that the operator has not published yet. */
export interface PeerValue {
  /** `null` = the peer cleared the value. */
  value: string | null;
  author: string;
  /** ISO timestamp of the changeset. */
  at: string;
}

/** D19: what peers did to one value: `applied` is shown on top of the published value; `held` values wait for the operator (clash). */
export interface PeerMark {
  applied: PeerValue | null;
  held: PeerValue[];
}

export interface PeerListMark extends PeerMark {
  row: string;
  column: string;
}

/** D19: result of `refresh_peers`; `changed` = the overlay differs from the last scan. */
export interface PeerStatus {
  changed: boolean;
  changes: number;
  conflicts: number;
  authors: string[];
  files: number;
  skipped: number;
  /** B14: records with a peer team assignment not published yet (absent in older core builds). */
  team_changes?: number;
  team_conflicts?: number;
}

export interface EditField {
  field: FieldDef;
  value: string | null;
  version: number;
  updated_by: string | null;
  updated_at: string | null;
  pending: PendingMark | null;
  /** Pending value when there is a live pending change, else the stored value. */
  effective: string | null;
  inherited_from: string | null;
  inherited_value: string | null;
  suggestions: string[];
  /** B9, team fields only: the team's label and whether the current user may change the field. */
  team_label?: string;
  /** B9 / B9a: team and personal fields: whether the current user may change the field. */
  editable_by_me?: boolean;
  /** B9a: team and personal fields: whose field it is for the current user (the creator is `field.owner_user`). */
  scope?: FieldScope;
  /** D19: other users' unpublished change on this field (absent when none, or when your own pending change is on it). */
  peer?: PeerMark;
}

export interface EditState {
  id: string;
  entity_type: EntityType;
  redirected_from: string | null;
  fields: EditField[];
  /** B14 (contract v1.8): the team of the record; absent in older core builds. */
  team?: import("./record-team").RecordTeamInfo | null;
}

export type EditOutcome =
  | { outcome: "queued"; entry_id: string }
  | { outcome: "replaced"; entry_id: string }
  | { outcome: "reverted" }
  | { outcome: "unchanged" };

export interface BulkOutcome {
  queued: number;
  replaced: number;
  reverted: number;
  unchanged: number;
}

export interface PendingCellMark {
  row: string;
  column: string;
  entry_id: string;
  state: MarkState;
  value: string | null;
  held_other?: string;
}

/** `ViewResult` plus the marks of the pending values the rows already carry. */
export interface QueryAnswer extends ViewResult {
  /** B14 (contract v1.8): rows whose team cell shows the user's own / a peer's pending assignment. */
  team_pending?: import("./record-team").TeamListMark[];
  team_peer?: import("./record-team").TeamListPeerMark[];
  pending: PendingCellMark[];
  /** D19: cells with other users' unpublished values (the rows already carry the applied ones). */
  peer: PeerListMark[];
}

export interface RecordBrief {
  id: string;
  entity_type: EntityType;
  acronym: string | null;
  title: string | null;
  source_number: string | null;
  status_code: string | null;
  call_identifier: string | null;
  pi: string | null;
  merged_into: string | null;
}

export interface PendingItem {
  id: string;
  /** `held` (B10): sent, and the operator decides after a clash; not the author's conflict. */
  state: "unsent" | "sent" | "held" | "conflict";
  op: string;
  text: string;
  record: RecordBrief | null;
  queued_at: string;
  changeset_id: string | null;
  /** `held` only: whose change it clashed with (absent = unknown). */
  held_other?: string;
  can_discard: boolean;
}

/** B10: the operator's decision on one of the user's held changes (shown once, then dismissed). */
export interface HeldOutcome {
  id: string;
  text: string;
  decision: "keep_held" | "keep_current" | "value";
  /** What the cell holds now; `null` = blank. */
  resolved_value: string | null;
  other_author: string | null;
  noticed_at: string;
}

export interface PendingSummary {
  unsent: number;
  sent: number;
  /** B10: sent changes the operator holds for a decision (not in `conflicts`). */
  held: number;
  conflicts: number;
  items: PendingItem[];
  outcomes: HeldOutcome[];
  queue_error: string | null;
}

export interface SendOutcome {
  files: number;
  operations: number;
  offline: boolean;
  message: string | null;
  remaining: number;
}

export interface CurrentValue {
  value: string | null;
  version: number;
  updated_by: string | null;
  updated_at: string | null;
}

export type ConflictKind =
  | "set_value"
  | "define_field"
  | "archive_field"
  | "add_choices"
  | "decide_match"
  | "create_match"
  | "undo_merge"
  | "set_team"
  | "assign_team";
export type ConflictAction = "reapply_on_current" | "discard";

export interface Signal {
  name: string;
  value: unknown;
}

export interface PendingDecision {
  entry_id: string;
  decision: "accept" | "reject";
  sent: boolean;
}

export interface Overlap {
  candidate_id: string;
  kind: MatchKind;
  score: number;
  shared: RecordBrief | null;
  other: RecordBrief | null;
  accept_queued: boolean;
}

export interface CandidateView {
  id: string;
  kind: MatchKind;
  status: string;
  score: number;
  evidence: unknown;
  signals: Signal[];
  left: RecordBrief | null;
  right: RecordBrief | null;
  already_merged: boolean;
  decided_by: string | null;
  pending: PendingDecision | null;
  created_by_user: boolean;
}

/** The list entry adds what the editing view derives. */
export interface CandidateEntry extends CandidateView {
  merges: boolean;
  effect: string;
  overlaps: Overlap[];
}

export interface CandidateGroupEntry {
  kind: MatchKind;
  candidates: CandidateEntry[];
}

export interface ConflictView {
  entry_id: string;
  kind: ConflictKind;
  origin: string;
  reason: string;
  changeset_id: string | null;
  detected_at: string;
  record: RecordBrief | null;
  field: FieldDef | null;
  base: string | null;
  yours: string | null;
  current: CurrentValue | null;
  candidate: CandidateView | null;
  decision: "accept" | "reject" | null;
  actions: ConflictAction[];
}

export type Resolution = "discarded" | "already_current" | "requeued";

export interface MergeView {
  id: string;
  entity_type: EntityType;
  survivor: RecordBrief | null;
  merged: RecordBrief | null;
  candidate_id: string | null;
  merged_by: string | null;
  merged_at: string | null;
  undone_at: string | null;
  undone_by: string | null;
}

export interface PiSuggestion {
  value: string;
  count: number;
  variants: string[];
}

// ---- B9: teams (contract v1.3) ----

export interface Team {
  key: string;
  label: string;
}

/** B11 (contract v1.6): where the user stands: the snapshot's team and a queued join/leave (`team_status`). */
export interface TeamState {
  /** The team the snapshot says the user is in. */
  current: string | null;
  /** A `set_team` is queued or sent but not yet in the snapshot. */
  pending: boolean;
  /** What the pending change leads to (`null` = leave); meaningful when `pending`. */
  pending_team: string | null;
  /** `pending_team` when something is pending, else `current`: the membership the app assumes. */
  effective: string | null;
}

/** A team with its members as the operator wrote them; `mine` = the name in Settings is a member. */
export interface TeamView extends Team {
  members: string[];
  mine: boolean;
}
