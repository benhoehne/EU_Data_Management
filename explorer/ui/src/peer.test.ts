// D19: the peer overlay in the stores and screens (mock backend, synthetic data).
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App.svelte";
import { app } from "./lib/app-state.svelte";
import { browse } from "./lib/browse.svelte";
import { resetState, useMock } from "./test/util";

beforeEach(() => {
  resetState();
  app.peers = null;
  browse.peerMarks = {};
  history.replaceState(null, "", "/");
});

const rowsOf = () => screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"));

function seed(backend: ReturnType<typeof useMock>, count: number, held = false) {
  for (const r of backend.data.proposals.slice(0, count)) {
    backend.editing.peerSim.add({
      entity: "proposals",
      rid: r.id,
      key: "pi",
      applied: held ? null : { value: "Peer Person", author: "bob", at: "2026-12-11T09:30:00Z" },
      held: held ? [{ value: "Other Person", author: "carol", at: "2026-12-11T09:45:00Z" }] : [],
    });
  }
}

describe("peer overlay", () => {
  it("rescans on window focus, shows the count and the marks, and keeps quiet when nothing changed", async () => {
    const backend = useMock();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    expect(screen.queryByText(/by others not yet published/)).not.toBeInTheDocument();

    browse.visible = [...browse.visible, "field:pi"]; // the marks only cover the columns on screen
    await browse.refresh(false, false);
    seed(backend, 30);
    window.dispatchEvent(new Event("focus"));
    expect(await screen.findByText(/30 changes by others not yet published/)).toBeInTheDocument();
    await waitFor(() => expect(Object.keys(browse.peerMarks).length).toBeGreaterThan(0));
    expect(Object.values(browse.peerMarks)[0].applied?.author).toBe("bob");

    // nothing new: the scan says "unchanged", so the list is not queried again
    const queries = () => backend.calls.filter((c) => c.cmd === "run_query").length;
    const before = queries();
    window.dispatchEvent(new Event("focus"));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "refresh_peers").length).toBeGreaterThan(2));
    expect(queries()).toBe(before);
  });

  it("shows author, time and the published value in the inspector, and a clash as waiting for the operator", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    seed(backend, 30);
    window.dispatchEvent(new Event("focus"));
    await screen.findByText(/changes by others/);
    await user.click(rowsOf()[1]);
    const ins = within(screen.getByRole("complementary", { name: "Inspector" }));
    expect(await ins.findByLabelText("PI")).toHaveValue("Peer Person");
    expect(ins.getByText(/Sent by bob, .* – not yet published/)).toBeInTheDocument();

    backend.editing.peerSim.clear();
    seed(backend, 30, true);
    window.dispatchEvent(new Event("focus"));
    expect(await ins.findByText("Conflict – waiting for the operator")).toBeInTheDocument();
    expect(ins.getByText(/Also sent: Other Person \(carol,/)).toBeInTheDocument();
    expect(await screen.findByText(/30 conflicts waiting for the operator/)).toBeInTheDocument();
  });

  it("a failing scan is quiet and keeps the last result", async () => {
    useMock();
    app.peers = { changed: false, changes: 2, conflicts: 0, authors: ["bob"], files: 2, skipped: 0 };
    const original = app.peers;
    const { api } = await import("./lib/api");
    const real = api.refreshPeers;
    api.refreshPeers = () => Promise.reject("folder not reachable");
    try {
      expect(await app.scanPeers()).toBe(false);
      expect(app.peers).toBe(original);
    } finally {
      api.refreshPeers = real;
    }
  });
});
