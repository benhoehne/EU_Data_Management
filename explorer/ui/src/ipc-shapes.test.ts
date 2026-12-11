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
    expect(keys(r)).toEqual(shapes.ViewResult);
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
