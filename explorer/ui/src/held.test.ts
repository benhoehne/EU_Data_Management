// B10: held changes (the operator decides after a clash) in the status line, inspector, pending sheet and
// Conflicts view; the operator's decision is shown once (mock backend, synthetic data).
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App.svelte";
import { browse } from "./lib/browse.svelte";
import { runCommand } from "./lib/commands";
import { resetState, useMock } from "./test/util";

beforeEach(() => {
  resetState();
  history.replaceState(null, "", "/");
});

const inspector = () => screen.getByRole("complementary", { name: "Inspector" });

async function sendOneEdit(backend: ReturnType<typeof useMock>, user: ReturnType<typeof userEvent.setup>) {
  render(App);
  const rowsOf = () => screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"));
  await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
  await user.click(rowsOf()[1]);
  const pi = await within(inspector()).findByLabelText("PI");
  await user.clear(pi);
  await user.type(pi, "Zora Neu{Enter}");
  await screen.findByRole("button", { name: /1 unsent/ });
  runCommand("send-changes", 1000);
  await waitFor(() => expect(backend.editing.entries[0].state).toBe("sent"));
}

describe("held changes", () => {
  it("shows a held change as waiting for the operator, not as a conflict, in every place", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    await sendOneEdit(backend, user);
    backend.editing.sim.applyNext = "held";
    backend.state.peekSeq = backend.state.seq + 1;
    runCommand("reload", 2000);
    // status line: its own count, no "not applied", the sidebar conflict badge stays empty
    const link = await screen.findByRole("button", { name: /clashed and waits for the operator/ });
    expect(link.textContent).not.toMatch(/not applied/);
    expect(screen.queryByRole("button", { name: /^Conflicts\s*, 1/ })).not.toBeInTheDocument();
    // inspector names the other author
    expect(await within(inspector()).findByText(/Waiting for the operator – your value clashed with bob’s change/)).toBeInTheDocument();
    // pending sheet: a separate group
    await user.click(link);
    const group = (await screen.findByText(/^Waiting for the operator \(1\)/)).closest("section")!;
    expect(within(group).getByText(/clashed with bob’s change/)).toBeInTheDocument();
    expect(within(group).queryByRole("button")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Close" }));
    // Conflicts view: read-only group without re-apply / discard
    await user.click(screen.getByRole("button", { name: /^Conflicts/ }));
    const held = await screen.findByTestId("held-group");
    expect(within(held).getByText(/Zora Neu/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Re-apply on current" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Discard my change" })).not.toBeInTheDocument();
    expect(screen.getByText(/No conflicts/)).toBeInTheDocument();
    // a snapshot without a decision changes nothing
    runCommand("reload", 2000);
    await waitFor(() => expect(backend.editing.entries[0].held).toBeTruthy());
  });

  it("reports the operator's decision once", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    await sendOneEdit(backend, user);
    backend.editing.sim.applyNext = "held";
    backend.state.peekSeq = backend.state.seq + 1;
    runCommand("reload", 2000);
    await screen.findByRole("button", { name: /clashed and waits for the operator/ });
    backend.editing.sim.resolveNext = { decision: "keep_current" };
    backend.state.peekSeq = backend.state.seq + 1;
    runCommand("reload", 3000);
    const link = await screen.findByRole("button", { name: /The operator decided on 1 of your changes/ });
    await user.click(link);
    const out = (await screen.findByTestId("held-outcomes"));
    expect(within(out).getByText(/The operator kept the other value/)).toBeInTheDocument();
    await user.click(within(out).getByRole("button", { name: "Got it" }));
    await waitFor(() => expect(screen.queryByTestId("held-outcomes")).not.toBeInTheDocument());
    expect(backend.calls.filter((c) => c.cmd === "dismiss_held_outcomes")).toHaveLength(1);
    expect(browse.selectedId).not.toBeNull();
  });
});
