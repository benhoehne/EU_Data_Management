import { describe, expect, it } from "vitest";
import shapes from "./lib/ipc-shapes.json";
import { createBackend } from "./mock/backend";

const keys = (o: object) => Object.keys(o).sort();

// The same key lists are checked against the real serialisation in
// explorer-core/tests/view_detail.rs, so the mock the UI tests run on cannot drift from the backend.
describe("mock backend shapes equal the real IPC shapes", () => {
  const backend = createBackend({ proposals: 20, projects: 3 });
  const request = {
    entity: "proposals", search: "", multi: [{ key: "status_code", values: ["Submitted"] }], contains: [],
    ranges: [], sort: null, direction: null, page: 1, page_size: 200, columns: ["acronym", "total_cost"],
  };

  it("query result", () => {
    const r = backend.handler("run_query", { request, withFacets: true }) as any;
    expect(keys(r)).toEqual(shapes.QueryAnswer);
    expect(keys(r.rows[0])).toEqual(shapes.Row);
    expect(keys(r.chips[0])).toEqual(shapes.FilterChip);
    expect(keys(r.facets[0])).toEqual(shapes.Facet);
    expect(keys(r.facets[0].items[0])).toEqual(shapes.FacetItem);
  });

  it("view meta and counts", () => {
    const m = backend.handler("view_columns", { entity: "proposals" }) as any;
    expect(keys(m)).toEqual(shapes.ViewMeta);
    expect(keys(m.columns[0])).toEqual(shapes.Column);
    expect(keys(m.user_fields[0])).toEqual(shapes.UserFieldDef);
    expect(keys(backend.handler("collection_counts", {}) as object)).toEqual(shapes.Counts);
  });

  it("record detail", () => {
    const id = (backend.handler("run_query", { request, withFacets: false }) as any).rows[0].id;
    const d = backend.handler("get_record", { entity: "proposals", id }) as any;
    expect(keys(d)).toEqual(shapes.RecordDetail);
    expect(keys(d.fields[0])).toEqual(shapes.DetailField);
    expect(keys(d.partners[0])).toEqual(shapes.Partner);
    expect(keys(d.history[0])).toEqual(shapes.HistoryEntry);
    expect(keys(d.links[0])).toEqual(shapes.LinkedRecord);
    expect(keys(d.acronyms[0])).toEqual(shapes.AcronymEntry);
    expect(keys(d.user_fields[0])).toEqual(shapes.UserFieldValue);
  });
});

describe("mock backend editing shapes equal the real IPC shapes (B6)", () => {
  const backend = createBackend({ proposals: 30, projects: 5 });
  const call = (cmd: string, args: object = {}) => backend.handler(cmd, args) as any;
  // the same list is checked against the real serialisation in explorer-core/tests/ipc_editing.rs
  // and src-tauri/src/edits.rs
  const state = call("edit_state", { entity: "proposals", id: "p-00001" });
  const text = state.fields.find((f: any) => f.field.key === "pi");

  it("edit state", () => {
    const optional = shapes._optional.EditState;
    expect(keys(state).filter((k) => !optional.includes(k))).toEqual(shapes.EditState);
    expect(keys(text)).toEqual(shapes.EditField);
    expect(keys(text.field)).toEqual(shapes.FieldDef);
  });

  it("pending queue after an edit", () => {
    call("set_field_value", { entity: "proposals", id: "p-00001", fieldId: text.field.id, input: "Zed Test" });
    const answer = call("run_query", {
      request: { entity: "proposals", search: "", multi: [], contains: [], ranges: [], sort: null, direction: null, page: 1, page_size: 200, columns: ["acronym", "field:pi"] },
      withFacets: false,
      piMissing: false,
    });
    expect(keys(answer.pending[0])).toEqual(shapes.PendingCellMark);
    const summary = call("pending_summary");
    expect(keys(summary)).toEqual(shapes.PendingSummary);
    expect(keys(summary.items[0])).toEqual(shapes.PendingItem);
    expect(keys(summary.items[0].record)).toEqual(shapes.RecordBrief);
    const after = call("edit_state", { entity: "proposals", id: "p-00001" });
    expect(keys(after.fields[0].pending)).toEqual(shapes.PendingMark);
    expect(keys(call("send_changes"))).toEqual(shapes.SendOutcome);
  });

  it("conflicts", () => {
    backend.editing.sim.applyNext = "conflict";
    backend.state.peekSeq = backend.state.seq + 1;
    call("load_snapshot");
    call("load_snapshot");
    const c = call("list_conflicts");
    expect(keys(c[0])).toEqual(shapes.ConflictView);
    expect(keys(c[0].current)).toEqual(shapes.CurrentValue);
    expect(c[0].actions).toEqual(["reapply_on_current", "discard"]);
  });

  it("candidates, merges, suggestions", () => {
    const groups = call("list_candidates");
    expect(keys(groups[0])).toEqual(shapes.CandidateGroupEntry);
    expect(keys(groups[0].candidates[0])).toEqual(shapes.CandidateEntry);
    expect(keys(groups[0].candidates[0].signals[0])).toEqual(shapes.Signal);
    expect(keys(groups[0].candidates[0].overlaps[0])).toEqual(shapes.Overlap);
    call("decide_candidate", { candidateId: groups[0].candidates[0].id, decision: "accept" });
    const decided = call("list_candidates")[0].candidates.find((c: any) => c.pending);
    expect(keys(decided.pending)).toEqual(shapes.PendingDecision);
    expect(keys(call("merge_history", { includeUndone: true })[0])).toEqual(shapes.MergeView);
    expect(keys(call("pi_suggestion_list", { entity: "proposals", input: "" })[0])).toEqual(shapes.PiSuggestion);
  });
});

// B9: the optional keys of a team field. They are absent for a global field and present for a team
// field; both variants are pinned (the same lists are checked against the real serialisation in
// explorer-core/tests/ipc_teams.rs), so the tests no longer pass only while the first element is global.
describe("mock backend team shapes equal the real IPC shapes (B9)", () => {
  const backend = createBackend({ proposals: 30, projects: 5 });
  const call = (cmd: string, args: object = {}) => backend.handler(cmd, args) as any;
  const byKey = (list: any[], key: string) => list.find((x) => x.key === key);

  it("columns and field definitions carry team_key only for team fields", () => {
    const m = call("view_columns", { entity: "proposals" });
    expect(keys(byKey(m.columns, "field:review_state"))).toEqual(shapes.ColumnTeam);
    expect(keys(byKey(m.columns, "field:pi"))).toEqual(shapes.Column);
    expect(keys(byKey(m.user_fields, "review_state"))).toEqual(shapes.UserFieldDefTeam);
    expect(keys(byKey(m.user_fields, "pi"))).toEqual(shapes.UserFieldDef);
  });

  it("record detail and edit state, as a member and as a non-member", () => {
    for (const [user, editable] of [["Alice Example", true], ["tester", false]] as const) {
      backend.state.settings.user = user;
      const d = call("get_record", { entity: "proposals", id: "p-00001" });
      const team = byKey(d.user_fields, "review_state");
      expect(keys(team)).toEqual(shapes.UserFieldValueTeam);
      expect(team.editable_by_me).toBe(editable);
      expect(keys(byKey(d.user_fields, "pi"))).toEqual(shapes.UserFieldValue);
      const state = call("edit_state", { entity: "proposals", id: "p-00001" });
      const field = state.fields.find((f: any) => f.field.key === "review_state");
      expect(keys(field)).toEqual(shapes.EditFieldTeam);
      expect(keys(field.field)).toEqual(shapes.FieldDefTeam);
      expect(field.editable_by_me).toBe(editable);
      const global = state.fields.find((f: any) => f.field.key === "pi");
      expect(keys(global)).toEqual(shapes.EditField);
      expect(keys(global.field)).toEqual(shapes.FieldDef);
    }
  });

  // B9a: personal fields add owner_user (always) and scope / editable_by_me (user known)
  it("personal fields carry owner_user and scope, as the owner and as somebody else", () => {
    const m = call("view_columns", { entity: "proposals" });
    expect(keys(byKey(m.columns, "field:private_todo"))).toEqual(shapes.ColumnPersonal);
    expect(keys(byKey(m.user_fields, "private_todo"))).toEqual(shapes.UserFieldDefPersonal);
    for (const [user, scope, editable] of [["Alice Example", "my_personal", true], ["Bob Sample", "others_personal", false]] as const) {
      backend.state.settings.user = user;
      const d = call("get_record", { entity: "proposals", id: "p-00001" });
      const todo = byKey(d.user_fields, "private_todo");
      expect(keys(todo)).toEqual(shapes.UserFieldValuePersonal);
      expect([todo.scope, todo.editable_by_me]).toEqual([scope, editable]);
      expect(byKey(d.user_fields, "review_state").scope).toBeDefined();
      const state = call("edit_state", { entity: "proposals", id: "p-00001" });
      const field = state.fields.find((f: any) => f.field.key === "private_todo");
      expect(keys(field)).toEqual(shapes.EditFieldPersonal);
      expect(keys(field.field)).toEqual(shapes.FieldDefPersonal);
      expect([field.scope, field.editable_by_me]).toEqual([scope, editable]);
      const list = call("list_fields");
      expect(keys(byKey(list, "private_todo"))).toContain("scope");
      expect(keys(list.find((f: any) => f.key === "private_todo"))).toEqual(shapes.FieldDefPersonalScoped);
      expect(keys(list.find((f: any) => f.key === "review_state"))).toEqual(shapes.FieldDefTeamScoped);
      expect(keys(list.find((f: any) => f.key === "pi"))).toEqual(shapes.FieldDef);
    }
  });

  it("only the owner may change a personal field, the refusal has the ingest wording", () => {
    backend.state.settings.user = "Bob Sample";
    const field = call("list_fields").find((f: any) => f.key === "private_todo" && f.entity_type === "proposal");
    expect(() => call("set_field_value", { entity: "proposals", id: "p-00001", fieldId: field.id, input: "x" })).toThrow(
      "only Alice_Example can change this personal field",
    );
    backend.state.settings.user = "Alice Example";
    expect(() => call("set_field_value", { entity: "proposals", id: "p-00001", fieldId: field.id, input: "x" })).not.toThrow();
  });

  it("a personal field can be defined by a user in no team, never together with a team", () => {
    backend.state.settings.user = "tester";
    const args = { entities: ["proposals"], key: "my_memo", label: "My memo", fieldType: "text", choices: null };
    expect(() => call("define_field", { ...args, key: "both", team: "team_alpha", personal: true })).toThrow(/both personal and a team/);
    const [id] = call("define_field", { ...args, personal: true });
    const def = call("list_fields").find((f: any) => f.id === id);
    expect([def.owner_user, def.scope]).toEqual(["tester", "my_personal"]);
    backend.state.settings.user = "Bob Sample";
    expect(call("list_fields").find((f: any) => f.id === id).scope).toBe("others_personal");
  });

  it("teams and my teams", () => {
    backend.state.settings.user = "Bob Sample";
    const all = call("list_teams");
    expect(keys(all[0])).toEqual(shapes.TeamView);
    expect(all.map((t: any) => t.mine)).toEqual([true, true]);
    const mine = call("my_teams");
    expect(keys(mine[0])).toEqual(shapes.Team);
    expect(mine).toHaveLength(2);
  });

  it("team status, known names and set_team (B11)", () => {
    backend.state.settings.user = "tester";
    expect(keys(call("team_status"))).toEqual(shapes.TeamState);
    expect(call("list_known_names")).toEqual(expect.arrayContaining(["Alice Example", "anna"]));
    expect(call("set_team", { teamKey: "team_beta" })).toMatchObject({ outcome: "queued" });
    expect(call("team_status")).toEqual({ current: null, pending: true, pending_team: "team_beta", effective: "team_beta" });
  });
});

// B14: the team of a record. Same key lists as the real serialisation (explorer-core/tests/ipc_team.rs).
describe("mock backend team-assignment shapes equal the real IPC shapes (B14)", () => {
  const backend = createBackend({ proposals: 30, projects: 8 });
  const call = (cmd: string, args: object = {}) => backend.handler(cmd, args) as any;

  it("edit state, record_team_info and assign_team", () => {
    const state = call("edit_state", { entity: "proposals", id: "p-00001" });
    expect(keys(state.team)).toEqual(shapes.RecordTeamInfo);
    expect(keys(call("record_team_info", { entity: "projects", ids: ["q-00001"] })[0])).toEqual(shapes.RecordTeamInfo);
    // tester is in no team: claiming an unassigned record is refused, with the core's wording
    const outcome = call("assign_team", { entity: "proposals", ids: ["p-00003"], teamKey: "team_alpha" });
    expect(keys(outcome)).toEqual(shapes.AssignOutcome);
    expect(keys(outcome.refused[0])).toEqual(shapes.TeamRefusal);
  });

  it("a pending assignment has a mark in the record and in the list", () => {
    const bob = createBackend({ proposals: 30, projects: 8, settings: { user: "Bob Sample" } });
    const run = (cmd: string, args: object = {}) => bob.handler(cmd, args) as any;
    run("assign_team", { entity: "proposals", ids: ["p-00003"], teamKey: "team_alpha" });
    expect(keys(run("edit_state", { entity: "proposals", id: "p-00003" }).team.pending)).toEqual(shapes.PendingTeamMark);
    const answer = run("run_query", {
      request: { entity: "proposals", search: "", multi: [], contains: [], ranges: [], sort: null, direction: null, page: 1, page_size: 200, columns: ["acronym", "assigned_team"] },
      withFacets: false,
      piMissing: false,
    });
    expect(answer.team_pending).toHaveLength(1);
    expect(keys(answer.team_pending[0])).toEqual(["entry_id", "row", "state", "team_key"]);
  });
});
