// B12: saved filters. Pure model (no Svelte, no I/O): the stored shape, validation of untrusted
// input (localStorage and imported files), projection onto a view, and list operations.
// A saved filter holds filter conditions + search text + sort order; never columns, widths or order.
// Conditions refer to columns by their stable key (`proposal_id`, `field:pi`, ...), not by label.

export const STORAGE_KEY = "savedFilters:v1";
export const FILE_VERSION = 1;
export const MAX_FILTERS = 200;
export const MAX_NAME = 80;
export const MAX_FILE_BYTES = 1_000_000;
const MAX_KEY = 200;
const MAX_TEXT = 500;
const MAX_VALUES = 500;
const MAX_CONDITIONS = 100;

export interface SavedSort {
  key: string;
  dir: "asc" | "desc";
}

export interface SavedFilter {
  name: string;
  multi: Record<string, string[]>;
  contains: Record<string, string>;
  ranges: Record<string, { min: string; max: string }>;
  piMissing: boolean;
  search: string;
  sort: SavedSort | null;
  /** Column label at the time of saving (English core label / the user field's label), to name a column that is gone. */
  labels: Record<string, string>;
}

/** The part of a filter that the browse state holds (everything but name and labels). */
export type FilterState = Omit<SavedFilter, "name" | "labels">;

export interface SavedFile {
  version: number;
  filters: SavedFilter[];
}

/** What a view offers: column key -> the kind of filter it supports. */
export interface ViewColumn {
  key: string;
  filter: "multi" | "contains" | "range" | "none" | string;
  label: string;
}

export interface Skipped {
  key: string;
  label: string;
  /** "sort" for a skipped sort order, else "condition". */
  what: "condition" | "sort";
}

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const goodKey = (k: string) => k.length > 0 && k.length <= MAX_KEY;

export function cleanName(raw: string): string {
  // eslint-disable-next-line no-control-regex
  return raw.replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, MAX_NAME);
}

export function sameName(a: string, b: string): boolean {
  return a.trim().toLocaleLowerCase() === b.trim().toLocaleLowerCase();
}

export const emptyState = (): FilterState => ({ multi: {}, contains: {}, ranges: {}, piMissing: false, search: "", sort: null });

/** Drop empty conditions, so that the same filter always has the same shape. */
export function normalizeState(s: FilterState): FilterState {
  return {
    multi: Object.fromEntries(Object.entries(s.multi).filter(([, v]) => v.length > 0)),
    contains: Object.fromEntries(Object.entries(s.contains).filter(([, v]) => v.trim() !== "").map(([k, v]) => [k, v.trim()])),
    ranges: Object.fromEntries(
      Object.entries(s.ranges)
        .filter(([, v]) => v.min.trim() || v.max.trim())
        .map(([k, v]) => [k, { min: v.min.trim(), max: v.max.trim() }]),
    ),
    piMissing: s.piMissing,
    search: s.search.trim(),
    sort: s.sort ? { key: s.sort.key, dir: s.sort.dir } : null,
  };
}

/** True when there is nothing to save: no condition, no search, default sort. */
export function isEmptyState(s: FilterState): boolean {
  const n = normalizeState(s);
  return !Object.keys(n.multi).length && !Object.keys(n.contains).length && !Object.keys(n.ranges).length && !n.piMissing && !n.search && !n.sort;
}

/** Stable text of a state (sorted keys), to tell whether the current filter equals a saved one. */
export function signature(s: FilterState): string {
  const n = normalizeState(s);
  const sorted = <T>(o: Record<string, T>) => Object.keys(o).sort().map((k) => [k, o[k]]);
  return JSON.stringify([
    sorted(Object.fromEntries(Object.entries(n.multi).map(([k, v]) => [k, [...v].sort()]))),
    sorted(n.contains),
    sorted(n.ranges),
    n.piMissing,
    n.search,
    n.sort,
  ]);
}

export function makeSaved(name: string, state: FilterState, columns: { key: string; label: string }[]): SavedFilter {
  const n = normalizeState(state);
  const used = new Set([...Object.keys(n.multi), ...Object.keys(n.contains), ...Object.keys(n.ranges), ...(n.sort ? [n.sort.key] : [])]);
  const labels = Object.fromEntries(columns.filter((c) => used.has(c.key)).map((c) => [c.key, c.label]));
  return { name: cleanName(name), ...n, labels };
}

/**
 * What applying `saved` to a view with these columns does: the conditions and sort that fit, and what
 * is skipped (named by the label saved with it). A condition fits when the view has the column and the
 * column can be filtered. "PI missing" needs the PI column.
 */
export function project(saved: SavedFilter, columns: ViewColumn[]): { state: FilterState; skipped: Skipped[] } {
  const byKey = new Map(columns.map((c) => [c.key, c]));
  const skipped: Skipped[] = [];
  const labelOf = (key: string) => byKey.get(key)?.label ?? saved.labels[key] ?? key.replace(/^field:/, "");
  const fits = (key: string, kinds: string[]) => {
    const c = byKey.get(key);
    return !!c && kinds.includes(c.filter);
  };
  const state = emptyState();
  for (const [key, values] of Object.entries(saved.multi)) {
    if (fits(key, ["multi"])) state.multi[key] = [...values];
    else skipped.push({ key, label: labelOf(key), what: "condition" });
  }
  for (const [key, value] of Object.entries(saved.contains)) {
    if (fits(key, ["contains"])) state.contains[key] = value;
    else skipped.push({ key, label: labelOf(key), what: "condition" });
  }
  for (const [key, range] of Object.entries(saved.ranges)) {
    if (fits(key, ["range", "number", "date"])) state.ranges[key] = { ...range };
    else skipped.push({ key, label: labelOf(key), what: "condition" });
  }
  if (saved.piMissing) {
    if (byKey.has("field:pi")) state.piMissing = true;
    else skipped.push({ key: "piMissing", label: "PI", what: "condition" });
  }
  state.search = saved.search;
  if (saved.sort) {
    if (byKey.has(saved.sort.key)) state.sort = { ...saved.sort };
    else skipped.push({ key: saved.sort.key, label: labelOf(saved.sort.key), what: "sort" });
  }
  return { state, skipped };
}

// ---- validation of untrusted input ----

function checkText(v: unknown, max: number): string | null {
  return typeof v === "string" && v.length <= max ? v : null;
}

/** One entry from storage or a file; `null` when its shape is wrong. Unknown properties are ignored. */
export function parseFilter(raw: unknown): SavedFilter | null {
  if (!isObject(raw)) return null;
  const name = typeof raw.name === "string" ? cleanName(raw.name) : "";
  if (!name) return null;
  const out: SavedFilter = { name, ...emptyState(), labels: {} };
  // `Object.fromEntries` defines own properties, so a key such as `__proto__` cannot reach a prototype
  if (raw.multi !== undefined) {
    if (!isObject(raw.multi)) return null;
    const entries = Object.entries(raw.multi);
    if (entries.length > MAX_CONDITIONS) return null;
    const list: [string, string[]][] = [];
    for (const [k, v] of entries) {
      if (!goodKey(k) || !Array.isArray(v) || v.length > MAX_VALUES) return null;
      const values = v.map((x) => checkText(x, MAX_TEXT));
      if (values.some((x) => x === null)) return null;
      if (values.length) list.push([k, values as string[]]);
    }
    out.multi = Object.fromEntries(list);
  }
  if (raw.contains !== undefined) {
    if (!isObject(raw.contains)) return null;
    const entries = Object.entries(raw.contains);
    if (entries.length > MAX_CONDITIONS) return null;
    const list: [string, string][] = [];
    for (const [k, v] of entries) {
      const text = checkText(v, MAX_TEXT);
      if (!goodKey(k) || text === null) return null;
      if (text.trim()) list.push([k, text]);
    }
    out.contains = Object.fromEntries(list);
  }
  if (raw.ranges !== undefined) {
    if (!isObject(raw.ranges)) return null;
    const entries = Object.entries(raw.ranges);
    if (entries.length > MAX_CONDITIONS) return null;
    const list: [string, { min: string; max: string }][] = [];
    for (const [k, v] of entries) {
      if (!goodKey(k) || !isObject(v)) return null;
      const min = checkText(v.min ?? "", MAX_TEXT);
      const max = checkText(v.max ?? "", MAX_TEXT);
      if (min === null || max === null) return null;
      if (min.trim() || max.trim()) list.push([k, { min, max }]);
    }
    out.ranges = Object.fromEntries(list);
  }
  if (raw.piMissing !== undefined) {
    if (typeof raw.piMissing !== "boolean") return null;
    out.piMissing = raw.piMissing;
  }
  if (raw.search !== undefined) {
    const s = checkText(raw.search, MAX_TEXT);
    if (s === null) return null;
    out.search = s;
  }
  if (raw.sort !== undefined && raw.sort !== null) {
    if (!isObject(raw.sort) || typeof raw.sort.key !== "string" || !goodKey(raw.sort.key)) return null;
    if (raw.sort.dir !== "asc" && raw.sort.dir !== "desc") return null;
    out.sort = { key: raw.sort.key, dir: raw.sort.dir };
  }
  if (raw.labels !== undefined) {
    if (!isObject(raw.labels)) return null;
    const list: [string, string][] = [];
    for (const [k, v] of Object.entries(raw.labels).slice(0, 3 * MAX_CONDITIONS)) {
      const text = checkText(v, MAX_TEXT);
      if (goodKey(k) && text !== null) list.push([k, text]);
    }
    out.labels = Object.fromEntries(list);
  }
  return out;
}

export type ParseResult = { ok: true; filters: SavedFilter[] } | { ok: false; reason: "json" | "version" | "shape" | "size" };

/** A whole file or stored value: `{ version: 1, filters: [...] }`. Strict: one bad entry rejects the file. */
export function parseFile(text: string): ParseResult {
  if (text.length > MAX_FILE_BYTES) return { ok: false, reason: "size" };
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return { ok: false, reason: "json" };
  }
  if (!isObject(raw)) return { ok: false, reason: "shape" };
  if (raw.version !== FILE_VERSION) return { ok: false, reason: typeof raw.version === "number" ? "version" : "shape" };
  if (!Array.isArray(raw.filters) || raw.filters.length > MAX_FILTERS) return { ok: false, reason: "shape" };
  const filters: SavedFilter[] = [];
  for (const entry of raw.filters) {
    const f = parseFilter(entry);
    if (!f) return { ok: false, reason: "shape" };
    // the same name twice in one file: the later entry wins
    const at = filters.findIndex((x) => sameName(x.name, f.name));
    if (at >= 0) filters.splice(at, 1);
    filters.push(f);
  }
  return { ok: true, filters };
}

export function serialize(filters: SavedFilter[]): string {
  return JSON.stringify({ version: FILE_VERSION, filters } satisfies SavedFile, null, 2);
}

/** Stored list: tolerant (a broken or foreign value gives an empty list, bad entries are dropped). */
export function loadList(storage: Pick<Storage, "getItem">): SavedFilter[] {
  try {
    const raw = storage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!isObject(parsed) || parsed.version !== FILE_VERSION || !Array.isArray(parsed.filters)) return [];
    const out: SavedFilter[] = [];
    for (const entry of parsed.filters.slice(0, MAX_FILTERS)) {
      const f = parseFilter(entry);
      if (f && !out.some((x) => sameName(x.name, f.name))) out.push(f);
    }
    return out;
  } catch {
    return [];
  }
}

// ---- list operations (return new lists) ----

export const find = (list: SavedFilter[], name: string) => list.find((f) => sameName(f.name, name));

/** Add, or replace the entry of the same name (keeping its place). */
export function upsert(list: SavedFilter[], filter: SavedFilter): SavedFilter[] {
  const at = list.findIndex((f) => sameName(f.name, filter.name));
  if (at >= 0) return list.map((f, i) => (i === at ? filter : f));
  return [...list, filter];
}

export type RenameResult = { ok: true; list: SavedFilter[]; name: string } | { ok: false; reason: "empty" | "exists" | "missing" };

export function rename(list: SavedFilter[], from: string, to: string): RenameResult {
  const name = cleanName(to);
  if (!name) return { ok: false, reason: "empty" };
  const at = list.findIndex((f) => sameName(f.name, from));
  if (at < 0) return { ok: false, reason: "missing" };
  if (list.some((f, i) => i !== at && sameName(f.name, name))) return { ok: false, reason: "exists" };
  return { ok: true, name, list: list.map((f, i) => (i === at ? { ...f, name } : f)) };
}

export const remove = (list: SavedFilter[], name: string) => list.filter((f) => !sameName(f.name, name));

/** Names in `incoming` that already exist in `list`. */
export const clashes = (list: SavedFilter[], incoming: SavedFilter[]) => incoming.filter((f) => find(list, f.name)).map((f) => f.name);

/** Merge by name: new names are appended, same names replaced only when `replace`, else kept as they are. */
export function merge(list: SavedFilter[], incoming: SavedFilter[], replace: boolean): SavedFilter[] {
  let out = list;
  for (const f of incoming) {
    if (find(out, f.name) && !replace) continue;
    out = upsert(out, f);
  }
  return out;
}
