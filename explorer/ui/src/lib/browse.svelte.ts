import { api, errorText } from "./api";
import type {
  Column,
  Entity,
  Facet,
  FilterChip,
  QueryRequest,
  RecordDetail,
  Row,
  ViewMeta,
  ViewResult,
} from "./types";
import { ui } from "./ui.svelte";

export const PAGE = 200; // rows per request (the backend allows up to 500)

function stored(entity: Entity): string[] | null {
  try {
    const raw = localStorage.getItem(`columns:${entity}`);
    return raw ? (JSON.parse(raw) as string[]) : null;
  } catch {
    return null;
  }
}

/** The collection on screen: query state, the row cache (pages), selection and the inspector record. */
class Browse {
  entity = $state<Entity>("proposals");
  meta = $state<ViewMeta | null>(null);
  visible = $state<string[]>([]);
  search = $state("");
  multi = $state<Record<string, string[]>>({});
  contains = $state<Record<string, string>>({});
  ranges = $state<Record<string, { min: string; max: string }>>({});
  sort = $state<{ key: string; dir: "asc" | "desc" } | null>(null);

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

  /** Filters other than the search (badge on the Filters button). */
  filterCount = $derived(this.chips.filter((c) => c.key !== "q").length);

  rowAt(index: number): Row | undefined {
    return this.pages[Math.floor(index / PAGE) + 1]?.[index % PAGE];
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
      columns: this.visible,
    };
  }

  /** Switch the collection: reset filters and sort, load the columns, then the first page. */
  async open(entity: Entity) {
    this.entity = entity;
    this.search = "";
    this.multi = {};
    this.contains = {};
    this.ranges = {};
    this.sort = null;
    this.pages = {};
    this.columnKeys = [];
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
    const saved = stored(entity)?.filter((k) => known.has(k));
    this.visible = saved?.length ? saved : this.meta.columns.filter((c) => c.default).map((c) => c.key);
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
    let result: ViewResult;
    try {
      result = await api.runQuery(this.request(1), withFacets);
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
    this.columnKeys = result.columns;
    this.pages = { 1: result.rows };
    if (top) {
      this.generation++;
      this.selectedIndex = null;
    }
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
        .runQuery(this.request(page), false)
        .then((result) => {
          if (token !== this.token) return;
          this.pages = { ...this.pages, [page]: result.rows };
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

  async setVisible(keys: string[]) {
    const order = this.meta?.columns.map((c) => c.key) ?? [];
    this.visible = order.filter((k) => keys.includes(k));
    try {
      localStorage.setItem(`columns:${this.entity}`, JSON.stringify(this.visible));
    } catch {
      /* storage unavailable: the choice just does not persist */
    }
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

  closeInspector() {
    ui.inspectorOpen = false;
  }
}

export const browse = new Browse();
