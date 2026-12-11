import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./lib/api";
import { app, POLL_MS } from "./lib/app-state.svelte";
import { browse } from "./lib/browse.svelte";
import { runCommand, shortcutFor } from "./lib/commands";
import { ui } from "./lib/ui.svelte";
import { resetState, useMock } from "./test/util";

beforeEach(() => resetState());

function key(init: KeyboardEventInit & { key: string }) {
  return new KeyboardEvent("keydown", init);
}

describe("shortcuts (Ctrl in jsdom, Cmd on macOS)", () => {
  it("maps the command map of the brief", () => {
    expect(shortcutFor(key({ key: "f", ctrlKey: true }))).toBe("find");
    expect(shortcutFor(key({ key: "e", ctrlKey: true }))).toBe("export");
    expect(shortcutFor(key({ key: ",", ctrlKey: true }))).toBe("settings");
    expect(shortcutFor(key({ key: "r", ctrlKey: true }))).toBe("reload");
    expect(shortcutFor(key({ key: "F", ctrlKey: true, shiftKey: true }))).toBe("filters");
    expect(shortcutFor(key({ key: "1", ctrlKey: true, code: "Digit1" }))).toBe("show-proposals");
  });

  it("maps the editing commands (B6): send, add field, set PI, match with", () => {
    expect(shortcutFor(key({ key: "s", ctrlKey: true }))).toBe("send-changes");
    expect(shortcutFor(key({ key: "N", ctrlKey: true, shiftKey: true }))).toBe("add-field");
    expect(shortcutFor(key({ key: "P", ctrlKey: true, shiftKey: true }))).toBe("set-pi");
    expect(shortcutFor(key({ key: "M", ctrlKey: true, shiftKey: true }))).toBe("match-with");
  });

  it("ignores keys without the modifier and the wrong modifier", () => {
    expect(shortcutFor(key({ key: "f" }))).toBeNull();
    expect(shortcutFor(key({ key: "f", metaKey: true }))).toBeNull();
    expect(shortcutFor(key({ key: "x", ctrlKey: true }))).toBeNull();
  });
});

describe("runCommand", () => {
  it("is idempotent for a double delivery (menu + page) within 150 ms", () => {
    const backend = useMock();
    runCommand("settings", 1000);
    runCommand("settings", 1050);
    runCommand("settings", 1300);
    expect(backend.calls.filter((c) => c.cmd === "open_settings")).toHaveLength(2);
  });

  it("opens and toggles the panes", () => {
    useMock();
    runCommand("export", 2000);
    expect(ui.exportOpen).toBe(true);
    runCommand("filters", 3000);
    expect(ui.filtersOpen).toBe(true);
    runCommand("columns", 4000);
    expect(ui.filtersOpen).toBe(false);
    expect(ui.columnsOpen).toBe(true);
    runCommand("toggle-inspector", 5000);
    expect(ui.inspectorOpen).toBe(true);
  });
});

describe("select-all (the native Edit item forwards here)", () => {
  it("selects the text of a focused field and ticks every row when the table has focus", () => {
    useMock();
    app.view = "proposals";
    const input = document.createElement("input");
    input.value = "hello";
    document.body.append(input);
    input.focus();
    const markAll = vi.spyOn(browse, "markAll").mockResolvedValue();
    runCommand("select-all", 9000);
    expect(input.selectionStart).toBe(0);
    expect(input.selectionEnd).toBe(5);
    expect(markAll).not.toHaveBeenCalled();
    input.remove();

    const grid = document.createElement("div");
    grid.className = "grid-scroll";
    grid.tabIndex = 0;
    document.body.append(grid);
    grid.focus();
    runCommand("select-all", 9500);
    expect(markAll).toHaveBeenCalledTimes(1);
    grid.remove();
    markAll.mockRestore();
  });
});

describe("snapshot polling", () => {
  it("checks the manifest on focus and every two minutes, and offers a reload only for a newer seq", async () => {
    vi.useFakeTimers();
    try {
      const backend = useMock({ proposals: 5, projects: 2, peekSeq: 9 });
      app.settings = await api.getSettings();
      app.snapshot = await api.loadSnapshot();
      const stop = app.startPolling();
      window.dispatchEvent(new Event("focus"));
      await vi.advanceTimersByTimeAsync(0);
      expect(app.latestSeq).toBe(9);
      expect(app.newSnapshotAvailable).toBe(true);
      const before = backend.calls.filter((c) => c.cmd === "peek_snapshot").length;
      await vi.advanceTimersByTimeAsync(POLL_MS);
      expect(backend.calls.filter((c) => c.cmd === "peek_snapshot").length).toBe(before + 1);
      stop();
      await vi.advanceTimersByTimeAsync(POLL_MS);
      expect(backend.calls.filter((c) => c.cmd === "peek_snapshot").length).toBe(before + 1);
    } finally {
      vi.useRealTimers();
    }
  });
});
