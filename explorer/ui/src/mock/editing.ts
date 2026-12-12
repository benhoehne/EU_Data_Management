// Mock of the editing commands (B6 / B6a) with synthetic data. A small re-implementation of the
// core's behaviour that the screens depend on: typed validation, replace/revert of an unsent cell,
// queue states (queued -> sent -> applied | conflict), offline folder, overlapping candidates,
// merge history. It is never part of the production bundle (see main.ts).
import type {
  FieldScope,
  BulkOutcome,
  CandidateEntry, CandidateView,
  CandidateGroupEntry,
  ConflictView,
  EditField,
  EditState,
  Entity,
  EntityType,
  FieldDef,
  FieldType,
  MarkState,
  MatchKind,
  MergeView,
  Overlap,
  PeerListMark,
  PeerMark,
  PeerStatus,
  PeerValue,
  PendingCellMark,
  HeldOutcome,
  PendingItem,
  PendingSummary,
  RecordBrief,
  SendOutcome,
  Team,
  TeamView,
} from "../lib/types";
import type { AssignOutcome, RecordTeamInfo, TeamListMark, TeamListPeerMark } from "../lib/record-team";

export interface MockRecord {
  id: string;
  v: Record<string, string | number | null>;
}

type Data = Record<Entity, MockRecord[]>;

interface Entry {
  id: string;
  op: "set_value" | "define_field" | "add_choices" | "decide_match" | "create_match" | "undo_merge" | "set_team" | "assign_team";
  /** `set_team`: the team to join, `null` = leave. `assign_team`: the team of the record, `null` = release. */
  team?: string | null;
  state: "queued" | "sent" | "conflict";
  entity?: Entity;
  record?: string;
  field?: string;
  from?: string | null;
  to?: string | null;
  fieldDef?: FieldDef;
  choices?: string[];
  candidate?: string;
  decision?: "accept" | "reject";
  kind?: MatchKind;
  left?: string;
  right?: string;
  merge?: string;
  reason?: string;
  current?: { value: string | null; version: number; updated_by: string; updated_at: string };
  /** Set when a later ingest should end in a conflict instead of "applied". */
  willConflict?: boolean;
  /** B10: sent, and the operator holds it after a clash (stays "sent"). */
  held?: { other: string | null };
}

const SINGULAR: Record<Entity, EntityType> = { proposals: "proposal", projects: "project" };
const ENTITY_OF: Record<EntityType, Entity> = { proposal: "proposals", project: "projects" };

const PRIORITIES = ["low", "medium", "high"];

function def(id: string, entity: EntityType, key: string, label: string, type: FieldType, choices: string[] | null = null, team?: string, personalOwner?: string): FieldDef {
  return {
    id, entity_type: entity, key, label, field_type: type, is_match_key: key === "pi", choices, owner: "user", archived: false, pending: false,
    ...(team ? { team_key: team } : {}),
    ...(personalOwner ? { owner_user: personalOwner } : {}),
  };
}

// B9: two synthetic teams. "Bob Sample" is in both; the default mock user ("tester") is in none.
export const MOCK_TEAMS: { key: string; label: string; members: string[] }[] = [
  { key: "team_alpha", label: "Team Alpha", members: ["Alice Example", "Bob Sample"] },
  { key: "team_beta", label: "Team Beta", members: ["Bob Sample", "Carol Demo"] },
];

/** Twin of `explorer_core::teams::user_key`. */
const userKey = (name: string) => (name.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 40).replace(/^_+|_+$/g, "") || "user").toLowerCase();
export const teamsOfUser = (user: string): Team[] =>
  MOCK_TEAMS.filter((t) => t.members.some((m) => userKey(m) === userKey(user))).map(({ key, label }) => ({ key, label }));
/** B9a: the mock's personal field belongs to "Alice Example" (stored sanitised, like the app writes the author). */
export const MOCK_PERSONAL_OWNER = "Alice_Example";
export const sanitizeUser = (name: string) => name.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 40).replace(/^_+|_+$/g, "") || "user";
export const isMockOwner = (user: string) => userKey(MOCK_PERSONAL_OWNER) === userKey(user);
export const mockTeamViews = (user: string): TeamView[] =>
  MOCK_TEAMS.map((t) => ({ ...t, mine: t.members.some((m) => userKey(m) === userKey(user)) }));

export function baseFields(): FieldDef[] {
  const out: FieldDef[] = [];
  for (const e of ["proposal", "project"] as EntityType[]) {
    const s = e === "proposal" ? "p" : "q";
    out.push(def(`f-pi-${s}`, e, "pi", "PI", "text"));
    out.push(def(`f-amount-${s}`, e, "amount", "Amount (user)", "number"));
    out.push(def(`f-due-${s}`, e, "due_date", "Due date (user)", "date"));
    out.push(def(`f-prio-${s}`, e, "priority", "Priority", "choice", [...PRIORITIES]));
    out.push(def(`f-rev-${s}`, e, "reviewed", "Reviewed", "bool"));
    out.push(def(`f-contact-${s}`, e, "contact", "Contact person", "user"));
    out.push(def(`f-rst-${s}`, e, "review_state", "Review state", "choice", ["Draft", "In review", "Approved"], "team_alpha"));
    out.push(def(`f-bud-${s}`, e, "budget_note", "Budget note", "text", null, "team_beta"));
    out.push(def(`f-todo-${s}`, e, "private_todo", "Private to-do", "text", null, undefined, MOCK_PERSONAL_OWNER));
  }
  return out;
}

const COLUMN_OF: Record<string, string> = { pi: "field:pi", amount: "field:amount", due_date: "field:due_date", review_state: "field:review_state", budget_note: "field:budget_note" };

export function createEditing(opts: { data: Data; me: string; user?: () => string; calls: { cmd: string; args: unknown }[] }) {
  const { data } = opts;
  const fields = baseFields();
  const entries: Entry[] = [];
  /** C6: the last discarded conflict, for `undo_conflict_discard` (the core keeps the same in memory). */
  let lastRemoved: { at: number; entry: Entry } | null = null;
  const extra = new Map<string, string>(); // `${record}|${fieldId}` -> stored value of fields that are no table columns
  extra.set("p-00001|f-prio-p", "medium");
  extra.set("p-00001|f-contact-p", "Carla Contact");
  extra.set("p-00002|f-contact-p", "Dev Example");
  const versions = new Map<string, number>();
  let nextId = 1;
  const id = () => `e-${nextId++}`;
  const sim = {
    offline: false,
    applyNext: "applied" as "applied" | "conflict" | "held",
    /** B10: what the operator decided about held entries in the next snapshot. */
    resolveNext: null as null | { decision: "keep_held" | "keep_current" | "value"; value?: string | null },
    userFolderError: null as string | null, pickConflict: 0 };
  /** B10: the operator's decisions on held entries, shown once (what `dismiss_held_outcomes` clears). */
  let outcomes: HeldOutcome[] = [];
  const markState = (e: Entry): MarkState => (e.state === "sent" && e.held ? "held" : e.state === "queued" ? "queued" : e.state);

  /** D19: what other users sent (synthetic). `peerVersion` moves with every change so `refresh_peers` can say "changed". */
  interface PeerSeed { entity: Entity; rid: string; key: string; applied: PeerValue | null; held: PeerValue[] }
  const peers: PeerSeed[] = [];
  let peerVersion = 0;
  let peerSeen = -1;
  const peerSim = {
    add(seed: PeerSeed) {
      peers.push(seed);
      peerVersion++;
    },
    clear() {
      peers.length = 0;
      peerVersion++;
    },
  };
  const peerOf = (entity: Entity, rid: string, key: string): PeerMark | undefined => {
    const p = peers.find((x) => x.entity === entity && x.rid === rid && x.key === key);
    return p ? { applied: p.applied, held: p.held } : undefined;
  };
  function peerMarks(entity: Entity, rows: { id: string }[], columns: string[], own: PendingCellMark[]): PeerListMark[] {
    const out: PeerListMark[] = [];
    for (const row of rows) {
      for (const col of columns) {
        if (!col.startsWith("field:")) continue;
        const m = peerOf(entity, row.id, col.slice(6));
        if (m) out.push({ row: row.id, column: col, ...m });
      }
    }
    void own;
    return out;
  }
  function peerStatus(): PeerStatus {
    const changed = peerSeen !== peerVersion;
    peerSeen = peerVersion;
    return {
      changed,
      changes: peers.length,
      conflicts: peers.filter((p) => p.held.length).length,
      team_changes: peerTeams.length,
      team_conflicts: peerTeams.filter((p) => p.held.length).length,
      authors: [...new Set([...peers, ...peerTeams].flatMap((p) => [p.applied?.author, ...p.held.map((h) => h.author)].filter((a): a is string => !!a)))].sort(),
      files: peers.length,
      skipped: 0,
    };
  }

  /** The name in Settings (can change while the mock runs). */
  const user = () => opts.user?.() ?? opts.me;
  // B11: membership is mutable (an ingested `set_team` changes it); the lists start as the synthetic teams
  const memberLists = new Map<string, string[]>(MOCK_TEAMS.map((t) => [t.key, [...t.members]]));
  const snapshotTeams = (): string[] => MOCK_TEAMS.filter((t) => (memberLists.get(t.key) ?? []).some((m) => userKey(m) === userKey(user()))).map((t) => t.key);
  /** The newest queued or sent `set_team` that is not a conflict (twin of `teams::pending_team`). */
  const pendingTeam = (): { team: string | null } | undefined => {
    const live = entries.filter((e) => e.op === "set_team" && e.state !== "conflict");
    return live.length ? { team: live[live.length - 1].team ?? null } : undefined;
  };
  const isMember = (teamKey: string) => {
    const pending = pendingTeam();
    return pending ? pending.team === teamKey : snapshotTeams().includes(teamKey);
  };
  const teamViews = (): TeamView[] => MOCK_TEAMS.map((t) => ({ ...t, members: [...(memberLists.get(t.key) ?? [])], mine: snapshotTeams().includes(t.key) }));
  const teamStatus = () => {
    const current = snapshotTeams()[0] ?? null;
    const pending = pendingTeam();
    return { current, pending: !!pending, pending_team: pending?.team ?? null, effective: pending ? pending.team : current };
  };
  const knownNames = (): string[] => {
    const byKey = new Map<string, string>();
    for (const name of [...[...memberLists.values()].flat(), "anna"]) if (!byKey.has(userKey(name))) byKey.set(userKey(name), name);
    return [...byKey.values()].sort((a, b) => a.localeCompare(b));
  };
  /** Twin of `Editor::set_team`. */
  function setTeam(team: string | null): { outcome: string; entry_id?: string } {
    if (team !== null && !MOCK_TEAMS.some((t) => t.key === team)) throw `unknown team '${team}'`;
    const inSnapshot = snapshotTeams();
    const snapshotIsTarget = team === null ? inSnapshot.length === 0 : inSnapshot.length === 1 && inSnapshot[0] === team;
    const pending = pendingTeam();
    if (pending ? pending.team === team : snapshotIsTarget) return { outcome: "unchanged" };
    for (const stale of entries.filter((e) => e.op === "set_team" && e.state === "conflict")) entries.splice(entries.indexOf(stale), 1);
    const live = entries.filter((e) => e.op === "set_team");
    const last = entries[entries.length - 1];
    if (last && last.op === "set_team" && last.state === "queued") {
      if (live.length === 1 && snapshotIsTarget) {
        entries.splice(entries.indexOf(last), 1);
        return { outcome: "reverted" };
      }
      last.team = team;
      return { outcome: "replaced", entry_id: last.id };
    }
    const eid = id();
    entries.push({ id: eid, op: "set_team", state: "queued", team });
    return { outcome: "queued", entry_id: eid };
  }
  const teamLabel = (teamKey: string) => MOCK_TEAMS.find((t) => t.key === teamKey)?.label ?? teamKey;
  const isOwner = (d: FieldDef) => !!d.owner_user && userKey(d.owner_user) === userKey(user());
  /** Twin of `teams::field_scope`: undefined for a shared field. */
  function scopeOf(d: FieldDef): FieldScope | undefined {
    if (d.owner_user) return isOwner(d) ? "my_personal" : "others_personal";
    if (d.team_key) return isMember(d.team_key) ? "my_team" : "other_team";
    return undefined;
  }
  const mayChange = (d: FieldDef) => (d.owner_user ? isOwner(d) : !d.team_key || isMember(d.team_key));
  /** Same wording as the core (`Editor`) and the ingest. */
  function refuseUnlessMember(d: FieldDef) {
    if (d.owner_user && !isOwner(d)) throw `only ${d.owner_user} can change this personal field`;
    if (d.team_key && !isMember(d.team_key)) throw `only members of ${teamLabel(d.team_key)} can change this field`;
  }

  const recOf = (entity: Entity, rid: string) => data[entity].find((r) => r.id === rid);
  const brief = (entity: EntityType, rid: string): RecordBrief | null => {
    const r = recOf(ENTITY_OF[entity], rid);
    if (!r) return null;
    return {
      id: rid,
      entity_type: entity,
      acronym: String(r.v.acronym),
      title: String(r.v.title),
      source_number: String(r.v.source_number),
      status_code: (r.v.status_code as string) ?? null,
      call_identifier: String(r.v.call_identifier),
      pi: (r.v["field:pi"] as string) ?? null,
      merged_into: null,
    };
  };

  // ---- B14: the team of a proposal or project (twin of `record_team.rs` / `editing_view::record_team_infos`) ----
  // Synthetic snapshot: derived from the row index (not from the PRNG), so the older data stays as it was.
  // Proposals: index % 5 = 1 -> Team Alpha, 2 -> Team Beta, else unassigned. Projects: index % 7 = 0 -> own Team Beta,
  // else they inherit the team of the proposal with the same number (q-n -> p-n, the synthetic link).
  const ownTeams = new Map<string, string | null>(); // `${entity}|${id}` -> the record's own team in the snapshot
  data.proposals.forEach((r, i) => ownTeams.set(`proposals|${r.id}`, i % 5 === 1 ? "team_alpha" : i % 5 === 2 ? "team_beta" : null));
  data.projects.forEach((r, i) => ownTeams.set(`projects|${r.id}`, i % 7 === 0 ? "team_beta" : null));
  const linkedProposal = (rid: string) => `p-${rid.slice(2)}`;
  /** The own team of a record: the snapshot's, with the user's queued / sent assignments on top (`withQueue`). */
  function ownTeam(entity: Entity, rid: string, withQueue: boolean, skip?: Entry): string | null {
    if (withQueue) {
      const live = entries.filter((e) => e.op === "assign_team" && e.entity === entity && e.record === rid && e.state !== "conflict" && e !== skip);
      if (live.length) return live[live.length - 1].team ?? null;
    }
    return ownTeams.get(`${entity}|${rid}`) ?? null;
  }
  function effectiveTeam(entity: Entity, rid: string, withQueue: boolean, skip?: Entry): { key: string | null; inherited: boolean; from: string | null } {
    const own = ownTeam(entity, rid, withQueue, skip);
    if (own || entity === "proposals") return { key: own, inherited: false, from: null };
    const from = linkedProposal(rid);
    const inherited = recOf("proposals", from) ? ownTeam("proposals", from, withQueue) : null;
    return { key: inherited, inherited: inherited !== null, from: inherited ? from : null };
  }
  /** Write the three team cells of a record from the snapshot (what the query shows and filters on). */
  function writeTeamCells(entity: Entity, rid: string) {
    const r = recOf(entity, rid);
    if (!r) return;
    const e = effectiveTeam(entity, rid, false);
    r.v.assigned_team = e.key;
    r.v.assigned_team_label = e.key ? teamLabel(e.key) : null;
    r.v.assigned_team_inherited = e.inherited ? "yes" : "no";
  }
  const refreshTeamCells = () => {
    for (const entity of ["proposals", "projects"] as Entity[]) for (const r of data[entity]) writeTeamCells(entity, r.id);
  };
  const isMemberOf = (key: string) => isMember(key);
  /** Twin of `TeamWorld::decide` (no base version: the mock always works on the newest snapshot). */
  function decideTeam(entity: Entity, rid: string, target: string | null, skip?: Entry): { status: "applied" | "noop" | "conflict"; reason?: string } {
    if (target !== null && !MOCK_TEAMS.some((t) => t.key === target)) return { status: "conflict", reason: `unknown team '${target}'` };
    if (target === ownTeam(entity, rid, true, skip)) return { status: "noop", reason: "team already set" };
    const current = effectiveTeam(entity, rid, true, skip).key;
    if (target !== null && current === null && !isMemberOf(target)) {
      return { status: "conflict", reason: `only members of ${teamLabel(target)} can assign a record to that team` };
    }
    if (current !== null && !isMemberOf(current)) {
      return { status: "conflict", reason: `only members of ${teamLabel(current)} can reassign or release this record` };
    }
    return { status: "applied" };
  }
  const teamEntry = (entity: Entity, rid: string) =>
    [...entries].reverse().find((e) => e.op === "assign_team" && e.entity === entity && e.record === rid && e.state === "queued");
  const liveTeamEntry = (entity: Entity, rid: string) =>
    [...entries].reverse().find((e) => e.op === "assign_team" && e.entity === entity && e.record === rid);
  /** Twin of `editing_view::record_team_infos`. */
  function teamInfo(entity: Entity, rid: string): RecordTeamInfo {
    const eff = effectiveTeam(entity, rid, true);
    const own = ownTeam(entity, rid, true);
    const mark = liveTeamEntry(entity, rid);
    const peer = peerTeams.find((p) => p.entity === entity && p.rid === rid);
    const mine = teamViews().filter((t) => isMember(t.key)).map((t) => t.key);
    let may = true;
    let reason: string | null = null;
    let claimOnly = false;
    let allowed: string[] = [];
    let release = false;
    if (eff.key === null) {
      claimOnly = true;
      allowed = mine;
      may = mine.length > 0;
      reason = may ? null : "Join a team in Settings to assign records to it";
    } else if (isMember(eff.key)) {
      allowed = MOCK_TEAMS.map((t) => t.key).filter((k) => k !== eff.key);
      release = true;
    } else {
      may = false;
      reason = `Only members of ${teamLabel(eff.key)} can reassign or release this record`;
    }
    return {
      id: rid,
      entity_type: SINGULAR[entity],
      team_key: eff.key,
      team_label: eff.key ? teamLabel(eff.key) : null,
      inherited: eff.inherited,
      inherited_from: eff.from,
      own_team_key: own,
      pending: mark ? { entry_id: mark.id, state: markState(mark), team_key: mark.team ?? null } : null,
      peer: peer ? { applied: peer.applied, held: peer.held } : null,
      may_change: may,
      reason,
      claim_only: claimOnly,
      allowed_teams: allowed,
      can_release: release,
    };
  }
  /** Twin of `Editor::assign_teams` (partial: refused rows are reported, the rest is queued). */
  function assignTeams(entity: Entity, ids: string[], target: string | null): AssignOutcome {
    if (target !== null && !MOCK_TEAMS.some((t) => t.key === target)) throw `unknown team '${target}'`;
    for (const rid of ids) if (!recOf(entity, rid)) throw `unknown ${SINGULAR[entity]} ${rid}`;
    const out: AssignOutcome = { queued: 0, replaced: 0, reverted: 0, unchanged: 0, refused: [] };
    for (const rid of new Set(ids)) {
      for (const stale of entries.filter((e) => e.op === "assign_team" && e.entity === entity && e.record === rid && e.state === "conflict")) entries.splice(entries.indexOf(stale), 1);
      const unsent = teamEntry(entity, rid);
      const decision = decideTeam(entity, rid, target, unsent);
      if (decision.status === "conflict") out.refused.push({ entity_id: rid, reason: decision.reason ?? "" });
      else if (decision.status === "applied") {
        if (unsent) {
          unsent.team = target;
          out.replaced++;
        } else {
          entries.push({ id: id(), op: "assign_team", state: "queued", entity, record: rid, team: target, from: ownTeam(entity, rid, false) });
          out.queued++;
        }
      } else if (unsent) {
        entries.splice(entries.indexOf(unsent), 1);
        out.reverted++;
      } else out.unchanged++;
    }
    return out;
  }
  /** The rows' team marks and the cells the user's own queued assignments change (list overlay). */
  function teamOverlay(entity: Entity, rows: { id: string }[], columns: string[]): { pending: TeamListMark[]; peer: TeamListPeerMark[]; cell: (rid: string, key: string) => string | null | undefined } {
    const pending: TeamListMark[] = [];
    const peer: TeamListPeerMark[] = [];
    const shown = new Map<string, { key: string | null; inherited: boolean }>();
    if (columns.some((c) => c.startsWith("assigned_team"))) {
      for (const row of rows) {
        const mark = liveTeamEntry(entity, row.id);
        const p = peerTeams.find((x) => x.entity === entity && x.rid === row.id);
        if (mark) {
          pending.push({ row: row.id, entry_id: mark.id, state: markState(mark), team_key: mark.team ?? null });
          if (mark.state !== "conflict") shown.set(row.id, effectiveTeam(entity, row.id, true));
        }
        if (p) {
          peer.push({ row: row.id, applied: p.applied, held: p.held });
          if (p.applied && !(mark && mark.state !== "conflict")) shown.set(row.id, { key: p.applied.team_key, inherited: false });
        }
      }
    }
    const cell = (rid: string, key: string) => {
      const s = shown.get(rid);
      if (!s) return undefined;
      return key === "assigned_team" ? s.key : key === "assigned_team_label" ? (s.key ? teamLabel(s.key) : null) : s.inherited ? "yes" : "no";
    };
    return { pending, peer, cell };
  }
  /** Peers' unpublished team assignments (synthetic), seeded by the tests. */
  const peerTeams: { entity: Entity; rid: string; applied: { team_key: string | null; author: string; at: string } | null; held: { team_key: string | null; author: string; at: string }[] }[] = [];
  const peerTeamSim = {
    add(seed: (typeof peerTeams)[number]) {
      peerTeams.push(seed);
      peerVersion++;
    },
    clear() {
      peerTeams.length = 0;
      peerVersion++;
    },
  };
  refreshTeamCells();

  // ---- field helpers ----
  const allFields = () => [...fields, ...entries.filter((e) => e.op === "define_field").map((e) => ({ ...e.fieldDef!, pending: true }))];
  const withChoices = (d: FieldDef): FieldDef => {
    if (d.field_type !== "choice") return d;
    const extraChoices = entries.filter((e) => e.op === "add_choices" && e.field === d.id && e.state !== "conflict").flatMap((e) => e.choices ?? []);
    return { ...d, choices: [...(d.choices ?? []), ...extraChoices.filter((c) => !(d.choices ?? []).includes(c))] };
  };
  const fieldById = (fid: string) => {
    const d = allFields().find((f) => f.id === fid);
    return d ? withChoices(d) : undefined;
  };

  function stored(entity: Entity, rid: string, d: FieldDef): string | null {
    const r = recOf(entity, rid);
    if (!r) return null;
    const col = COLUMN_OF[d.key];
    if (col) {
      const v = r.v[col];
      return v === null || v === undefined ? null : String(v);
    }
    return extra.get(`${rid}|${d.id}`) ?? null;
  }
  const version = (rid: string, fid: string) => versions.get(`${rid}|${fid}`) ?? 0;
  function writeStored(entity: Entity, rid: string, d: FieldDef, value: string | null) {
    const r = recOf(entity, rid)!;
    const col = COLUMN_OF[d.key];
    if (col) r.v[col] = value === null ? null : d.field_type === "number" ? Number(value) : value;
    else if (value === null) extra.delete(`${rid}|${d.id}`);
    else extra.set(`${rid}|${d.id}`, value);
    versions.set(`${rid}|${d.id}`, version(rid, d.id) + 1);
  }

  function parse(d: FieldDef, input: string): string | null {
    const t = input.trim();
    if (t === "") return null;
    switch (d.field_type) {
      case "number":
        if (!/^[+-]?\d+(\.\d+)?$/.test(t)) throw "not a number (use digits and a decimal point, e.g. 1250.5)";
        return t;
      case "date":
        if (!/^\d{4}-\d{2}-\d{2}$/.test(t) || Number.isNaN(Date.parse(t))) throw "date must be YYYY-MM-DD";
        return t;
      case "bool":
        if (t !== "true" && t !== "false") throw "use true or false";
        return t;
      case "choice":
        if (!d.choices?.includes(t)) throw "value is not one of the field's choices";
        return t;
      default:
        return t;
    }
  }

  const liveCell = (rid: string, fid: string) =>
    entries.filter((e) => e.op === "set_value" && e.record === rid && e.field === fid);
  const markOf = (rid: string, fid: string) => {
    const list = liveCell(rid, fid);
    return [...list].reverse().find((e) => e.state !== "conflict") ?? list.at(-1) ?? null;
  };

  // ---- edit state ----
  function editState(entity: Entity, rid: string): EditState | null {
    if (!recOf(entity, rid)) return null;
    const et = SINGULAR[entity];
    const list: EditField[] = allFields()
      .filter((d) => d.entity_type === et && !d.archived)
      .sort((a, b) => Number(b.key === "pi") - Number(a.key === "pi") || a.key.localeCompare(b.key))
      .map((d0) => {
        const d = withChoices(d0);
        const value = d.pending ? null : stored(entity, rid, d);
        const m = markOf(rid, d.id);
        const pending = m ? { entry_id: m.id, state: markState(m), value: m.to ?? null, ...(m.held?.other ? { held_other: m.held.other } : {}) } : null;
        const effective = pending && pending.state !== "conflict" ? pending.value : value;
        // projects inherit a blank PI from a linked proposal (the synthetic link: q-n -> p-n)
        let inheritedValue: string | null = null;
        let inheritedFrom: string | null = null;
        if (entity === "projects" && d.key === "pi" && value === null && !m) {
          const n = rid.slice(2);
          const pr = recOf("proposals", `p-${n}`);
          const pv = pr?.v["field:pi"];
          if (typeof pv === "string" && pv) {
            inheritedValue = pv;
            inheritedFrom = `p-${n}`;
          }
        }
        const suggestions =
          d.field_type === "user"
            ? [...new Set([...extra.entries()].filter(([k]) => k.endsWith(`|${d.id}`)).map(([, v]) => v))]
            : [];
        return {
          field: d,
          value,
          version: version(rid, d.id),
          updated_by: version(rid, d.id) ? "anna" : null,
          updated_at: version(rid, d.id) ? "2026-03-02T09:12:00Z" : null,
          pending,
          effective,
          inherited_from: inheritedFrom,
          inherited_value: inheritedValue,
          suggestions,
          ...(d.team_key ? { team_label: teamLabel(d.team_key) } : {}),
          ...(d.team_key || d.owner_user ? { editable_by_me: mayChange(d), scope: scopeOf(d) } : {}),
          ...(!(pending && pending.state !== "conflict") && !d.pending && peerOf(entity, rid, d.key) ? { peer: peerOf(entity, rid, d.key) } : {}),
        };
      });
    return { id: rid, entity_type: et, redirected_from: null, fields: list, team: teamInfo(entity, rid) };
  }

  // ---- edits ----
  function setOne(entity: Entity, rid: string, fid: string, input: string): "queued" | "replaced" | "reverted" | "unchanged" {
    const d = fieldById(fid);
    if (!d) throw "unknown field";
    if (d.archived || d.owner !== "user") throw "this field cannot be edited";
    refuseUnlessMember(d);
    const to = parse(d, input);
    const existing = liveCell(rid, fid).filter((e) => e.state === "queued");
    const base = d.pending ? null : stored(entity, rid, d);
    const sent = liveCell(rid, fid).some((e) => e.state === "sent");
    if (existing.length) {
      const e = existing[existing.length - 1];
      if (to === base && !sent) {
        entries.splice(entries.indexOf(e), 1);
        return "reverted";
      }
      e.to = to;
      return "replaced";
    }
    if (to === base) return "unchanged";
    entries.push({ id: id(), op: "set_value", state: "queued", entity, record: rid, field: fid, from: base, to });
    return "queued";
  }

  function setMany(entity: Entity, ids: string[], fid: string, input: string): BulkOutcome {
    const d = fieldById(fid);
    if (!d) throw "unknown field";
    parse(d, input); // all or nothing: validate before queueing anything
    const out: BulkOutcome = { queued: 0, replaced: 0, reverted: 0, unchanged: 0 };
    for (const rid of ids) out[setOne(entity, rid, fid, input)]++;
    return out;
  }

  // ---- candidates ----
  const candidateDefs: { id: string; kind: MatchKind; l: string; r: string; score: number; status: string }[] = [];
  {
    const pid = (n: number) => `p-${String(n).padStart(5, "0")}`;
    const push = (kind: MatchKind, i: number, l: string, r: string, score: number) =>
      candidateDefs.push({ id: `c-${kind}-${i}`, kind, l, r, score: Math.round(score * 100) / 100, status: "open" });
    // all ids stay below 30 so the small unit-test dataset has every record
    for (let i = 0; i < 6; i++) push("same_proposal", i, pid(1 + i * 2), pid(2 + i * 2), 0.95 - i * 0.04);
    for (let i = 0; i < 4; i++) push("duplicate", i, pid(14 + i * 2), pid(15 + i * 2), 0.9 - i * 0.04);
    // the first resubmission shares p-00001 with the first same_proposal, the first proposal_project p-00002 with it
    push("resubmission", 0, pid(1), pid(3), 0.71);
    for (let i = 1; i < 5; i++) push("resubmission", i, pid(20 + i * 2), pid(21 + i * 2), 0.6 - i * 0.03);
    push("proposal_project", 0, pid(2), "q-00001", 0.8);
    for (let i = 1; i < 3; i++) push("proposal_project", i, pid(5 + i), `q-${String(i + 1).padStart(5, "0")}`, 0.7 - i * 0.05);
  }
  const SIGNALS: Record<MatchKind, { name: string; value: unknown }[]> = {
    same_proposal: [{ name: "title_similarity", value: 0.93 }, { name: "call_equal", value: true }],
    duplicate: [{ name: "pi_equal", value: true }, { name: "title_similarity", value: 0.88 }],
    resubmission: [{ name: "pi_equal", value: true }, { name: "acronym_similarity", value: 0.7 }],
    proposal_project: [{ name: "number_equal", value: false }, { name: "acronym_equal", value: true }],
  };
  const KINDS: MatchKind[] = ["same_proposal", "duplicate", "resubmission", "proposal_project"];
  const merging = (k: MatchKind) => k === "same_proposal" || k === "duplicate";
  const EFFECT: Record<MatchKind, string> = {
    same_proposal: "Merge into one record",
    duplicate: "Merge into one record",
    resubmission: "Link as resubmission",
    proposal_project: "Link proposal and project",
  };
  const status = (cid: string) => candidateDefs.find((c) => c.id === cid)!.status;

  function entry(c: (typeof candidateDefs)[number]): CandidateEntry {
    const dec = entries.filter((e) => e.op === "decide_match" && e.candidate === c.id && e.state !== "conflict").at(-1);
    const pending = dec ? { entry_id: dec.id, decision: dec.decision!, sent: dec.state === "sent" } : null;
    return {
      id: c.id,
      kind: c.kind,
      status: c.status,
      score: c.score,
      evidence: {},
      signals: SIGNALS[c.kind],
      left: brief("proposal", c.l),
      right: brief(c.kind === "proposal_project" ? "project" : "proposal", c.r),
      already_merged: false,
      decided_by: null,
      pending,
      created_by_user: false,
      merges: merging(c.kind),
      effect: EFFECT[c.kind],
      overlaps: [],
    };
  }

  function overlapsOf(kind: MatchKind, left: string, right: string, own?: string): Overlap[] {
    if (!merging(kind)) return [];
    return candidateDefs
      .filter((o) => o.status === "open" && o.id !== own && [o.l, o.r].some((x) => x === left || x === right))
      .map((o) => {
        const shared = [o.l, o.r].find((x) => x === left || x === right)!;
        const rest = shared === o.l ? o.r : o.l;
        const e = entry(o);
        return {
          candidate_id: o.id,
          kind: o.kind,
          score: o.score,
          shared: brief("proposal", shared),
          other: brief(o.kind === "proposal_project" && rest === o.r ? "project" : "proposal", rest),
          accept_queued: e.pending?.decision === "accept",
        };
      });
  }

  // the reconcile view carries the plain candidate: no merges / effect / overlaps
  function plainCandidate(c: CandidateEntry): CandidateView {
    const { merges: _m, effect: _e, overlaps: _o, ...plain } = c;
    return plain;
  }

  function candidates(): CandidateGroupEntry[] {
    return KINDS.map((kind) => ({
      kind,
      candidates: candidateDefs
        .filter((c) => c.kind === kind && c.status === "open")
        .sort((a, b) => b.score - a.score)
        .map((c) => ({ ...entry(c), overlaps: overlapsOf(c.kind, c.l, c.r, c.id) })),
    }));
  }

  // ---- merges ----
  const merges: { id: string; survivor: string; merged: string; by: string; at: string; undone: boolean; candidate: string | null }[] = [
    { id: "m-1", survivor: "p-00010", merged: "p-00011", by: "anna", at: "2026-03-10T09:00:00Z", undone: false, candidate: null },
    { id: "m-2", survivor: "p-00012", merged: "p-00013", by: "bob", at: "2026-03-01T09:00:00Z", undone: true, candidate: null },
  ];
  function mergeViews(includeUndone: boolean): MergeView[] {
    return merges
      .filter((m) => includeUndone || !m.undone)
      .map((m) => ({
        id: m.id,
        entity_type: "proposal" as EntityType,
        survivor: brief("proposal", m.survivor),
        merged: brief("proposal", m.merged),
        candidate_id: m.candidate,
        merged_by: m.by,
        merged_at: m.at,
        undone_at: m.undone ? "2026-03-12T09:00:00Z" : null,
        undone_by: m.undone ? "alice" : null,
      }));
  }

  // ---- summary ----
  function describe(e: Entry): PendingItem {
    const rec = e.record && e.entity ? brief(SINGULAR[e.entity], e.record) : null;
    const name = (r: RecordBrief | null, fb: string) => r?.acronym ?? fb;
    let text = "";
    switch (e.op) {
      case "set_value":
        text = `${fieldById(e.field!)?.label ?? "Field"} of ${name(rec, e.record!)}: ${e.from ?? "(blank)"} → ${e.to ?? "(blank)"}`;
        break;
      case "define_field":
        text = `New field “${e.fieldDef!.label}” (${e.fieldDef!.field_type}, ${ENTITY_OF[e.fieldDef!.entity_type]})`;
        break;
      case "add_choices":
        text = `Add to ${fieldById(e.field!)?.label}: ${(e.choices ?? []).join(", ")}`;
        break;
      case "decide_match": {
        const c = candidateDefs.find((x) => x.id === e.candidate)!;
        text = `${e.decision === "accept" ? "Accept" : "Reject"} match of ${name(brief("proposal", c.l), c.l)} and ${name(brief("proposal", c.r), c.r)}`;
        break;
      }
      case "create_match":
        text = `${EFFECT[e.kind!]}: ${name(brief("proposal", e.left!), e.left!)} and ${e.right}`;
        break;
      case "set_team":
        text = e.team ? `Join team ${teamLabel(e.team)}` : "Leave your team";
        break;
      case "assign_team":
        text = e.team ? `Team of ${name(rec, e.record!)}: ${teamLabel(e.team)}` : `Release the team of ${name(rec, e.record!)}`;
        break;
      case "undo_merge": {
        const m = merges.find((x) => x.id === e.merge)!;
        text = `Undo merge of ${name(brief("proposal", m.merged), m.merged)} into ${name(brief("proposal", m.survivor), m.survivor)}`;
        break;
      }
    }
    return {
      id: e.id,
      state: e.state === "queued" ? "unsent" : e.held ? "held" : e.state,
      ...(e.held?.other ? { held_other: e.held.other } : {}),
      op: e.op,
      text,
      record: rec,
      queued_at: "2026-12-11T11:00:00Z",
      changeset_id: e.state === "sent" ? "cs-1" : null,
      can_discard: e.state === "queued",
    };
  }
  function summary(): PendingSummary {
    const items = entries.map(describe);
    const n = (s: string) => items.filter((i) => i.state === s).length;
    return { unsent: n("unsent"), sent: n("sent"), held: n("held"), conflicts: n("conflict"), items, outcomes: structuredClone(outcomes), queue_error: null };
  }

  // ---- ingest simulation (a newer snapshot arrives) ----
  function ingest() {
    for (const e of [...entries].filter((x) => x.state === "sent")) {
      if (e.held) {
        const r = sim.resolveNext;
        if (!r) continue; // still waiting for the operator
        entries.splice(entries.indexOf(e), 1);
        const f = fieldById(e.field!)!;
        const now = r.decision === "keep_held" ? (e.to ?? null) : r.decision === "value" ? (r.value ?? null) : stored(e.entity!, e.record!, f);
        if (r.decision !== "keep_current") writeStored(e.entity!, e.record!, f, now);
        outcomes.push({ id: `o-${outcomes.length + 1}`, text: describe(e).text, decision: r.decision, resolved_value: now, other_author: e.held.other, noticed_at: "2026-12-12T09:00:00Z" });
        continue;
      }
      if (sim.applyNext === "held" && e.op === "set_value") {
        e.held = { other: "bob" };
        continue;
      }
      if (e.willConflict || sim.applyNext === "conflict") {
        e.state = "conflict";
        e.reason = e.op === "set_value" ? "value was changed by someone else (version 2, expected 1)" : e.op === "set_team" ? `unknown team '${e.team}'` : e.op === "assign_team" ? "only members of Team Beta can reassign or release this record" : "candidate is already superseded";
        if (e.op === "set_value") e.current = { value: "Changed by Bob", version: 2, updated_by: "bob", updated_at: "2026-12-11T10:00:00Z" };
        continue;
      }
      entries.splice(entries.indexOf(e), 1);
      if (e.op === "set_team") {
        // one team at a time: every membership of the user goes, then the new one is added (as written by the app)
        for (const [key, list] of memberLists) memberLists.set(key, list.filter((m) => userKey(m) !== userKey(user())));
        if (e.team) memberLists.set(e.team, [...(memberLists.get(e.team) ?? []), sanitizeUser(user())]);
      }
      if (e.op === "set_value") writeStored(e.entity!, e.record!, fieldById(e.field!)!, e.to ?? null);
      if (e.op === "assign_team") {
        ownTeams.set(`${e.entity}|${e.record}`, e.team ?? null);
        refreshTeamCells(); // a proposal's team is also what its project inherits
      }
      if (e.op === "define_field") fields.push({ ...e.fieldDef!, pending: false });
      if (e.op === "add_choices") {
        const d = fields.find((f) => f.id === e.field);
        if (d) d.choices = [...(d.choices ?? []), ...(e.choices ?? []).filter((c) => !(d.choices ?? []).includes(c))];
      }
      if (e.op === "decide_match") {
        const c = candidateDefs.find((x) => x.id === e.candidate)!;
        c.status = e.decision === "accept" ? "accepted" : "rejected";
        if (e.decision === "accept" && merging(c.kind)) {
          candidateDefs.filter((o) => o.status === "open" && [o.l, o.r].some((x) => x === c.l || x === c.r)).forEach((o) => (o.status = "superseded"));
          merges.unshift({ id: `m-${merges.length + 1}`, survivor: c.l, merged: c.r, by: user(), at: "2026-12-11T11:30:00Z", undone: false, candidate: c.id });
        }
      }
      if (e.op === "undo_merge") {
        const m = merges.find((x) => x.id === e.merge);
        if (m) m.undone = true;
      }
    }
    sim.applyNext = "applied";
    sim.resolveNext = null;
  }

  function conflicts(): ConflictView[] {
    return entries
      .filter((e) => e.state === "conflict")
      .map((e): ConflictView => {
        const rec = e.record && e.entity ? brief(SINGULAR[e.entity], e.record) : null;
        const kindMap = { set_value: "set_value", define_field: "define_field", add_choices: "add_choices", decide_match: "decide_match", create_match: "create_match", undo_merge: "undo_merge", set_team: "set_team", assign_team: "assign_team" } as const;
        const cand = e.candidate ? candidateDefs.find((c) => c.id === e.candidate) : null;
        return {
          entry_id: e.id,
          kind: kindMap[e.op],
          origin: "ingest",
          reason: e.reason ?? "not applied",
          changeset_id: "cs-1",
          detected_at: "2026-12-11T10:30:00Z",
          record: rec,
          field: e.field ? (fieldById(e.field) ?? null) : null,
          base: e.from ?? null,
          yours: e.to ?? null,
          current: e.current ?? null,
          candidate: cand ? plainCandidate(entry(cand)) : null,
          decision: e.decision ?? null,
          // a team refusal can only be discarded (the core does not offer "re-apply" to a non-member)
          actions: e.op === "set_value" && !(fieldById(e.field!) && !mayChange(fieldById(e.field!)!)) ? ["reapply_on_current", "discard"] : ["discard"],
        };
      });
  }

  function pendingMarks(entity: Entity, rows: { id: string }[], columns: string[]): PendingCellMark[] {
    const out: PendingCellMark[] = [];
    for (const row of rows) {
      for (const col of columns) {
        if (!col.startsWith("field:")) continue;
        const d = allFields().find((f) => f.entity_type === SINGULAR[entity] && f.key === col.slice(6));
        if (!d) continue;
        const m = markOf(row.id, d.id);
        if (m) out.push({ row: row.id, column: col, entry_id: m.id, state: markState(m), value: m.to ?? null, ...(m.held?.other ? { held_other: m.held.other } : {}) });
      }
    }
    return out;
  }

  /** Effective PI of a record (pending counted); used by "PI missing". */
  function effectivePi(entity: Entity, rid: string): string | null {
    const d = allFields().find((f) => f.entity_type === SINGULAR[entity] && f.key === "pi")!;
    const m = markOf(rid, d.id);
    const v = m && m.state !== "conflict" ? (m.to ?? null) : stored(entity, rid, d);
    if (v && v.trim()) return v;
    if (entity === "projects" && !m) {
      const p = recOf("proposals", `p-${rid.slice(2)}`)?.v["field:pi"]; // inherited from the linked proposal
      return typeof p === "string" && p ? p : null;
    }
    return null;
  }

  function handle(cmd: string, args: any): unknown | undefined {
    switch (cmd) {
      case "pending_summary":
        return summary();
      case "dismiss_held_outcomes": {
        const n = outcomes.length;
        outcomes = [];
        return n;
      }
      case "refresh_peers":
        if (args.force) peerSeen = -1;
        return peerStatus();
      case "discard_pending": {
        for (const eid of args.ids as string[]) {
          const e = entries.find((x) => x.id === eid);
          if (!e) throw "This change is not in the queue any more.";
          if (e.state !== "queued") throw "Only changes that were not sent yet can be discarded.";
        }
        for (const eid of args.ids as string[]) entries.splice(entries.findIndex((x) => x.id === eid), 1);
        return args.ids.length;
      }
      case "send_changes": {
        const queued = entries.filter((e) => e.state === "queued");
        if (sim.offline) return { files: 0, operations: 0, offline: true, message: "shared folder not found: /Users/synthetic/OneDrive-Example/Team", remaining: queued.length } satisfies SendOutcome;
        queued.forEach((e) => (e.state = "sent"));
        return { files: queued.length ? 1 : 0, operations: queued.length, offline: false, message: null, remaining: 0 } satisfies SendOutcome;
      }
      case "edit_state":
        return editState(args.entity, args.id);
      case "set_field_value": {
        const outcome = setOne(args.entity, args.id, args.fieldId, args.input);
        const e = liveCell(args.id, args.fieldId).at(-1);
        return outcome === "queued" || outcome === "replaced" ? { outcome, entry_id: e?.id ?? "" } : { outcome };
      }
      case "set_field_values":
        return setMany(args.entity, args.ids, args.fieldId, args.input);
      case "set_pi": {
        const d = allFields().find((f) => f.entity_type === SINGULAR[args.entity as Entity] && f.key === "pi")!;
        return setMany(args.entity, args.ids, d.id, args.text);
      }
      case "pi_suggestion_list": {
        const q = String(args.input).trim().toLowerCase();
        const counts = new Map<string, number>();
        for (const r of data[args.entity as Entity as Entity]) {
          const v = effectivePi(args.entity, r.id);
          if (v) counts.set(v, (counts.get(v) ?? 0) + 1);
        }
        return [...counts]
          .filter(([v]) => !q || v.toLowerCase().split(" ").some((w) => q.split(" ").every((p) => w.startsWith(p) || v.toLowerCase().includes(p))))
          .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
          .slice(0, 8)
          .map(([value, count]) => ({ value, count, variants: [] }));
      }
      case "list_conflicts":
        return conflicts();
      case "undo_conflict_discard": {
        if (!lastRemoved) throw "there is nothing to undo";
        entries.splice(Math.min(lastRemoved.at, entries.length), 0, lastRemoved.entry);
        const id = lastRemoved.entry.id;
        lastRemoved = null;
        return [id];
      }
      case "resolve_pending_conflict": {
        const e = entries.find((x) => x.id === args.entryId);
        if (!e || e.state !== "conflict") throw "this entry is not a conflict";
        if (args.action === "discard") {
          lastRemoved = { at: entries.indexOf(e), entry: e };
          entries.splice(entries.indexOf(e), 1);
          return "discarded";
        }
        if (e.op !== "set_value") throw "only edits of a value can be re-applied; discard this change instead";
        e.state = "queued";
        e.from = e.current?.value ?? null;
        e.current = undefined;
        e.reason = undefined;
        e.willConflict = false;
        return "requeued";
      }
      case "assign_team":
        return assignTeams(args.entity, args.ids, args.teamKey ?? null);
      case "record_team_info":
        return (args.ids as string[]).map((rid) => {
          if (!recOf(args.entity, rid)) throw `unknown ${SINGULAR[args.entity as Entity]} ${rid}`;
          return teamInfo(args.entity, rid);
        });
      case "list_teams":
        return teamViews();
      case "my_teams":
        return teamViews().filter((t) => t.mine).map(({ key, label }) => ({ key, label }));
      case "list_known_names":
        return knownNames();
      case "team_status":
        return teamStatus();
      case "set_team":
        return setTeam(args.teamKey ?? null);
      case "list_fields":
        return allFields().map(withChoices).map((d) => (scopeOf(d) ? { ...d, scope: scopeOf(d) } : d));
      case "define_field": {
        const ets = (args.entities as Entity[]).map((e) => SINGULAR[e]);
        if (args.personal && args.team) throw "a field cannot be both personal and a team field";
        if (args.team) {
          if (!MOCK_TEAMS.some((t) => t.key === args.team)) throw `unknown team '${args.team}'`;
          if (!isMember(args.team)) throw `only members of ${teamLabel(args.team)} can change this field`;
        }
        if (!ets.length) throw "choose proposals, projects or both";
        if (!/^[a-z][a-z0-9_]{0,63}$/.test(args.key)) throw "the key must start with a letter and use a-z, 0-9 and _ (64 characters at most)";
        for (const et of ets) {
          // the core's wording; the ingest's "key 'x' already exists as a personal field of alice" only comes back as a conflict
          if (allFields().some((f) => f.entity_type === et && f.key === args.key)) throw `a field with the key '${args.key}' already exists`;
        }
        if (args.fieldType === "choice" && !(args.choices ?? []).filter((c: string) => c.trim()).length) throw "a choice field needs at least one value";
        return ets.map((et) => {
          const fid = `f-new-${args.key}-${et}`;
          entries.push({
            id: id(),
            op: "define_field",
            state: "queued",
            fieldDef: { ...def(fid, et, args.key, args.label, args.fieldType, args.fieldType === "choice" ? (args.choices as string[]).map((c) => c.trim()).filter(Boolean) : null, args.team ?? undefined, args.personal ? sanitizeUser(user()) : undefined), pending: true },
          });
          return fid;
        });
      }
      case "add_choices": {
        const d = fieldById(args.fieldId);
        if (!d || d.field_type !== "choice") throw "only choice fields have choices";
        refuseUnlessMember(d);
        const fresh = [...new Set((args.values as string[]).map((v) => v.trim()).filter((v) => v && !d.choices?.includes(v)))];
        if (!(args.values as string[]).some((v) => v.trim())) throw "enter at least one value";
        if (fresh.length) entries.push({ id: id(), op: "add_choices", state: "queued", field: args.fieldId, choices: fresh });
        return fresh;
      }
      case "list_candidates":
        return candidates();
      case "decide_candidate": {
        const c = candidateDefs.find((x) => x.id === args.candidateId);
        if (!c) throw "unknown candidate";
        if (c.status !== "open") throw `candidate is already ${c.status}`;
        const mine = entries.find((e) => e.op === "decide_match" && e.candidate === c.id && e.state !== "conflict");
        if (mine && mine.state !== "queued") throw "a decision for this candidate was already sent";
        if (mine) {
          mine.decision = args.decision;
          return mine.id;
        }
        const eid = id();
        entries.push({ id: eid, op: "decide_match", state: "queued", candidate: c.id, decision: args.decision });
        return eid;
      }
      case "pair_overlaps":
        return overlapsOf(args.kind, args.leftId, args.rightId);
      case "create_manual_match": {
        if (args.leftId === args.rightId) throw "a record cannot be matched with itself (or with one it was merged into)";
        const eid = id();
        entries.push({ id: eid, op: "create_match", state: "queued", kind: args.kind, left: args.leftId, right: args.rightId });
        return eid;
      }
      case "merge_history":
        return mergeViews(args.includeUndone);
      case "undo_merge": {
        const m = merges.find((x) => x.id === args.mergeId);
        if (!m) throw "unknown merge";
        if (m.undone) throw "this merge was already undone";
        const eid = id();
        entries.push({ id: eid, op: "undo_merge", state: "queued", merge: m.id });
        return eid;
      }
      default:
        return undefined;
    }
  }

  return { handle, sim, isMember, isSnapshotMember: (teamKey: string) => snapshotTeams().includes(teamKey), peerSim, peerTeamSim, peerMarks, teamOverlay, entries, ingest, pendingMarks, effectivePi, summary, candidateDefs, openCandidates: () => candidateDefs.filter((c) => c.status === "open").length };
}

export type MockEditing = ReturnType<typeof createEditing>;
