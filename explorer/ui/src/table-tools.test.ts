// B9a Part 3: column widths (store), "Filter by this value", copying cells and rows, cell focus.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App.svelte";
import { browse, MAX_WIDTH, MIN_WIDTH } from "./lib/browse.svelte";
import { edits } from "./lib/edit.svelte";
import { resetState, useMock } from "./test/util";

let written: string[] = [];
beforeEach(() => {
  resetState();
  localStorage.clear();
  history.replaceState(null, "", "/");
  written = [];
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: vi.fn(async (t: string) => void written.push(t)) } });
});

async function openTable() {
  const backend = useMock({ proposals: 30, projects: 5 });
  render(App);
  await screen.findByRole("grid");
  await waitFor(() => expect(screen.getAllByRole("row").filter((r) => r.id.startsWith("row-")).length).toBeGreaterThan(0));
  return backend;
}

describe("column widths", () => {
  it("clamps, stores per view by column key, ignores unknown columns and resets", async () => {
    await openTable();
    const key = browse.shown[1].key;
    browse.setWidth(key, 1); // below the minimum
    expect(browse.widths[key]).toBe(MIN_WIDTH);
    browse.setWidth(key, 500);
    expect(browse.widths[key]).toBe(MAX_WIDTH);
    browse.setWidth(key, 12.5);
    expect(JSON.parse(localStorage.getItem("widths:proposals")!)[key]).toBe(12.5);
    expect(browse.widthOf(browse.shown[1])).toBe(12.5);
    // unknown column and junk in storage: ignored on load
    localStorage.setItem("widths:proposals", JSON.stringify({ [key]: 8, gone: 20, bad: "x" }));
    await browse.open("proposals");
    expect(browse.widths).toEqual({ [key]: 8 });
    browse.resetWidths();
    expect(browse.widths).toEqual({});
    expect(JSON.parse(localStorage.getItem("widths:proposals")!)).toEqual({});
    expect(localStorage.getItem("widths:projects")).toBeNull();
  });

  it("the separator is a vertical, focusable splitter with value attributes; arrows resize", async () => {
    await openTable();
    const user = userEvent.setup();
    const seps = screen.getAllByRole("separator", { name: /^Resize column/ });
    const sep = seps[0];
    expect(sep).toHaveAttribute("aria-orientation", "vertical");
    expect(sep).toHaveAttribute("aria-valuenow");
    const before = Number(sep.getAttribute("aria-valuenow"));
    sep.focus();
    await user.keyboard("{ArrowRight}");
    await waitFor(() => expect(Number(sep.getAttribute("aria-valuenow"))).toBeGreaterThan(before));
    await user.keyboard("{Home}");
    await waitFor(() => expect(Number(sep.getAttribute("aria-valuenow"))).toBe(before));
    // only the active header column's separator is a tab stop
    expect(seps.filter((s) => s.tabIndex === 0)).toHaveLength(1);
  });
});

describe("filter by this value", () => {
  it("adds a list value, sets the text filter, and uses min = max for numbers and dates (plain number / ISO day)", async () => {
    await openTable();
    const col = (key: string) => browse.meta!.columns.find((c) => c.key === key)!;
    const status = browse.meta!.columns.find((c) => c.filter === "multi")!;
    expect(await browse.filterByValue(status, "Draft")).toBe(true);
    expect(browse.multi[status.key]).toEqual(["Draft"]);
    expect(await browse.filterByValue(status, "Draft")).toBe(true); // already there: stays one
    expect(browse.multi[status.key]).toEqual(["Draft"]);
    const text = browse.meta!.columns.find((c) => c.filter === "contains")!;
    await browse.filterByValue(text, "Quantum");
    expect(browse.contains[text.key]).toBe("Quantum");
    const money = col("total_cost");
    await browse.filterByValue(money, 250000.5);
    expect(browse.ranges.total_cost).toEqual({ min: "250000.5", max: "250000.5" });
    const date = col("submission_date");
    await browse.filterByValue(date, "2026-03-15 11:00");
    expect(browse.ranges.submission_date).toEqual({ min: "2026-03-15", max: "2026-03-15" });
    expect(await browse.filterByValue(status, null)).toBe(false);
  });
});

describe("copying", () => {
  it("copy event on the grid: the focused row as tab-separated displayed text, then just the cell after Left/Right", async () => {
    await openTable();
    const user = userEvent.setup();
    const grid = screen.getByRole("grid");
    await user.click(screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"))[0].querySelector('[role="gridcell"]:nth-child(2)')!);
    grid.focus();
    const data = { setData: vi.fn() };
    fireEvent.copy(grid, { clipboardData: data });
    // a click selects the row (no cell focus yet): the whole row, tab-separated
    expect(data.setData).toHaveBeenCalledWith("text/plain", expect.stringContaining("\t"));
    expect(edits.notice?.text).toBe("Row copied");
    await user.keyboard("{ArrowRight}");
    fireEvent.copy(grid, { clipboardData: data });
    expect(data.setData).toHaveBeenLastCalledWith("text/plain", expect.not.stringContaining("\t"));
    expect(edits.notice?.text).toBe("Copied");
    const active = grid.getAttribute("aria-activedescendant")!;
    expect(active).toMatch(/^cell-\d+-\d+$/);
    expect(document.getElementById(active)).toHaveClass("cell-focus");
  });

  it("Ctrl+C in the grid writes to the clipboard; in a text field the table does not interfere", async () => {
    await openTable();
    const user = userEvent.setup();
    await user.click(screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"))[0]);
    screen.getByRole("grid").focus();
    await user.keyboard("{Control>}c{/Control}");
    // (userEvent.setup() installs its own clipboard stub: read what the app wrote)
    await waitFor(async () => expect(await navigator.clipboard.readText()).toContain("\t"));
    await navigator.clipboard.writeText("untouched");
    const search = screen.getByRole("searchbox");
    search.focus();
    await user.keyboard("{Control>}c{/Control}");
    expect(await navigator.clipboard.readText()).toBe("untouched");
  });
});

describe("keyboard navigation between panes (A5)", () => {
  it("the header row is one tab stop with Left/Right between the sort buttons", async () => {
    await openTable();
    const user = userEvent.setup();
    const sorts = Array.from(document.querySelectorAll<HTMLElement>(".grid-head .sort"));
    expect(sorts.length).toBeGreaterThan(2);
    expect(sorts.filter((b) => b.tabIndex === 0)).toHaveLength(1);
    sorts[0].focus();
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement).toBe(sorts[1]);
    await user.keyboard("{ArrowLeft}{End}");
    expect(document.activeElement).toBe(sorts[sorts.length - 1]);
    await user.keyboard("{Enter}");
    await waitFor(() => expect(browse.sort?.key).toBeTruthy());
  });

  it("F6 and Shift+F6 cycle sidebar, table and the open inspector", async () => {
    await openTable();
    const user = userEvent.setup();
    const inSidebar = () => !!document.activeElement?.closest("nav.sidebar");
    await user.keyboard("{F6}");
    expect(inSidebar()).toBe(true);
    await user.keyboard("{F6}");
    expect(document.activeElement).toBe(screen.getByRole("grid"));
    await user.keyboard("{Shift>}{F6}{/Shift}");
    expect(inSidebar()).toBe(true);
    // with the inspector open it is the third stop
    await user.click(screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"))[0]);
    await waitFor(() => expect(document.querySelector(".inspector.open")).not.toBeNull());
    screen.getByRole("grid").focus();
    await user.keyboard("{F6}");
    expect(document.activeElement?.closest(".inspector")).not.toBeNull();
    await user.keyboard("{F6}");
    expect(inSidebar()).toBe(true);
  });
});
