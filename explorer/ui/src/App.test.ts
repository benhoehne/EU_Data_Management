import { mockIPC } from "@tauri-apps/api/mocks";
import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App.svelte";
import { app } from "./lib/app-state.svelte";

const settings = {
  shared_root: null,
  user: "tester",
  app_version: "0.0.1",
  config_dir: "/cfg",
  cache_dir: "/cache",
};
const snapshot = {
  seq: 7,
  snapshot: "snapshot-0007.sqlite3",
  published_at: "2026-12-01T08:00:00Z",
  counts: { proposals: 12, projects: 3 },
  path: "/cache/snapshot-0007.sqlite3",
  source: { kind: "verified" },
};

let calls: { cmd: string; args: unknown }[];

function mock(overrides: Record<string, (args: unknown) => unknown> = {}) {
  calls = [];
  mockIPC((cmd, args) => {
    calls.push({ cmd, args });
    const handlers: Record<string, (a: unknown) => unknown> = {
      get_settings: () => settings,
      check_update: () => ({ offer: null, github_unreachable: null }),
      load_snapshot: () => snapshot,
      ...overrides,
    };
    return handlers[cmd]?.(args);
  });
}

beforeEach(() => {
  app.view = "setup";
  app.snapshot = null;
  app.snapshotStatus = null;
  app.settings = null;
  app.startupChecked = false;
});

describe("app frame", () => {
  it("renders the frame landmarks", async () => {
    mock();
    render(App);
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByRole("search")).toBeInTheDocument();
    expect(screen.getByRole("main")).toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    expect(screen.getByText("No snapshot loaded")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/you are up to date/)).toBeInTheDocument());
  });

  it("gives every sidebar item an accessible name", () => {
    mock();
    render(App);
    for (const name of [/^Proposals/, /^Projects/, /^Match suggestions/, /^Conflicts/, /^Setup/]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("searchbox", { name: "Search" })).toBeInTheDocument();
  });

  it("shows the result of a mocked command and updates the sidebar counts", async () => {
    mock();
    const user = userEvent.setup();
    render(App);
    await user.click(screen.getByRole("button", { name: "Load snapshot" }));
    await waitFor(() => expect(screen.getByText(/signature and checksum verified/)).toBeInTheDocument());
    expect(screen.getByText("Sequence")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Proposals\s*, 12/ })).toBeInTheDocument();
    expect(screen.getByText(/OK: snapshot 7 verified/)).toBeInTheDocument();
  });

  it("shows backend errors as text with an Error prefix, not colour alone", async () => {
    mock({
      load_snapshot: () => {
        throw "no manifest found";
      },
    });
    const user = userEvent.setup();
    render(App);
    await user.click(screen.getByRole("button", { name: "Load snapshot" }));
    await waitFor(() => expect(screen.getByText(/no manifest found/)).toBeInTheDocument());
    expect(screen.getByText("Error:")).toBeInTheDocument();
  });

  it("switches to a collection view", async () => {
    mock();
    const user = userEvent.setup();
    render(App);
    await user.click(screen.getByRole("button", { name: /^Proposals/ }));
    expect(screen.getByRole("heading", { level: 1, name: "Proposals" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Proposals/ })).toHaveAttribute("aria-current", "page");
  });
});
