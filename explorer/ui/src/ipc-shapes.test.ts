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
    expect(keys(state)).toEqual(shapes.EditState);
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

  it("teams and my teams", () => {
    backend.state.settings.user = "Bob Sample";
    const all = call("list_teams");
    expect(keys(all[0])).toEqual(shapes.TeamView);
    expect(all.map((t: any) => t.mine)).toEqual([true, true]);
    const mine = call("my_teams");
    expect(keys(mine[0])).toEqual(shapes.Team);
    expect(mine).toHaveLength(2);
  });
});
