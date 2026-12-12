// Mock Tauri backend with synthetic data: used by Vitest (`mockIPC`) and by the Playwright run
// against the Vite dev build (`installMockBackend`). Same JSON shapes as the Rust commands
// (explorer-core `query::view` / `query::detail`); filter semantics are a small re-implementation
// (contains / multi with "(blank)" / ranges / sort / paging / facets that ignore their own filter),
// good enough to exercise the screens. It is never part of the production bundle (see main.ts).
import { emit } from "@tauri-apps/api/event";
import { mockIPC } from "@tauri-apps/api/mocks";
import { createEditing, isMockOwner, MOCK_PERSONAL_OWNER, MOCK_TEAMS } from "./editing";
import type {
  Cell,
  Column,
  FieldScope,
  Counts,
  Entity,
  FilterChip,
  QueryAnswer,
  QueryRequest,
  RecordDetail,
  Row,
  SettingsView,
  ViewMeta,
} from "../lib/types";

export interface MockOptions {
  proposals?: number;
  projects?: number;
  settings?: Partial<SettingsView>;
  seq?: number;
  /** `seq` reported by `peek_snapshot` (to simulate a newer snapshot). */
  peekSeq?: number;
  failQuery?: string;
  /** Start with the shared folder unreachable ("Send changes" keeps the queue). */
  offline?: boolean;
  /** Version `check_update` offers (default: none, up to date). */
  updateOffer?: string;
}

export interface Call {
  cmd: string;
  args: any;
}

// deterministic PRNG (mulberry32)
function prng(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const STATUS = ["Submitted", "Rejected", "Eligible", "Withdrawn", "Draft"];
const PROGRAMMES = ["HORIZON-HE", "ERC", "MSCA", "DIGITAL", "LIFE"];
const ROLES = ["COORDINATOR", "BENEFICIARY", "ASSOCIATED PARTNER"];
const PIS = ["Aaron Example", "Beate Beispiel", "Chen Sample", "Dana Test", ""];
const WORDS = ["Quantum", "Climate", "Neuro", "Marine", "Soil", "Photonic", "Social", "Urban", "Genome", "Energy"];
const NOUNS = ["Network", "Platform", "Consortium", "Observatory", "Initiative", "Atlas", "Lab"];

const COLUMNS: Column[] = [
  { key: "source_number", label: "Number", kind: "text", filter: "none", default: true },
  { key: "acronym", label: "Acronym", kind: "text", filter: "none", default: true },
  { key: "title", label: "Title", kind: "text", filter: "none", default: true },
  { key: "status_code", label: "Status", kind: "enum", filter: "multi", default: true },
  { key: "program_code", label: "Programme", kind: "enum", filter: "multi", default: true },
  { key: "call_identifier", label: "Call", kind: "text", filter: "contains", default: true },
  { key: "submission_date", label: "Submitted", kind: "date_ms", filter: "range", default: true },
  { key: "total_cost", label: "Total cost", kind: "money", filter: "range", default: true },
  { key: "requested_ec_contribution", label: "Requested EC contribution", kind: "money", filter: "range", default: false },
  { key: "number_of_partners", label: "Partners", kind: "int", filter: "range", default: false },
  { key: "call_year", label: "Call year", kind: "year", filter: "range", default: false },
  { key: "own_role", label: "Rolle", kind: "enum", filter: "multi", default: true },
  // B14: the team of the record (key; the label and the inherited flag are hidden columns, like the core's)
  { key: "assigned_team", label: "Team", kind: "enum", filter: "multi", default: true },
  { key: "assigned_team_label", label: "Team name", kind: "text", filter: "none", default: false },
  { key: "assigned_team_inherited", label: "Team inherited", kind: "flag", filter: "multi", default: false },
  { key: "field:pi", label: "PI", kind: "text", filter: "contains", default: false },
  { key: "field:amount", label: "Amount (user)", kind: "number", filter: "range", default: false },
  { key: "field:due_date", label: "Due date (user)", kind: "day", filter: "range", default: false },
  // B9: team fields (the columns carry `team_key`, like the real `Column`)
  { key: "field:review_state", label: "Review state", kind: "enum", filter: "multi", default: false, team_key: "team_alpha" },
  { key: "field:budget_note", label: "Budget note", kind: "text", filter: "contains", default: false, team_key: "team_beta" },
  // B9a: a personal field (the column carries `owner_user`, like the real `Column`)
  { key: "field:private_todo", label: "Private to-do", kind: "text", filter: "contains", default: false, owner_user: "Alice_Example" },
];

interface Rec {
  id: string;
  v: Record<string, Cell>;
}

function makeRecords(entity: Entity, n: number): Rec[] {
  const rnd = prng(entity === "proposals" ? 7 : 11);
  const out: Rec[] = [];
  for (let i = 0; i < n; i++) {
    const w1 = WORDS[Math.floor(rnd() * WORDS.length)];
    const w2 = NOUNS[Math.floor(rnd() * NOUNS.length)];
    const programme = PROGRAMMES[Math.floor(rnd() * PROGRAMMES.length)];
    const day = 1 + Math.floor(rnd() * 28);
    const month = 1 + Math.floor(rnd() * 12);
    const year = 2021 + Math.floor(rnd() * 6);
    const pad = (x: number) => String(x).padStart(2, "0");
    const blankStatus = rnd() < 0.05;
    const amount = rnd() < 0.3 ? null : Math.round(rnd() * 50000) / 10;
    out.push({
      id: `${entity === "proposals" ? "p" : "q"}-${String(i).padStart(5, "0")}`,
      v: {
        source_number: `${entity === "proposals" ? "101" : "102"}${String(100000 + i)}`,
        acronym: `${w1.slice(0, 4).toUpperCase()}${w2.slice(0, 2).toUpperCase()}-${i}`,
        title: `${w1} ${w2} for sustainable European research ${i}`,
        status_code: blankStatus ? null : STATUS[Math.floor(rnd() * STATUS.length)],
        program_code: programme,
        call_identifier: `${programme}-${year}-CALL-${pad(1 + (i % 9))}`,
        submission_date: `${year}-${pad(month)}-${pad(day)}`,
        total_cost: Math.round(rnd() * 5_000_000) / 100 * (rnd() < 0.1 ? 0 : 1),
        requested_ec_contribution: Math.round(rnd() * 4_000_000) / 100,
        number_of_partners: 1 + Math.floor(rnd() * 12),
        call_year: year,
        own_role: ROLES[Math.floor(rnd() * ROLES.length)],
        "field:pi": PIS[Math.floor(rnd() * PIS.length)] || null,
        "field:amount": amount,
        "field:due_date": rnd() < 0.5 ? null : `${year}-${pad(month)}-${pad(day)}`,
        // team fields: derived from the index, not from the PRNG, so the older data stays as it was
        "field:review_state": i % 4 === 0 ? null : ["Draft", "In review", "Approved"][i % 3],
        "field:budget_note": i % 5 === 0 ? "Cap agreed" : null,
      },
    });
  }
  return out;
}

const BLANK = "(blank)";
const isBlank = (v: Cell | undefined) => v === null || v === undefined || v === "";
const text = (v: Cell | undefined) => (isBlank(v) ? BLANK : String(v));

function matches(r: Rec, req: QueryRequest, skipMulti?: string): boolean {
  const q = req.search.trim().toLowerCase();
  if (q) {
    const hay = [r.v.acronym, r.v.title, r.v.source_number, r.v["field:pi"]].map((x) => String(x ?? "").toLowerCase());
    if (!hay.some((h) => h.includes(q))) return false;
  }
  for (const f of req.multi) {
    if (f.key === skipMulti || f.values.length === 0) continue;
    if (!f.values.includes(text(r.v[f.key]))) return false;
  }
  for (const f of req.contains) {
    if (f.value && !String(r.v[f.key] ?? "").toLowerCase().includes(f.value.toLowerCase())) return false;
  }
  for (const f of req.ranges) {
    const col = COLUMNS.find((c) => c.key === f.key)!;
    const raw = r.v[f.key];
    if ((f.min || f.max) && isBlank(raw)) return false;
    const cmp = col.kind === "date_ms" || col.kind === "day" ? String(raw) : Number(raw);
    const lo = f.min ? (col.kind === "date_ms" || col.kind === "day" ? f.min : parseNum(col.key, f.min)) : null;
    const hi = f.max ? (col.kind === "date_ms" || col.kind === "day" ? f.max : parseNum(col.key, f.max)) : null;
    if (lo !== null && cmp < lo) return false;
    if (hi !== null && cmp > hi) return false;
  }
  return true;
}

function parseNum(key: string, raw: string): number {
  const n = Number(raw);
  if (raw.trim() === "" || Number.isNaN(n) || /,/.test(raw)) throw `${key}: not a number: '${raw}'`;
  return n;
}

function chips(req: QueryRequest): FilterChip[] {
  const label = (k: string) => COLUMNS.find((c) => c.key === k)?.label ?? k;
  const out: FilterChip[] = [];
  if (req.search.trim()) out.push({ key: "q", label: "Search", text: req.search.trim() });
  for (const f of req.multi) if (f.values.length) out.push({ key: f.key, label: label(f.key), text: f.values.join(" | ") });
  for (const f of req.contains) if (f.value) out.push({ key: f.key, label: label(f.key), text: `contains '${f.value}'` });
  for (const f of req.ranges)
    if (f.min || f.max) out.push({ key: f.key, label: label(f.key), text: `${f.min || "…"} to ${f.max || "…"}` });
  return out;
}

export function createBackend(options: MockOptions = {}) {
  const calls: Call[] = [];
  const data: Record<Entity, Rec[]> = {
    proposals: makeRecords("proposals", options.proposals ?? 2000),
    projects: makeRecords("projects", options.projects ?? 311),
  };
  const state = {
    settings: {
      shared_root: "/Users/synthetic/Library/CloudStorage/OneDrive-Example/Team",
      user: "tester",
      app_version: "0.0.1",
      config_dir: "/Users/synthetic/Library/Application Support/eu-data-explorer",
      cache_dir: "/Users/synthetic/Library/Caches/eu-data-explorer",
      csv_separator: ";",
      csv_decimal: ",",
      language: "system",
      auto_update_check: true,
      ...options.settings,
    } as SettingsView,
    seq: options.seq ?? 8,
    peekSeq: options.peekSeq ?? options.seq ?? 8,
    publishedAt: "2026-03-15T10:00:00Z",
    loads: 0,
    /** B12: what the "Save file" dialog received last, and what the "Open file" dialog hands back (null = cancelled). */
    savedJson: null as { name: string; content: string } | null,
    openJson: null as string | null,
  };

  const editing = createEditing({ data, me: state.settings.user, user: () => state.settings.user, calls });
  editing.sim.offline = options.offline ?? false;

  const snapshot = () => ({
    seq: state.seq,
    snapshot: `snapshot-${String(state.seq).padStart(4, "0")}.sqlite3`,
    published_at: state.publishedAt,
    path: "/cache/snapshots/snapshot.sqlite3",
    counts: { proposals: data.proposals.length, projects: data.projects.length },
    source: { kind: "verified" },
  });

  function counts(): Counts {
    return { proposals: data.proposals.length, projects: data.projects.length, matches_open: editing.openCandidates() };
  }

  function run(req: QueryRequest, withFacets: boolean, piMissing = false): QueryAnswer {
    if (options.failQuery) throw options.failQuery;
    const all = data[req.entity];
    const rows = all.filter((r) => matches(r, req) && (!piMissing || editing.effectivePi(req.entity, r.id) === null));
    const sortKey = req.sort ?? "submission_date";
    const dir = req.direction === "asc" ? 1 : req.direction === "desc" ? -1 : -1;
    const col = COLUMNS.find((c) => c.key === sortKey);
    if (!col) throw `Unknown sort column '${sortKey}'`;
    const numeric = col.kind === "money" || col.kind === "int" || col.kind === "year" || col.kind === "number";
    rows.sort((a, b) => {
      const x = a.v[sortKey];
      const y = b.v[sortKey];
      if (isBlank(x) !== isBlank(y)) return isBlank(x) ? 1 : -1; // blanks always last
      if (isBlank(x)) return a.id < b.id ? -1 : 1;
      const c = numeric ? Number(x) - Number(y) : String(x).toLowerCase() < String(y).toLowerCase() ? -1 : String(x).toLowerCase() > String(y).toLowerCase() ? 1 : 0;
      return c !== 0 ? c * dir : a.id < b.id ? -1 : 1;
    });
    const start = (req.page - 1) * req.page_size;
    const cols = req.columns.length ? req.columns : COLUMNS.filter((c) => c.default).map((c) => c.key);
    const slice = rows.slice(start, start + req.page_size);
    const pending = editing.pendingMarks(req.entity, slice, cols);
    const peer = editing.peerMarks(req.entity, slice, cols, pending);
    const team = editing.teamOverlay(req.entity, slice, cols);
    const shown = (r: Rec, k: string): Cell => {
      const t = team.cell(r.id, k);
      if (t !== undefined) return t;
      const m = pending.find((p) => p.row === r.id && p.column === k);
      const pm = peer.find((p) => p.row === r.id && p.column === k);
      if ((!m || m.state === "conflict") && pm?.applied) {
        const kind = COLUMNS.find((c) => c.key === k)?.kind;
        return pm.applied.value === null ? null : kind === "number" ? Number(pm.applied.value) : pm.applied.value;
      }
      if (m && m.state !== "conflict") {
        const kind = COLUMNS.find((c) => c.key === k)?.kind;
        return m.value === null ? null : kind === "number" ? Number(m.value) : m.value;
      }
      return r.v[k] ?? null;
    };
    const pageRows: Row[] = slice.map((r) => ({ id: r.id, cells: cols.map((k) => shown(r, k)) }));
    let facets = null;
    if (withFacets) {
      facets = COLUMNS.filter((c) => c.filter === "multi").map((c) => {
        const counts = new Map<string, number>();
        for (const r of all) if (matches(r, req, c.key)) counts.set(text(r.v[c.key]), (counts.get(text(r.v[c.key])) ?? 0) + 1);
        const items = [...counts].map(([value, count]) => ({ value, count }));
        items.sort((a, b) => Number(a.value === BLANK) - Number(b.value === BLANK) || b.count - a.count || a.value.localeCompare(b.value));
        return { key: c.key, items };
      });
    }
    const cs = chips(req);
    return {
      total: rows.length,
      unfiltered_total: all.length,
      page: req.page,
      page_size: req.page_size,
      rows: pageRows,
      columns: cols,
      facets,
      chips: cs,
      summary: cs.map((c) => `${c.label}: ${c.text}`).join(" · "),
      pending,
      peer,
      ...(team.pending.length ? { team_pending: team.pending } : {}),
      ...(team.peer.length ? { team_peer: team.peer } : {}),
    };
  }

  function detail(entity: Entity, id: string): RecordDetail {
    const r = data[entity].find((x) => x.id === id);
    if (!r) throw `record ${id} not found`;
    const other: Entity = entity === "proposals" ? "projects" : "proposals";
    const partner = data[other][0];
    return {
      id,
      entity,
      merged_into: null,
      fields: COLUMNS.filter((c) => !c.key.startsWith("field:")).map((c) => ({ key: c.key, label: c.label, value: r.v[c.key] ?? null })),
      partners: [
        { name: "Synthetic University A", role: "COORDINATOR", status: "ACTIVE", country: "DE", pic: "SYN-PIC-1", total_cost: 250000.5, requested_ec: 200000, own: true },
        { name: "Synthetic Institute B", role: "BENEFICIARY", status: "ACTIVE", country: "FR", pic: "SYN-PIC-2", total_cost: 120000, requested_ec: null, own: false },
        { name: "Synthetic Company C", role: "BENEFICIARY", status: "ACTIVE", country: "NL", pic: null, total_cost: null, requested_ec: null, own: false },
      ],
      history: [
        { at: "2026-03-02T09:12:00Z", by: "anna", kind: "edit", field: "PI", old: null, new: String(r.v["field:pi"] ?? "Aaron Example"), detail: "set_value" },
        { at: "2026-02-20T14:00:00Z", by: "operator", kind: "merge", field: null, old: null, new: null, detail: "another record was merged into this one" },
      ],
      links: [
        { relation: entity === "proposals" ? "project" : "proposal", entity: other, id: partner.id, acronym: String(partner.v.acronym), title: String(partner.v.title), note: null },
      ],
      acronyms: [{ acronym: `${String(r.v.acronym)}-OLD`, first_seen_at: "2025-11-01T00:00:00Z", last_seen_at: "2026-01-10T00:00:00Z" }],
      user_fields: [
        { id: "f-pi", key: "pi", label: "PI", type: "text", value: (r.v["field:pi"] as string) ?? null, value_version: 2, updated_by: "anna", updated_at: "2026-03-02T09:12:00Z", inherited_from: null },
        { id: "f-amount", key: "amount", label: "Amount (user)", type: "number", value: r.v["field:amount"] === null ? null : String(r.v["field:amount"]), value_version: 0, updated_by: null, updated_at: null, inherited_from: null },
        { id: "f-due", key: "due_date", label: "Due date (user)", type: "date", value: (r.v["field:due_date"] as string) ?? null, value_version: 0, updated_by: null, updated_at: null, inherited_from: null },
        ...MOCK_TEAMS.map((team, n) => {
          const key = n === 0 ? "review_state" : "budget_note";
          return {
            id: `f-${n === 0 ? "rst" : "bud"}-${entity === "proposals" ? "p" : "q"}`,
            key,
            label: n === 0 ? "Review state" : "Budget note",
            type: n === 0 ? "choice" : "text",
            value: (r.v[`field:${key}`] as string) ?? null,
            value_version: 0,
            updated_by: null,
            updated_at: null,
            inherited_from: null,
            team_key: team.key,
            team_label: team.label,
            // the record detail (get_record) reads the snapshot only, like the core's `record_detail_as`
            editable_by_me: editing.isSnapshotMember(team.key),
            scope: (editing.isSnapshotMember(team.key) ? "my_team" : "other_team") as FieldScope,
          };
        }),
        {
          id: `f-todo-${entity === "proposals" ? "p" : "q"}`,
          key: "private_todo",
          label: "Private to-do",
          type: "text",
          value: null,
          value_version: 0,
          updated_by: null,
          updated_at: null,
          inherited_from: null,
          owner_user: MOCK_PERSONAL_OWNER,
          editable_by_me: isMockOwner(state.settings.user),
          scope: (isMockOwner(state.settings.user) ? "my_personal" : "others_personal") as FieldScope,
        },
      ],
    };
  }

  function handler(cmd: string, args: any): unknown {
    calls.push({ cmd, args });
    const edited = editing.handle(cmd, args);
    if (cmd === "set_team") void emit("team-changed").catch(() => undefined); // the shell tells the main window, as for a name change
    if (edited !== undefined) return edited;
    switch (cmd) {
      case "get_settings":
        return state.settings;
      case "save_settings":
        state.settings = { ...state.settings, shared_root: args.sharedRoot, user: args.userName || state.settings.user };
        return state.settings;
      case "save_csv_options":
        if (args.separator === "," && args.decimal === ",") throw "decimal comma and comma field separator cannot be combined";
        state.settings = { ...state.settings, csv_separator: args.separator, csv_decimal: args.decimal };
        return state.settings;
      case "save_language":
        state.settings = { ...state.settings, language: args.language };
        void emit("settings-changed");
        return state.settings;
      case "set_ui_language":
        return null; // the native menu is relabelled by the shell; nothing to do in the browser
      case "check_folder":
        return { exists: true, has_subfolder: true, has_manifest: true };
      case "pick_folder":
        return "/Users/synthetic/Library/CloudStorage/OneDrive-Example/Other";
      case "save_json_file":
        state.savedJson = { name: args.suggestedName, content: args.content };
        return `/Users/synthetic/Downloads/${args.suggestedName}`;
      case "open_json_file":
        return state.openJson;
      case "save_auto_update_check":
        state.settings = { ...state.settings, auto_update_check: args.enabled };
        return state.settings;
      case "check_update":
        return {
          offer: options.updateOffer
            ? { version: options.updateOffer, notes: "", pub_date: "2026-03-01T00:00:00Z", file: "x", sha256: "", size: 1, source: "github" }
            : null,
          github_unreachable: null,
        };
      case "load_snapshot":
        // the first load gets the initial snapshot; later loads pick up a newer one (peekSeq)
        if (state.loads++ > 0) {
          const before = state.seq;
          state.seq = Math.max(state.seq, state.peekSeq);
          if (state.seq > before) editing.ingest(); // a newer snapshot: the operator applied (or refused) what was sent
        }
        return snapshot();
      case "snapshot_info":
        return (({ seq, snapshot: name, published_at, path }) => ({ seq, snapshot: name, published_at, path }))(snapshot());
      case "peek_snapshot":
        return { seq: state.peekSeq, published_at: state.publishedAt };
      case "collection_counts":
        return counts();
      case "view_columns": {
        const meta: ViewMeta = {
          entity: args.entity,
          // B12: Projects has no partner count and no own role (so a saved filter on them is skipped there)
          columns: args.entity === "projects" ? COLUMNS.filter((c) => !["number_of_partners", "own_role"].includes(c.key)) : COLUMNS,
          user_fields: [
            { id: "f-pi", key: "pi", label: "PI", type: "text" },
            { id: "f-amount", key: "amount", label: "Amount (user)", type: "number" },
            { id: "f-due", key: "due_date", label: "Due date (user)", type: "date" },
            { id: "f-rst", key: "review_state", label: "Review state", type: "choice", team_key: "team_alpha" },
            { id: "f-bud", key: "budget_note", label: "Budget note", type: "text", team_key: "team_beta" },
            { id: "f-todo", key: "private_todo", label: "Private to-do", type: "text", owner_user: "Alice_Example" },
          ],
          total: data[args.entity as Entity].length,
        };
        return meta;
      }
      case "run_query":
        return run(args.request, args.withFacets, args.piMissing === true);
      case "get_record":
        return detail(args.entity, args.id);
      case "export_rows": {
        const ext = args.format === "csv" ? "csv" : "xlsx";
        const total = run({ ...args.request, page: 1, page_size: 1 }, false, args.piMissing === true).total;
        return {
          saved: `/Users/synthetic/Downloads/${args.request.entity}-20260315-1100-${total}rows.${ext}`,
          companion: ext === "csv" ? `/Users/synthetic/Downloads/${args.request.entity}-20260315-1100-${total}rows.txt` : null,
          rows: total,
        };
      }
      case "open_settings":
      case "open_about":
      case "create_subfolder":
        return null;
      case "write_test_changeset":
        return { id: "x", path: "/shared/inbox/tester/test.json" };
      default:
        return undefined;
    }
  }

  return { handler, calls, state, data, editing };
}

export type MockBackend = ReturnType<typeof createBackend>;

/** Browser/Playwright: install the mock and expose it on `window.__mock` for the tests. */
export function installMockBackend(options: MockOptions = {}): MockBackend {
  const backend = createBackend(options);
  mockIPC(backend.handler as never, { shouldMockEvents: true });
  (window as unknown as Record<string, unknown>).__mock = {
    ...backend,
    /** Next reload brings a newer snapshot in which the operator applied (or refused) what was sent. */
    deliver: (outcome: "applied" | "conflict" | "held" = "applied") => {
      backend.editing.sim.applyNext = outcome;
      backend.state.peekSeq = backend.state.seq + 1;
    },
    /** Next reload: the operator decided the held changes (B10). */
    deliverDecision: (r: { decision: "keep_held" | "keep_current" | "value"; value?: string | null }) => {
      backend.editing.sim.resolveNext = r;
      backend.state.peekSeq = backend.state.seq + 1;
    },
    emit: (event: string, payload?: unknown) => emit(event, payload),
  };
  return backend;
}
