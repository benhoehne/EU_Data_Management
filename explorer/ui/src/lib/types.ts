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
}

export interface ViewMeta {
  entity: Entity;
  columns: Column[];
  user_fields: { id: string; key: string; label: string; type: string }[];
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
