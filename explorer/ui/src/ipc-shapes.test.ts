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
