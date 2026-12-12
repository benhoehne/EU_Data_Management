import { api, errorText } from "./api";
import type {
  Cell,
  Column,
  Entity,
  Facet,
  FilterChip,
  PeerListMark,
  PendingCellMark,
  QueryRequest,
  RecordDetail,
  Row,
  ViewMeta,
  QueryAnswer,
} from "./types";
import { columnWidth } from "./format";
import {
  TEAM_COLUMN,
  TEAM_INHERITED_COLUMN,
  teamViewValues,
  type TeamListMark,
  type TeamListPeerMark,
  type TeamPreset,
} from "./record-team";
import { teams } from "./teams.svelte";
import { ui } from "./ui.svelte";
import type { FilterState } from "./saved-filters";

export const PAGE = 200; // rows per request (the backend allows up to 500)

function stored(entity: Entity): string[] | null {
  try {
    const raw = localStorage.getItem(`columns:${entity}`);
    return raw ? (JSON.parse(raw) as string[]) : null;
  } catch {
    return null;
  }
}

/** Columns that became visible by default after users could already save their own column choice. */
export const INTRODUCED_DEFAULTS = [TEAM_COLUMN, "contact_email", "contact_name", "contact_role"];

/**
 * New default columns (B13 contact, B14 Team, and any later default column) are visible by default also for users
 * who already chose their columns: once per view, every default column the user has not seen yet is added to the
 * stored choice (a later "hide" is kept, because the column is then remembered as seen). The first run of this
 * mechanism treats every default column as seen except `INTRODUCED_DEFAULTS` (and Team, if 0.0.8 already added it).
 */
export function withNewDefaults(entity: Entity, stored: string[] | null, columns: Column[]): string[] | null {
  const seenKey = `columns:${entity}:defaults-seen`;
  try {
    const defaults = columns.filter((c) => c.default).map((c) => c.key);
    const raw = localStorage.getItem(seenKey);
    let seen: string[];
    if (raw) {
      const parsed: unknown = JSON.parse(raw);
      seen = Array.isArray(parsed) ? parsed.filter((k): k is string => typeof k === "string") : [];
    } else {
      const teamDone = localStorage.getItem(`columns:${entity}:team-added`) !== null;
      seen = defaults.filter((k) => !INTRODUCED_DEFAULTS.includes(k) || (k === TEAM_COLUMN && teamDone));
    }
    const fresh = defaults.filter((k) => !seen.includes(k));
    localStorage.setItem(seenKey, JSON.stringify([...new Set([...seen, ...defaults])]));
    if (!stored || fresh.length === 0) return stored;
    const next = [...stored, ...fresh.filter((k) => !stored.includes(k))];
    if (next.length !== stored.length) localStorage.setItem(`columns:${entity}`, JSON.stringify(next));
    return next;
  } catch {
    return stored;
  }
}

/**
 * B14: where the Team column sits by default: right after the acronym, so it is in view next to the inspector
 * (the core lists it after the contact columns, off screen). A column order the user set is not touched.
 */
export function teamBesideAcronym(keys: string[]): string[] {
  const at = keys.indexOf("acronym");
  if (at < 0 || !keys.includes(TEAM_COLUMN)) return keys;
  const rest = keys.filter((k) => k !== TEAM_COLUMN);
  rest.splice(rest.indexOf("acronym") + 1, 0, TEAM_COLUMN);
  return rest;
}

/** Narrowest and widest a column can be made (rem): readable, and not wider than a screen. */
export const MIN_WIDTH = 4;
export const MAX_WIDTH = 60;

/** Column widths the user set, per view (rem by column key); unknown or invalid entries are dropped. */
function storedWidths(entity: Entity): Record<string, number> {
  try {
    const raw = JSON.parse(localStorage.getItem(`widths:${entity}`) ?? "{}") as Record<string, unknown>;
    const out: Record<string, number> = {};
    for (const [key, value] of Object.entries(raw)) {
      if (typeof value === "number" && Number.isFinite(value)) out[key] = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, value));
    }
    return out;
  } catch {
    return {};
  }
}

/** Column order the user set, per view (column keys); only strings are kept. */
function storedOrder(entity: Entity): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(`order:${entity}`) ?? "[]") as unknown;
    return Array.isArray(raw) ? raw.filter((k): k is string => typeof k === "string") : [];
  } catch {
    return [];
  }
}

/** The collection on screen: query state, the row cache (pages), selection and the inspector record. */
class Browse {
  entity = $state<Entity>("proposals");
  meta = $state<ViewMeta | null>(null);
  visible = $state<string[]>([]);
  /** Column widths the user chose (rem, by column key) for this view; absent = the default width. */
  widths = $state<Record<string, number>>({});
  /** Column order the user chose (keys, hidden columns included); empty = the order of the view. */
  order = $state<string[]>([]);
  search = $state("");
  multi = $state<Record<string, string[]>>({});
  contains = $state<Record<string, string>>({});
  ranges = $state<Record<string, { min: string; max: string }>>({});
  sort = $state<{ key: string; dir: "asc" | "desc" } | null>(null);
  /** "PI missing": only rows without a PI (pending PI edits counted). Export writes exactly these rows. */
  piMissing = $state(false);
  /** Pending values the rows already carry, by `${row id}|${column key}`. */
  marks = $state<Record<string, PendingCellMark>>({});
  /** D19: other users' unpublished values the rows already carry (or that wait for the operator), same key as `marks`. */
  peerMarks = $state<Record<string, PeerListMark>>({});
  /** B14: the rows whose team is an unsent / sent change of the user (by row id) or a peer's unpublished one. */
  teamMarks = $state<Record<string, TeamListMark>>({});
  teamPeerMarks = $state<Record<string, TeamListPeerMark>>({});
  /** B14: every column of the last answer (the shown ones plus the hidden "inherited" flag the badge needs). */
  answerColumns = $state<string[]>([]);
  /** B12: name of the saved filter that was applied or saved last in this view (null = none); cleared when the view is opened. */
  activeSaved = $state<string | null>(null);
  /** Rows ticked for a bulk action (ids, in click order). The inspector row is separate. */
  marked = $state<string[]>([]);

  total = $state(0);
  unfilteredTotal = $state(0);
  chips = $state<FilterChip[]>([]);
  summary = $state("");
  facets = $state<Facet[]>([]);
  /** Keys of the columns the cached cells belong to (header and cells change together). */
  columnKeys = $state<string[]>([]);
  pages = $state<Record<number, Row[]>>({});
  /** Bumped when the list should scroll back to the top (new filter or sort). */
  generation = $state(0);
  loading = $state(false);
  error = $state<string | null>(null);

  selectedIndex = $state<number | null>(null);
  selectedId = $state<string | null>(null);
  detail = $state<RecordDetail | null>(null);
  detailError = $state<string | null>(null);

  private token = 0;
  private pending = new Set<number>();
  private detailToken = 0;
  private detailTimer: ReturnType<typeof setTimeout> | undefined;

  shown = $derived.by<Column[]>(() => {
    const all = this.meta?.columns ?? [];
    return this.columnKeys.map((k) => all.find((c) => c.key === k)).filter((c): c is Column => !!c);
  });

  /**
   * The columns the table asks for: `visible` without the columns of other teams while "show other
   * teams' fields" is off. `visible` itself is kept, so switching the preference back loses nothing.
   */
  effective = $derived.by<string[]>(() => {
    const all = this.meta?.columns ?? [];
    const rank = new Map(this.fullOrder.map((k, i) => [k, i]));
    return this.visible
      .filter((k) => {
        const column = all.find((c) => c.key === k);
        return !column || !teams.isHidden(column);
      })
      .sort((a, b) => (rank.get(a) ?? 1e9) - (rank.get(b) ?? 1e9));
  });

  /** Every column of the view in display order: the user's order first, the rest in the order of the view. */
  fullOrder = $derived.by<string[]>(() => {
    const all = teamBesideAcronym((this.meta?.columns ?? []).map((c) => c.key));
    const known = new Set(all);
    const mine = this.order.filter((k) => known.has(k));
    const have = new Set(mine);
    return [...mine, ...all.filter((k) => !have.has(k))];
  });

  /** Columns the chooser and the filters list (other teams' only while they are shown). */
  listed = $derived.by<Column[]>(() => (this.meta?.columns ?? []).filter((c) => !teams.isHidden(c)));

  /** Filters other than the search (badge on the Filters button). */
  filterCount = $derived(this.chips.filter((c) => c.key !== "q").length);

  rowAt(index: number): Row | undefined {
    return this.pages[Math.floor(index / PAGE) + 1]?.[index % PAGE];
  }

  /** The request the list sends: `request` plus the hidden "inherited" flag (last, so the shown cells keep their index). */
  private listRequest(page: number): QueryRequest {
    const request = this.request(page);
    if (request.columns.includes(TEAM_COLUMN) && !request.columns.includes(TEAM_INHERITED_COLUMN)) {
      request.columns = [...request.columns, TEAM_INHERITED_COLUMN];
    }
    return request;
  }

  /** B14: the team of a loaded row: its key and whether a project only inherits it (`null` key = unassigned). */
  teamOf(row: Row): { key: string | null; inherited: boolean } | null {
    const at = this.answerColumns.indexOf(TEAM_COLUMN);
    if (at < 0) return null;
    const key = row.cells[at];
    const flag = this.answerColumns.indexOf(TEAM_INHERITED_COLUMN);
    return { key: typeof key === "string" && key ? key : null, inherited: flag >= 0 && row.cells[flag] === "yes" };
  }

  request(page: number): QueryRequest {
    return {
      entity: this.entity,
      search: this.search,
      multi: Object.entries(this.multi)
        .filter(([, v]) => v.length)
        .map(([key, values]) => ({ key, values })),
      contains: Object.entries(this.contains)
        .filter(([, v]) => v.trim())
        .map(([key, value]) => ({ key, value })),
      ranges: Object.entries(this.ranges)
        .filter(([, v]) => v.min.trim() || v.max.trim())
        .map(([key, v]) => ({ key, min: v.min.trim() || null, max: v.max.trim() || null })),
      sort: this.sort?.key ?? null,
      direction: this.sort?.dir ?? null,
      page,
      page_size: PAGE,
      columns: this.effective,
    };
  }

  /** Switch the collection: reset filters and sort, load the columns, then the first page. */
  async open(entity: Entity) {
    this.entity = entity;
    this.activeSaved = null;
    this.piMissing = false;
    this.marks = {};
    this.peerMarks = {};
    this.teamMarks = {};
    this.teamPeerMarks = {};
    this.marked = [];
    this.search = "";
    this.multi = {};
    this.contains = {};
    this.ranges = {};
    this.sort = null;
    this.pages = {};
    this.columnKeys = [];
    this.answerColumns = [];
    this.total = 0;
    this.chips = [];
    this.summary = "";
    this.facets = [];
    this.selectedIndex = null;
    this.selectedId = null;
    this.detail = null;
    try {
      this.meta = await api.viewColumns(entity);
    } catch (e) {
      this.error = errorText(e);
      return;
    }
    const known = new Set(this.meta.columns.map((c) => c.key));
    const saved = withNewDefaults(entity, stored(entity), this.meta.columns)?.filter((k) => known.has(k));
    this.visible = saved?.length ? saved : this.meta.columns.filter((c) => c.default).map((c) => c.key);
    this.widths = Object.fromEntries(Object.entries(storedWidths(entity)).filter(([k]) => known.has(k)));
    this.order = storedOrder(entity).filter((k) => known.has(k));
    await this.refresh(true, true);
  }

  /**
   * After a new snapshot: reload the columns (user fields may have changed) and re-run the query
   * with the filters, sort and selection the user had. Filters on columns that vanished are dropped.
   */
  async rebase() {
    try {
      this.meta = await api.viewColumns(this.entity);
    } catch (e) {
      this.error = errorText(e);
      return;
    }
    const known = new Set(this.meta.columns.map((c) => c.key));
    const keep = <T>(o: Record<string, T>) => Object.fromEntries(Object.entries(o).filter(([k]) => known.has(k)));
    this.multi = keep(this.multi);
    this.contains = keep(this.contains);
    this.ranges = keep(this.ranges);
    this.visible = this.visible.filter((k) => known.has(k));
    if (!this.visible.length) this.visible = this.meta.columns.filter((c) => c.default).map((c) => c.key);
    if (this.sort && !known.has(this.sort.key)) this.sort = null;
    await this.refresh(true, false);
    if (this.selectedId) await this.loadDetail(this.selectedId);
  }

  /** Re-run the query. Facets only when a filter changed; scroll to top when `top`. */
  async refresh(withFacets: boolean, top = true) {
    const token = ++this.token;
    this.pending.clear();
    this.loading = true;
    let result: QueryAnswer;
    try {
      result = await api.runQuery(this.listRequest(1), withFacets, this.piMissing);
    } catch (e) {
      if (token === this.token) {
        // keep the previous rows: an invalid bound must not blank the list
        this.error = errorText(e);
        this.loading = false;
      }
      return;
    }
    if (token !== this.token) return;
    this.error = null;
    this.loading = false;
    this.total = result.total;
    this.unfilteredTotal = result.unfiltered_total;
    this.chips = result.chips;
    this.summary = result.summary;
    if (result.facets) this.facets = result.facets;
    this.answerColumns = result.columns;
    this.columnKeys = this.shownColumns(result.columns);
    this.pages = { 1: result.rows };
    this.marks = Object.fromEntries(result.pending.map((m) => [`${m.row}|${m.column}`, m]));
    this.peerMarks = Object.fromEntries((result.peer ?? []).map((m) => [`${m.row}|${m.column}`, m]));
    this.teamMarks = Object.fromEntries((result.team_pending ?? []).map((m) => [m.row, m]));
    this.teamPeerMarks = Object.fromEntries((result.team_peer ?? []).map((m) => [m.row, m]));
    if (top) {
      this.generation++;
      this.selectedIndex = null;
    }
  }

  /** The columns the table shows: the answer's, without the hidden "inherited" flag that was only asked for the badge. */
  private shownColumns(answer: string[]): string[] {
    const extra = answer.includes(TEAM_INHERITED_COLUMN) && !this.effective.includes(TEAM_INHERITED_COLUMN);
    return extra ? answer.filter((k) => k !== TEAM_INHERITED_COLUMN) : answer;
  }

  /** Load the pages that cover rows `first..=last` (called while scrolling). */
  ensureRange(first: number, last: number) {
    if (this.total === 0) return;
    const from = Math.floor(Math.max(0, first) / PAGE) + 1;
    const to = Math.floor(Math.min(this.total - 1, last) / PAGE) + 1;
    for (let page = from; page <= to; page++) {
      if (this.pages[page] || this.pending.has(page)) continue;
      this.pending.add(page);
      const token = this.token;
      api
        .runQuery(this.listRequest(page), false, this.piMissing)
        .then((result) => {
          if (token !== this.token) return;
          this.pages = { ...this.pages, [page]: result.rows };
          this.marks = { ...this.marks, ...Object.fromEntries(result.pending.map((m) => [`${m.row}|${m.column}`, m])) };
          this.peerMarks = { ...this.peerMarks, ...Object.fromEntries((result.peer ?? []).map((m) => [`${m.row}|${m.column}`, m])) };
          this.teamMarks = { ...this.teamMarks, ...Object.fromEntries((result.team_pending ?? []).map((m) => [m.row, m])) };
          this.teamPeerMarks = { ...this.teamPeerMarks, ...Object.fromEntries((result.team_peer ?? []).map((m) => [m.row, m])) };
        })
        .catch((e) => {
          if (token === this.token) this.error = errorText(e);
        })
        .finally(() => this.pending.delete(page));
    }
  }

  // ---- filters ----
  async setSearch(text: string) {
    if (text === this.search) return;
    this.search = text;
    await this.refresh(true);
  }

  async toggleMulti(key: string, value: string) {
    const current = this.multi[key] ?? [];
    this.multi = {
      ...this.multi,
      [key]: current.includes(value) ? current.filter((v) => v !== value) : [...current, value],
    };
    await this.refresh(true);
  }

  async setContains(key: string, value: string) {
    this.contains = { ...this.contains, [key]: value };
    await this.refresh(true);
  }

  async setRange(key: string, min: string, max: string) {
    this.ranges = { ...this.ranges, [key]: { min, max } };
    await this.refresh(true);
  }

  /**
   * "Filter by this value" (B9a Part 3b): sets or adds a filter on the column for exactly this cell. A list
   * facet gets the value added to its selection, a text column the text filter (which matches containing text),
   * a number or date column the range filter with min = max. Ranges take plain numbers and `YYYY-MM-DD` (the core's
   * grammar), so the value is not the localised display text. Returns false when the column has no filter or the cell is blank.
   */
  async filterByValue(column: Column, cell: Cell): Promise<boolean> {
    if (cell === null || cell === undefined || column.filter === "none") return false;
    const value = String(cell);
    if (column.filter === "multi") {
      if (!(this.multi[column.key] ?? []).includes(value)) await this.toggleMulti(column.key, value);
    } else if (column.filter === "contains") {
      await this.setContains(column.key, value);
    } else {
      const day = column.kind === "date_ms" || column.kind === "date_iso" || column.kind === "day";
      const exact = day ? value.slice(0, 10) : value;
      await this.setRange(column.key, exact, exact);
    }
    return true;
  }

  /** B12: the filter conditions, search and sort as they are now (copies). */
  filterState(): FilterState {
    return {
      multi: Object.fromEntries(Object.entries(this.multi).map(([k, v]) => [k, [...v]])),
      contains: { ...this.contains },
      ranges: Object.fromEntries(Object.entries(this.ranges).map(([k, v]) => [k, { ...v }])),
      piMissing: this.piMissing,
      search: this.search,
      sort: this.sort ? { ...this.sort } : null,
    };
  }

  /** B12: replace conditions, search and sort (columns, widths and order stay); one query. */
  async applyFilterState(state: FilterState) {
    this.multi = state.multi;
    this.contains = state.contains;
    this.ranges = state.ranges;
    this.piMissing = state.piMissing;
    this.search = state.search;
    this.sort = state.sort;
    await this.refresh(true);
  }

  /**
   * B14, sidebar views: "My team" / "Unassigned" are filters on the team column (the published, effective team;
   * the user's own unsent assignments only change the cells). Returns false when there is nothing to filter by.
   */
  async setTeamPreset(preset: TeamPreset | null, mineKeys: readonly string[]): Promise<boolean> {
    const { [TEAM_COLUMN]: _drop, ...rest } = this.multi;
    if (preset === null) {
      this.multi = rest;
    } else {
      const values = teamViewValues(preset, mineKeys);
      if (!values) return false;
      this.multi = { ...rest, [TEAM_COLUMN]: values };
    }
    await this.refresh(true);
    return true;
  }

  async setPiMissing(on: boolean) {
    this.piMissing = on;
    await this.refresh(true);
  }

  async removeChip(key: string) {
    if (key === "q") this.search = "";
    const { [key]: _m, ...multi } = this.multi;
    const { [key]: _c, ...contains } = this.contains;
    const { [key]: _r, ...ranges } = this.ranges;
    this.multi = multi;
    this.contains = contains;
    this.ranges = ranges;
    await this.refresh(true);
  }

  async clearFilters() {
    this.piMissing = false;
    this.search = "";
    this.multi = {};
    this.contains = {};
    this.ranges = {};
    await this.refresh(true);
  }

  // ---- sort and columns ----
  async sortBy(key: string) {
    const dir = this.sort?.key === key && this.sort.dir === "asc" ? "desc" : "asc";
    this.sort = { key, dir };
    await this.refresh(false);
  }

  /** Width of a column in rem: the user's or the default of its kind. */
  widthOf(column: Pick<Column, "key" | "kind">): number {
    return this.widths[column.key] ?? columnWidth(column);
  }

  /** Set (or with `null` clear) one column's width; `persist` is off while the pointer is still dragging. */
  setWidth(key: string, rem: number | null, persist = true) {
    if (rem === null) {
      const { [key]: _drop, ...rest } = this.widths;
      this.widths = rest;
    } else {
      this.widths = { ...this.widths, [key]: Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, Math.round(rem * 100) / 100)) };
    }
    if (persist) this.saveWidths();
  }

  resetWidths() {
    this.widths = {};
    this.saveWidths();
  }

  /** Back to the default order and widths of the view. */
  async resetColumns() {
    const orderChanged = this.order.length > 0;
    this.widths = {};
    this.order = [];
    this.saveWidths();
    this.saveOrder();
    if (orderChanged) await this.refresh(false, false);
  }

  /**
   * Put the column `key` before (`side` "before") or after the column `target`, among the shown columns.
   * Hidden columns keep their place relative to each other. Returns the new index among the shown columns.
   */
  async moveColumn(key: string, target: string, side: "before" | "after"): Promise<number> {
    const rest = this.fullOrder.filter((k) => k !== key);
    const at = rest.indexOf(target);
    if (key === target || at < 0) return this.effective.indexOf(key);
    rest.splice(side === "before" ? at : at + 1, 0, key);
    if (rest.join("\u0000") === this.fullOrder.join("\u0000")) return this.effective.indexOf(key);
    this.order = rest;
    this.saveOrder();
    await this.refresh(false, false);
    return this.effective.indexOf(key);
  }

  /** Move a shown column one place left (`-1`) or right (`1`) in the table. */
  async shiftColumn(key: string, delta: -1 | 1): Promise<number> {
    const shown = this.effective;
    const i = shown.indexOf(key);
    const neighbour = shown[i + delta];
    if (i < 0 || neighbour === undefined) return i;
    return this.moveColumn(key, neighbour, delta < 0 ? "before" : "after");
  }

  private saveOrder() {
    try {
      localStorage.setItem(`order:${this.entity}`, JSON.stringify(this.order));
    } catch {
      /* storage unavailable: the choice just does not persist */
    }
  }

  private saveWidths() {
    try {
      // `widths` holds every known column (also hidden ones); removed columns were dropped on load
      localStorage.setItem(`widths:${this.entity}`, JSON.stringify(this.widths));
    } catch {
      /* storage unavailable: the choice just does not persist */
    }
  }

  async setVisible(keys: string[]) {
    const order = this.meta?.columns.map((c) => c.key) ?? [];
    this.visible = order.filter((k) => keys.includes(k)); // display order comes from `order`, see `effective`
    try {
      localStorage.setItem(`columns:${this.entity}`, JSON.stringify(this.visible));
    } catch {
      /* storage unavailable: the choice just does not persist */
    }
    await this.refresh(false, false);
  }

  /** "Show other teams' fields" was switched: the table asks for other columns now. */
  async setShowOtherTeams(on: boolean) {
    teams.setShowOthers(on);
    await this.refresh(false, false);
  }

  // ---- selection and the inspector record ----
  selectIndex(index: number | null) {
    this.selectedIndex = index;
    if (index === null) return;
    const row = this.rowAt(index);
    if (row) this.setSelected(index, row.id);
  }

  setSelected(index: number | null, id: string) {
    this.selectedIndex = index;
    if (this.selectedId === id) return;
    this.selectedId = id;
    ui.inspectorOpen = true;
    clearTimeout(this.detailTimer);
    this.detailTimer = setTimeout(() => void this.loadDetail(id), 60);
  }

  async loadDetail(id: string) {
    const token = ++this.detailToken;
    try {
      const detail = await api.getRecord(this.entity, id);
      if (token !== this.detailToken) return;
      this.detail = detail;
      this.detailError = null;
    } catch (e) {
      if (token !== this.detailToken) return;
      this.detail = null;
      this.detailError = errorText(e);
    }
  }

  /** From a link in the inspector: show the other collection with that record selected. */
  async openLinked(entity: Entity, id: string, acronym: string | null) {
    if (entity !== this.entity) await this.open(entity);
    if (acronym) await this.setSearch(acronym);
    this.selectedIndex = null;
    this.setSelected(null, id);
  }

  // ---- rows ticked for bulk actions ----
  isMarked(id: string) {
    return this.marked.includes(id);
  }

  toggleMark(id: string) {
    this.marked = this.marked.includes(id) ? this.marked.filter((m) => m !== id) : [...this.marked, id];
  }

  /** Tick every loaded row between two indexes (Shift+click, Shift+arrows). */
  markRange(from: number, to: number) {
    const [a, b] = from <= to ? [from, to] : [to, from];
    const ids = new Set(this.marked);
    for (let i = a; i <= b; i++) {
      const row = this.rowAt(i);
      if (row) ids.add(row.id);
    }
    this.marked = [...ids];
  }

  clearMarks() {
    this.marked = [];
  }

  /** Tick every row of the filter (ids only, fetched page by page; the table keeps its own cache). */
  async markAll() {
    const ids: string[] = [];
    const size = 500;
    for (let page = 1; ids.length < this.total; page++) {
      const result = await api.runQuery({ ...this.request(page), page_size: size, columns: [] }, false, this.piMissing);
      if (!result.rows.length) break;
      ids.push(...result.rows.map((r) => r.id));
      if (page > 40) break;
    }
    this.marked = ids;
  }

  /** The rows a bulk action applies to: the ticked ones, else the row in the inspector. */
  targetIds(): string[] {
    return this.marked.length ? [...this.marked] : this.selectedId ? [this.selectedId] : [];
  }

  closeInspector() {
    ui.inspectorOpen = false;
  }
}

export const browse = new Browse();

