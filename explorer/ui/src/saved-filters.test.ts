// B12: saved filters. The pure model (shape, validation of untrusted input, projection onto a view, list
// operations) and the store against the mock backend (save, apply with skipped conditions, undo, export, import).
import { beforeEach, describe, expect, it } from "vitest";
import { browse } from "./lib/browse.svelte";
import * as m from "./lib/saved-filters";
import { savedFilters } from "./lib/saved-filters.svelte";
import { resetState, useMock } from "./test/util";

const cols: m.ViewColumn[] = [
  { key: "status_code", filter: "multi", label: "Status" },
  { key: "call_identifier", filter: "contains", label: "Call" },
  { key: "total_cost", filter: "range", label: "Total cost" },
  { key: "title", filter: "none", label: "Title" },
  { key: "field:pi", filter: "contains", label: "PI" },
];
const state = (over: Partial<m.FilterState> = {}): m.FilterState => ({ ...m.emptyState(), ...over });
const file = (filters: unknown, version: unknown = 1) => JSON.stringify({ version, filters });

describe("state helpers", () => {
  it("nothing to save without conditions, search and a sort", () => {
    expect(m.isEmptyState(m.emptyState())).toBe(true);
    expect(m.isEmptyState(state({ multi: { status_code: [] }, contains: { x: "  " }, ranges: { y: { min: "", max: " " } }, search: "  " }))).toBe(true);
    expect(m.isEmptyState(state({ search: "ai" }))).toBe(false);
    expect(m.isEmptyState(state({ sort: { key: "title", dir: "asc" } }))).toBe(false);
    expect(m.isEmptyState(state({ piMissing: true }))).toBe(false);
  });

  it("the signature ignores the order of keys and values and empty conditions", () => {
    const a = state({ multi: { a: ["1", "2"], b: ["x"] }, search: "q" });
    const b = state({ multi: { b: ["x"], a: ["2", "1"], c: [] }, search: " q ", contains: { z: "" } });
    expect(m.signature(a)).toBe(m.signature(b));
    expect(m.signature(a)).not.toBe(m.signature(state({ multi: { a: ["1"], b: ["x"] }, search: "q" })));
  });

  it("makeSaved keeps the labels of the columns it uses, by key", () => {
    const f = m.makeSaved("  My  filter ", state({ multi: { status_code: ["A"] }, sort: { key: "title", dir: "desc" } }), cols);
    expect(f.name).toBe("My filter");
    expect(f.labels).toEqual({ status_code: "Status", title: "Title" });
  });
});

describe("project onto a view", () => {
  const saved = m.makeSaved("f", state({ multi: { status_code: ["A"], number_of_partners: ["3"] }, ranges: { total_cost: { min: "1", max: "" }, "field:gone": { min: "1", max: "2" } }, contains: { call_identifier: "H" }, piMissing: true, search: "ai", sort: { key: "own_role", dir: "asc" } }), [
    { key: "number_of_partners", label: "Partners" },
    { key: "field:gone", label: "Old field" },
    { key: "own_role", label: "Role" },
  ]);

  it("keeps what the view has and names the rest by its saved label", () => {
    const { state: s, skipped } = m.project(saved, cols);
    expect(s.multi).toEqual({ status_code: ["A"] });
    expect(s.ranges).toEqual({ total_cost: { min: "1", max: "" } });
    expect(s.contains).toEqual({ call_identifier: "H" });
    expect(s.piMissing).toBe(true);
    expect(s.search).toBe("ai");
    expect(s.sort).toBeNull();
    expect(skipped.map((x) => [x.key, x.label, x.what])).toEqual([
      ["number_of_partners", "Partners", "condition"],
      ["field:gone", "Old field", "condition"],
      ["own_role", "Role", "sort"],
    ]);
  });

  it("a column that cannot be filtered, or PI missing without a PI column, is skipped", () => {
    const f = m.makeSaved("g", state({ contains: { title: "x" }, piMissing: true }), cols);
    const { state: s, skipped } = m.project(f, cols.filter((c) => c.key !== "field:pi"));
    expect(s.contains).toEqual({});
    expect(s.piMissing).toBe(false);
    expect(skipped.map((x) => x.key)).toEqual(["title", "piMissing"]);
  });
});

describe("untrusted input", () => {
  const good = { name: "A", multi: { status_code: ["X"] }, contains: {}, ranges: {}, piMissing: false, search: "", sort: null, labels: {} };

  it("round trip: serialize then parse gives the same list", () => {
    const list = [m.makeSaved("One", state({ multi: { status_code: ["A", "B"] }, search: "x", sort: { key: "title", dir: "desc" } }), cols), m.makeSaved("Two", state({ ranges: { total_cost: { min: "1", max: "9" } } }), cols)];
    const parsed = m.parseFile(m.serialize(list));
    expect(parsed).toEqual({ ok: true, filters: list });
  });

  it("rejects what is not JSON, a wrong version and a wrong shape with a reason", () => {
    expect(m.parseFile("not json")).toEqual({ ok: false, reason: "json" });
    expect(m.parseFile(file([good], 2))).toEqual({ ok: false, reason: "version" });
    expect(m.parseFile(file([good], "1"))).toEqual({ ok: false, reason: "shape" });
    expect(m.parseFile("[]")).toEqual({ ok: false, reason: "shape" });
    expect(m.parseFile(JSON.stringify({ version: 1 }))).toEqual({ ok: false, reason: "shape" });
    expect(m.parseFile(file("x"))).toEqual({ ok: false, reason: "shape" });
    expect(m.parseFile("x".repeat(m.MAX_FILE_BYTES + 1))).toEqual({ ok: false, reason: "size" });
    expect(m.parseFile(file(new Array(m.MAX_FILTERS + 1).fill(good)))).toEqual({ ok: false, reason: "shape" });
  });

  it.each([
    ["no name", { ...good, name: "  " }],
    ["name not a string", { ...good, name: 5 }],
    ["multi not an object", { ...good, multi: [] }],
    ["multi value not a list", { ...good, multi: { a: "x" } }],
    ["multi value not text", { ...good, multi: { a: [1] } }],
    ["contains not text", { ...good, contains: { a: 1 } }],
    ["range bound not text", { ...good, ranges: { a: { min: 1, max: "" } } }],
    ["piMissing not boolean", { ...good, piMissing: "yes" }],
    ["search not text", { ...good, search: {} }],
    ["sort direction", { ...good, sort: { key: "a", dir: "up" } }],
    ["sort key", { ...good, sort: { key: 3, dir: "asc" } }],
    ["huge text", { ...good, search: "x".repeat(10_000) }],
    ["empty key", { ...good, multi: { "": ["a"] } }],
    ["entry is null", null],
  ])("one bad entry rejects the file: %s", (_label, entry) => {
    expect(m.parseFile(file([entry])).ok).toBe(false);
  });

  it("unknown properties are ignored and prototype keys stay data", () => {
    const text = '{"version":1,"filters":[{"name":"P","extra":1,"multi":{"__proto__":["x"],"constructor":["y"]}}]}';
    const parsed = m.parseFile(text);
    expect(parsed.ok).toBe(true);
    if (!parsed.ok) return;
    expect(Object.keys(parsed.filters[0]).sort()).toEqual(["contains", "labels", "multi", "name", "piMissing", "ranges", "search", "sort"]);
    expect(Object.keys(parsed.filters[0].multi)).toEqual(["__proto__", "constructor"]);
    expect(({} as Record<string, unknown>).x).toBeUndefined();
    expect(Object.getPrototypeOf(parsed.filters[0].multi)).toBe(Object.prototype);
  });

  it("the same name twice in a file: the later one wins; names are cleaned", () => {
    const parsed = m.parseFile(file([{ ...good, name: "Dup", search: "1" }, { ...good, name: " dup ", search: "2" }, { ...good, name: "Tab\tname\n" }]));
    expect(parsed.ok && parsed.filters.map((f) => [f.name, f.search])).toEqual([["dup", "2"], ["Tab name", ""]]);
  });

  it("a stored value that is broken, foreign or of another version gives an empty list; bad entries are dropped", () => {
    const store = (v: string | null) => ({ getItem: () => v });
    expect(m.loadList(store(null))).toEqual([]);
    expect(m.loadList(store("{"))).toEqual([]);
    expect(m.loadList(store(file([good], 2)))).toEqual([]);
    expect(m.loadList(store(file([good, { name: 3 }, good]))).map((f) => f.name)).toEqual(["A"]);
  });
});

describe("list operations", () => {
  const mk = (n: string, search = "") => m.makeSaved(n, state({ search }), cols);
  const list = [mk("One", "1"), mk("Two", "2")];

  it("upsert replaces by name (case-insensitive) and keeps the place", () => {
    expect(m.upsert(list, mk("one", "9")).map((f) => [f.name, f.search])).toEqual([["one", "9"], ["Two", "2"]]);
    expect(m.upsert(list, mk("Three")).map((f) => f.name)).toEqual(["One", "Two", "Three"]);
  });

  it("rename refuses an empty name and a name in use", () => {
    expect(m.rename(list, "One", " ")).toEqual({ ok: false, reason: "empty" });
    expect(m.rename(list, "One", "two")).toEqual({ ok: false, reason: "exists" });
    expect(m.rename(list, "Zzz", "x")).toEqual({ ok: false, reason: "missing" });
    const ok = m.rename(list, "One", "Uno");
    expect(ok.ok && ok.list.map((f) => f.name)).toEqual(["Uno", "Two"]);
    const same = m.rename(list, "One", "ONE"); // only the case changes
    expect(same.ok && same.name).toBe("ONE");
  });

  it("remove, clashes and merge (replace or keep)", () => {
    expect(m.remove(list, "ONE").map((f) => f.name)).toEqual(["Two"]);
    const incoming = [mk("two", "new"), mk("Three", "3")];
    expect(m.clashes(list, incoming)).toEqual(["two"]);
    expect(m.merge(list, incoming, true).map((f) => [f.name, f.search])).toEqual([["One", "1"], ["two", "new"], ["Three", "3"]]);
    expect(m.merge(list, incoming, false).map((f) => [f.name, f.search])).toEqual([["One", "1"], ["Two", "2"], ["Three", "3"]]);
  });
});

describe("store (mock backend)", () => {
  beforeEach(async () => {
    resetState();
    useMock({ proposals: 30, projects: 5 });
    await browse.open("proposals");
  });

  const stored = () => JSON.parse(localStorage.getItem(m.STORAGE_KEY) ?? "null");

  it("saves under one versioned key and nothing else; not available while there is nothing to save", async () => {
    expect(savedFilters.canSave).toBe(false);
    expect(savedFilters.save("x")).toBe("nothing");
    await browse.toggleMulti("status_code", "GRANTED");
    await browse.sortBy("title");
    browse.visible = ["title"]; // columns are not part of it
    expect(savedFilters.canSave).toBe(true);
    expect(savedFilters.save("  ")).toBe("empty");
    expect(savedFilters.save("Granted")).toBe("saved");
    expect(Object.keys(localStorage).filter((k) => k.startsWith("savedFilters"))).toEqual(["savedFilters:v1"]);
    expect(stored().version).toBe(1);
    expect(stored().filters).toHaveLength(1);
    const f = stored().filters[0];
    expect(Object.keys(f).sort()).toEqual(["contains", "labels", "multi", "name", "piMissing", "ranges", "search", "sort"]);
    expect(f.multi).toEqual({ status_code: ["GRANTED"] });
    expect(f.sort).toEqual({ key: "title", dir: "asc" });
    expect(browse.activeSaved).toBe("Granted");
    expect(savedFilters.modified).toBe(false);
  });

  it("a same name asks first, then overwrites with the current filter", async () => {
    await browse.setSearch("alpha");
    savedFilters.save("A");
    await browse.setSearch("beta");
    expect(savedFilters.save("a")).toBe("exists");
    expect(savedFilters.list[0].search).toBe("alpha");
    expect(savedFilters.save("a", true)).toBe("saved");
    expect(savedFilters.list).toHaveLength(1);
    expect(savedFilters.list[0]).toMatchObject({ name: "A", search: "beta" });
  });

  it("changing the filter afterwards marks it modified; changing it back clears the mark", async () => {
    await browse.setSearch("alpha");
    savedFilters.save("A");
    expect(savedFilters.modified).toBe(false);
    await browse.setContains("call_identifier", "H2020");
    expect(savedFilters.modified).toBe(true);
    await browse.removeChip("call_identifier");
    expect(savedFilters.modified).toBe(false);
  });

  it("applies in another view: what fits, search, and names what was skipped (also sort)", async () => {
    await browse.toggleMulti("status_code", "GRANTED");
    await browse.setRange("number_of_partners", "3", "");
    await browse.setSearch("ai");
    await browse.sortBy("own_role");
    savedFilters.save("Mixed");
    await browse.open("projects");
    expect(browse.activeSaved).toBeNull();
    await savedFilters.apply("Mixed");
    expect(browse.multi).toEqual({ status_code: ["GRANTED"] });
    expect(browse.ranges).toEqual({});
    expect(browse.search).toBe("ai");
    expect(browse.sort).toBeNull();
    expect(browse.activeSaved).toBe("Mixed");
    expect(savedFilters.modified).toBe(false); // equals what applies to this view
    expect(savedFilters.notice).toMatchObject({ kind: "warning", key: "saved.skipped", params: { n: 2 } });
    expect(String(savedFilters.notice?.params?.names)).toContain("Partners");
    expect(String(savedFilters.notice?.params?.names)).toContain("Role");
  });

  it("applying replaces the filter on screen but keeps the columns", async () => {
    await browse.setSearch("alpha");
    savedFilters.save("A");
    await browse.setSearch("");
    await browse.setContains("call_identifier", "x");
    await browse.setVisible(["title", "acronym"]);
    await savedFilters.apply("A");
    expect(browse.search).toBe("alpha");
    expect(browse.contains).toEqual({});
    expect(browse.visible).toEqual(["acronym", "title"]);
    expect(savedFilters.notice).toMatchObject({ kind: "info", key: "saved.applied" });
  });

  it("rename keeps the active mark; delete can be undone in its place", async () => {
    await browse.setSearch("a");
    savedFilters.save("One");
    await browse.setSearch("b");
    savedFilters.save("Two");
    expect(savedFilters.rename("Two", "one")).toBe("exists");
    expect(savedFilters.rename("Two", "Zwei")).toBe("ok");
    expect(browse.activeSaved).toBe("Zwei");
    savedFilters.remove("One");
    expect(savedFilters.list.map((f) => f.name)).toEqual(["Zwei"]);
    expect(stored().filters).toHaveLength(1);
    savedFilters.undoDelete();
    expect(savedFilters.list.map((f) => f.name)).toEqual(["One", "Zwei"]);
    savedFilters.remove("Zwei");
    expect(browse.activeSaved).toBeNull();
  });

  it("overwrite with current replaces the content but keeps the name", async () => {
    await browse.setSearch("a");
    savedFilters.save("One");
    await browse.setSearch("zz");
    expect(savedFilters.overwrite("One")).toBe(true);
    expect(savedFilters.list[0]).toMatchObject({ name: "One", search: "zz" });
  });

  it("export writes the versioned file through the dialog command; import merges by name and asks about clashes", async () => {
    const backend = useMock({ proposals: 30, projects: 5 });
    await browse.open("proposals");
    await browse.setSearch("a");
    savedFilters.save("One");
    await savedFilters.exportFile();
    const written = backend.state.savedJson!;
    expect(written.name).toBe("saved-filters.json");
    expect(JSON.parse(written.content).version).toBe(1);

    backend.state.openJson = file([{ name: "one", search: "other" }, { name: "New", search: "n" }]);
    await savedFilters.importFile();
    expect(savedFilters.pendingImport?.names).toEqual(["one"]);
    expect(savedFilters.list).toHaveLength(1); // nothing changed yet
    savedFilters.resolveImport("keep");
    expect(savedFilters.list.map((f) => [f.name, f.search])).toEqual([["One", "a"], ["New", "n"]]);

    backend.state.openJson = file([{ name: "ONE", search: "replaced" }]);
    await savedFilters.importFile();
    savedFilters.resolveImport("replace");
    expect(savedFilters.list.map((f) => [f.name, f.search])).toEqual([["ONE", "replaced"], ["New", "n"]]);

    backend.state.openJson = file([{ name: "Q" }], 7);
    await savedFilters.importFile();
    expect(savedFilters.notice).toMatchObject({ kind: "error", key: "saved.badVersion" });
    expect(savedFilters.list).toHaveLength(2);

    backend.state.openJson = null; // dialog cancelled
    await savedFilters.importFile();
    expect(savedFilters.list).toHaveLength(2);
  });
});
