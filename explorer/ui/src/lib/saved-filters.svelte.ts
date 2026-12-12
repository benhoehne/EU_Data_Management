// B12: the saved-filters store: the list (this machine only, `localStorage`), apply / save / rename /
// overwrite / delete with a short undo, export and import. The pure model is in `saved-filters.ts`.
import type { MessageKey, Params } from "./i18n/index.svelte";
import { columnLabel, t } from "./i18n/index.svelte";
import { api, errorText } from "./api";
import { browse } from "./browse.svelte";
import * as model from "./saved-filters";
import type { SavedFilter, ViewColumn } from "./saved-filters";

export const UNDO_MS = 8000;
const NOTICE_MS = 12000;

export interface FilterNotice {
  kind: "info" | "warning" | "error";
  key: MessageKey;
  params?: Params;
  
}

class SavedFilters {
  list = $state<SavedFilter[]>(typeof localStorage === "undefined" ? [] : model.loadList(localStorage));
  /** A non-modal message for the status line (skipped conditions, saved, import result, errors). */
  notice = $state<FilterNotice | null>(null);
  /** The filter just deleted, which can still be put back. */
  deleted = $state<{ filter: SavedFilter; index: number } | null>(null);
  /** An import that has same-named entries and waits for the user's choice. */
  pendingImport = $state<{ filters: SavedFilter[]; names: string[] } | null>(null);
  private noticeTimer: ReturnType<typeof setTimeout> | undefined;
  private undoTimer: ReturnType<typeof setTimeout> | undefined;

  /** The columns of the current view as the model needs them. */
  private columns(): ViewColumn[] {
    return (browse.meta?.columns ?? []).map((c) => ({ key: c.key, filter: c.filter, label: c.label }));
  }

  /** Tests: back to an empty list and no messages. */
  reset() {
    clearTimeout(this.noticeTimer);
    clearTimeout(this.undoTimer);
    this.list = [];
    this.notice = null;
    this.deleted = null;
    this.pendingImport = null;
  }

  canSave = $derived(!model.isEmptyState(browse.filterState()));

  active = $derived(browse.activeSaved ? model.find(this.list, browse.activeSaved) ?? null : null);

  /** The filter in the filter bar no longer equals the active saved filter (as it applies to this view). */
  modified = $derived.by(() => {
    if (!this.active) return false;
    const want = model.project(this.active, this.columns()).state;
    return model.signature(want) !== model.signature(browse.filterState());
  });

  private say(notice: FilterNotice | null, ms = NOTICE_MS) {
    clearTimeout(this.noticeTimer);
    this.notice = notice;
    if (notice && notice.kind !== "error") this.noticeTimer = setTimeout(() => (this.notice = null), ms);
  }

  dismissNotice() {
    this.say(null);
  }

  private persist(next: SavedFilter[]): boolean {
    this.list = next;
    try {
      localStorage.setItem(model.STORAGE_KEY, model.serialize(next));
      return true;
    } catch {
      this.say({ kind: "error", key: "saved.storeFailed" });
      return false;
    }
  }

  private current(name: string): SavedFilter {
    return model.makeSaved(name, browse.filterState(), browse.meta?.columns ?? []);
  }

  exists(name: string): boolean {
    return !!model.find(this.list, name);
  }

  /** Save the current filter under `name`. An existing name is replaced only with `overwrite`. */
  save(rawName: string, overwrite = false): "saved" | "exists" | "empty" | "nothing" | "full" {
    const name = model.cleanName(rawName);
    if (!name) return "empty";
    if (!this.canSave) return "nothing";
    const existing = model.find(this.list, name);
    if (existing && !overwrite) return "exists";
    if (!existing && this.list.length >= model.MAX_FILTERS) return "full";
    const filter = this.current(existing && overwrite ? existing.name : name);
    this.persist(model.upsert(this.list, filter));
    browse.activeSaved = filter.name;
    this.say({ kind: "info", key: "saved.savedNote", params: { name: filter.name } });
    return "saved";
  }

  /** Replace the stored content of `name` with the current filter (name stays). */
  overwrite(name: string): boolean {
    const existing = model.find(this.list, name);
    if (!existing || !this.canSave) return false;
    return this.save(existing.name, true) === "saved";
  }

  rename(from: string, to: string): "ok" | "empty" | "exists" | "missing" {
    const result = model.rename(this.list, from, to);
    if (!result.ok) return result.reason;
    const wasActive = browse.activeSaved !== null && model.sameName(browse.activeSaved, from);
    this.persist(result.list);
    if (wasActive) browse.activeSaved = result.name;
    return "ok";
  }

  /** Delete with a short way back (`undoDelete`). */
  remove(name: string) {
    const index = this.list.findIndex((f) => model.sameName(f.name, name));
    if (index < 0) return;
    const filter = this.list[index];
    this.persist(model.remove(this.list, name));
    if (browse.activeSaved !== null && model.sameName(browse.activeSaved, name)) browse.activeSaved = null;
    this.say(null); // a message would hide the Undo
    clearTimeout(this.undoTimer);
    this.deleted = { filter, index };
    this.undoTimer = setTimeout(() => (this.deleted = null), UNDO_MS);
  }

  undoDelete() {
    const d = this.deleted;
    if (!d) return;
    clearTimeout(this.undoTimer);
    this.deleted = null;
    if (this.exists(d.filter.name)) return; // the name was used again meanwhile
    const next = [...this.list];
    next.splice(Math.min(d.index, next.length), 0, d.filter);
    this.persist(next);
  }

  /** Apply a saved filter to the view on screen; conditions the view does not have are skipped and named. */
  async apply(name: string) {
    const saved = model.find(this.list, name);
    if (!saved) return;
    const { state, skipped } = model.project(saved, this.columns());
    await browse.applyFilterState(state);
    browse.activeSaved = saved.name;
    if (skipped.length) {
      const names = skipped.map((s) => (s.what === "sort" ? t("saved.skippedSort", { column: columnLabel(s.key, s.label) }) : columnLabel(s.key, s.label)));
      this.say({ kind: "warning", key: "saved.skipped", params: { n: skipped.length, names: names.join(", ") } }, 20000);
    } else {
      this.say({ kind: "info", key: "saved.applied", params: { name: saved.name } });
    }
  }

  async exportFile() {
    if (!this.list.length) return;
    try {
      const path = await api.saveJsonFile("saved-filters.json", model.serialize(this.list));
      if (path) this.say({ kind: "info", key: "saved.exported", params: { n: this.list.length, path } });
    } catch (e) {
      this.say({ kind: "error", key: "saved.fileError", params: { detail: errorText(e) } });
    }
  }

  /** Read a file; same-named entries wait for `finishImport`, everything else is merged at once. */
  async importFile() {
    let text: string | null;
    try {
      text = await api.openJsonFile();
    } catch (e) {
      this.say({ kind: "error", key: "saved.fileError", params: { detail: errorText(e) } });
      return;
    }
    if (text === null) return;
    const parsed = model.parseFile(text);
    if (!parsed.ok) {
      const key = ({ json: "saved.badJson", version: "saved.badVersion", shape: "saved.badShape", size: "saved.badSize" } as const)[parsed.reason];
      this.say({ kind: "error", key });
      return;
    }
    if (!parsed.filters.length) {
      this.say({ kind: "info", key: "saved.importEmpty" });
      return;
    }
    const names = model.clashes(this.list, parsed.filters);
    if (names.length) {
      this.pendingImport = { filters: parsed.filters, names };
      return;
    }
    this.finishImport(parsed.filters, false);
  }

  /** `replace` false keeps the existing same-named entries. Null `pendingImport` and `choice` "cancel" drop the file. */
  resolveImport(choice: "replace" | "keep" | "cancel") {
    const p = this.pendingImport;
    this.pendingImport = null;
    if (!p || choice === "cancel") return;
    this.finishImport(p.filters, choice === "replace");
  }

  private finishImport(filters: SavedFilter[], replace: boolean) {
    const next = model.merge(this.list, filters, replace);
    if (next.length > model.MAX_FILTERS) {
      this.say({ kind: "error", key: "saved.tooMany", params: { max: model.MAX_FILTERS } });
      return;
    }
    this.persist(next);
    this.say({ kind: "info", key: "saved.imported", params: { n: filters.length } });
  }
}

export const savedFilters = new SavedFilters();
