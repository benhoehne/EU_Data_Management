import { mockIPC } from "@tauri-apps/api/mocks";
import { beforeEach, describe, expect, it } from "vitest";
import { browse, PAGE } from "./lib/browse.svelte";
import { cellText, columnWidth, count } from "./lib/format";
import { resetState, useMock } from "./test/util";

beforeEach(() => resetState());

describe("request building and paging", () => {
  it("sends filters, sort and visible columns; pages are fetched lazily and only once", async () => {
    const backend = useMock({ proposals: 450, projects: 3 });
    await browse.open("proposals");
    expect(browse.total).toBe(450);
    expect(Object.keys(browse.pages)).toEqual(["1"]);
    await browse.toggleMulti("status_code", "Submitted");
    await browse.setRange("total_cost", "10", "");
    await browse.setContains("call_identifier", "HORIZON");
    await browse.sortBy("acronym");
    await browse.sortBy("acronym");
    const request = backend.calls.filter((c) => c.cmd === "run_query").at(-1)!.args.request;
    expect(request.multi).toEqual([{ key: "status_code", values: ["Submitted"] }]);
    expect(request.ranges).toEqual([{ key: "total_cost", min: "10", max: null }]);
    expect(request.contains).toEqual([{ key: "call_identifier", value: "HORIZON" }]);
    expect(request.sort).toBe("acronym");
    expect(request.direction).toBe("desc");
    // the list also asks for the hidden "inherited" flag the team badge needs, last (B14)
    expect(request.columns).toEqual([...browse.effective, "assigned_team_inherited"]);
    expect(request.page_size).toBe(PAGE);

    await browse.clearFilters();
    const before = backend.calls.filter((c) => c.cmd === "run_query").length;
    browse.ensureRange(300, 330);
    browse.ensureRange(300, 330); // pending: no second request
    await new Promise((r) => setTimeout(r, 20));
    expect(backend.calls.filter((c) => c.cmd === "run_query").length).toBe(before + 1);
    expect(browse.rowAt(320)).toBeDefined();
    expect(browse.rowAt(2 * PAGE + 5)).toBeUndefined();
  });

  it("an invalid range bound reports the error and keeps the previous rows", async () => {
    useMock({ proposals: 50, projects: 3 });
    await browse.open("proposals");
    const rows = browse.pages[1];
    await browse.setRange("field:amount", "12,5", "");
    expect(browse.error).toMatch(/not a number/);
    expect(browse.pages[1]).toBe(rows);
    await browse.setRange("field:amount", "", "");
    expect(browse.error).toBeNull();
  });

  it("a slow answer to an old query never replaces the newer one", async () => {
    const backend = useMock({ proposals: 50, projects: 3 });
    await browse.open("proposals");
    let releaseSlow!: () => void;
    const slow = new Promise<void>((r) => (releaseSlow = r));
    mockIPC(((cmd: string, args: any) => {
      if (cmd === "run_query" && args.request.search === "slow") return slow.then(() => backend.handler(cmd, args));
      return backend.handler(cmd, args);
    }) as never, { shouldMockEvents: true });
    const first = browse.setSearch("slow");
    await browse.setSearch("quantum");
    releaseSlow();
    await first;
    expect(browse.search).toBe("quantum");
    expect(browse.chips.map((c) => c.text)).toEqual(["quantum"]);
  });

  it("column choice is remembered per collection and keeps the table order", async () => {
    useMock();
    await browse.open("proposals");
    await browse.setVisible(["title", "acronym"]);
    expect(browse.visible).toEqual(["acronym", "title"]);
    expect(browse.shown.map((c) => c.key)).toEqual(["acronym", "title"]);
    await browse.open("projects");
    await browse.open("proposals");
    expect(browse.visible).toEqual(["acronym", "title"]);
  });
});

describe("formatting", () => {
  it("shows blanks as null, money with two decimals and counts with a separator", () => {
    expect(cellText({ kind: "text" }, null)).toBeNull();
    expect(cellText({ kind: "money" }, 5)).toMatch(/^5[.,]00$/);
    expect(cellText({ kind: "int" }, 7)).toBe("7");
    // a year has no thousands separator in any language (and a count does)
    expect(cellText({ kind: "year" }, 2024)).toBe("2024");
    expect(cellText({ kind: "int" }, 12345)).not.toBe("12345");
    expect(cellText({ kind: "day" }, "2026-03-09")).toBe("9 Mar 2026");
    expect(cellText({ kind: "date_ms" }, "2026-03-09 14:05")).toBe("9 Mar 2026, 14:05");
    expect(count(null)).toBe("–");
    expect(columnWidth({ key: "title", kind: "text" })).toBeGreaterThan(columnWidth({ key: "x", kind: "int" }));
  });
});
