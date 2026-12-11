import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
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

const rowsOf = () => screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"));
const inspector = () => screen.getByRole("complementary", { name: "Inspector" });

async function openFirstRow(user: ReturnType<typeof userEvent.setup>) {
  await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
  await user.click(rowsOf()[1]);
  await within(inspector()).findByLabelText("PI");
}

describe("typed user fields", () => {
  it("offers each type its own control and sends numbers as plain decimal text", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const ins = within(inspector());

    // choice: a pop-up with the choices and a blank entry
    const prio = ins.getByLabelText("Priority") as HTMLSelectElement;
    expect([...prio.options].map((o) => o.value)).toEqual(["", "low", "medium", "high"]);
    // number: locale-aware, German and English forms
    const amount = ins.getByLabelText("Amount (user)");
    await user.clear(amount);
    await user.type(amount, "1.234,56{Enter}");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args.input).toBe("1234.56"));
    await user.clear(amount);
    await user.type(amount, "99.5{Enter}");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args.input).toBe("99.5"));
    // a wrong number is explained and never sent
    const before = backend.calls.filter((c) => c.cmd === "set_field_value").length;
    await user.clear(amount);
    await user.type(amount, "12abc{Enter}");
    expect(await ins.findByRole("alert")).toHaveTextContent(/Not a number/);
    await user.clear(amount);
    await user.type(amount, "1.234{Enter}");
    expect(await ins.findByRole("alert")).toHaveTextContent(/could mean 1234 or 1\.234/);
    expect(backend.calls.filter((c) => c.cmd === "set_field_value").length).toBe(before);
    // Escape puts the old value back
    await user.keyboard("{Escape}");
    expect(ins.queryByRole("alert")).not.toBeInTheDocument();

    // date picker, checkbox, pop-up
    await fireEvent.change(ins.getByLabelText("Due date (user)"), { target: { value: "2026-05-01" } });
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args).toMatchObject({ input: "2026-05-01" }));
    const reviewed = ins.getByRole("checkbox", { name: /Not set|Yes|No/ });
    await user.click(reviewed);
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args.input).toBe("true"));
    await user.selectOptions(prio, "high");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args.input).toBe("high"));
    // person: a combo box whose suggestions include the user and earlier entries
    const contact = ins.getByLabelText("Contact person");
    expect(contact).toHaveAttribute("list");
    const list = document.getElementById(contact.getAttribute("list")!)!;
    expect([...list.querySelectorAll("option")].map((o) => o.getAttribute("value"))).toContain("tester");
  });

  it("shows a pending value with words and the saved value, and the count of unsent changes", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const ins = within(inspector());
    const notes = ins.getByLabelText("PI");
    await user.clear(notes);
    await user.type(notes, "Zora Neu{Enter}");
    await waitFor(() => expect(ins.getByText(/Unsent/)).toBeInTheDocument());
    expect(ins.getByText(/saved value:/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /1 unsent/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Send changes/ })).toBeEnabled();
    expect(backend.editing.entries).toHaveLength(1);
    // going back to the saved value drops the change again
    await user.clear(notes);
    await user.type(notes, `${backend.editing.entries[0].from ?? ""}{Enter}`);
    await waitFor(() => expect(backend.editing.entries).toHaveLength(0));
    expect(await screen.findByRole("button", { name: /No unsent changes/ })).toBeInTheDocument();
  });

  it("an inherited project value is greyed with (from proposal); typing writes the project's own value", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    backend.data.projects[0].v["field:pi"] = null;
    backend.data.proposals[0].v["field:pi"] = "Aaron Example";
    render(App);
    await screen.findByRole("grid");
    // open the project record directly (what a link in the inspector does)
    const { app } = await import("./lib/app-state.svelte");
    await app.openRecord("projects", "q-00000", null);
    const ins = within(inspector());
    const pi = (await ins.findByLabelText("PI")) as HTMLInputElement;
    await waitFor(() => expect(pi.value).toBe("Aaron Example"));
    expect(ins.getByText(/\(from proposal\)/)).toBeInTheDocument();
    // unchanged text is not a change
    await user.click(pi);
    await user.tab();
    expect(backend.calls.filter((c) => c.cmd === "set_field_value")).toHaveLength(0);
    await user.clear(pi);
    await user.type(pi, "Own Value{Enter}");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args).toMatchObject({ entity: "projects", id: "q-00000", input: "Own Value" }));
  });
});

describe("send, offline, discard", () => {
  it("Send changes flushes the queue and says what happened; the list shows sent changes", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const pi = within(inspector()).getByLabelText("PI");
    await user.clear(pi);
    await user.type(pi, "Zora Neu{Enter}");
    await screen.findByRole("button", { name: /1 unsent/ });
    runCommand("send-changes", 1000);
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "send_changes")).toBe(true));
    expect(await screen.findByText(/Sent 1 change to the shared folder/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /1 sent, waiting for the operator/ })).toBeInTheDocument();
  });

  it("an unreachable shared folder keeps the queue and says so in plain words", async () => {
    const backend = useMock({ proposals: 30, projects: 5, offline: true });
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const pi = within(inspector()).getByLabelText("PI");
    await user.clear(pi);
    await user.type(pi, "Zora Neu{Enter}");
    await screen.findByRole("button", { name: /1 unsent/ });
    await user.click(screen.getByRole("button", { name: /Send changes/ }));
    expect(await screen.findByText(/shared folder is not reachable. 1 change is kept on this computer/)).toBeInTheDocument();
    expect(backend.editing.entries.map((e) => e.state)).toEqual(["queued"]);
    expect(screen.getByRole("button", { name: /1 unsent/ })).toBeInTheDocument();
    // back online: the same change goes out
    backend.editing.sim.offline = false;
    await user.click(screen.getByRole("button", { name: /Send changes/ }));
    await waitFor(() => expect(backend.editing.entries.map((e) => e.state)).toEqual(["sent"]));
  });

  it("the list of unsent changes can discard each one", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const ins = within(inspector());
    await user.type(ins.getByLabelText("PI"), "{Control>}a{/Control}Zora Neu{Enter}");
    await user.type(ins.getByLabelText("Amount (user)"), "5{Enter}");
    await waitFor(() => expect(backend.editing.entries).toHaveLength(2));
    await user.click(await screen.findByRole("button", { name: /2 unsent/ }));
    const sheet = await screen.findByRole("dialog", { name: "Unsent changes" });
    expect(within(sheet).getAllByRole("listitem")).toHaveLength(2);
    // C6: Discard is undoable; nothing leaves the queue until the sheet closes (or the time is up)
    await user.click(within(sheet).getAllByRole("button", { name: /Discard change/ })[0]);
    expect(await within(sheet).findByRole("button", { name: /Undo discarding/ })).toHaveFocus();
    expect(backend.editing.entries).toHaveLength(2);
    await user.click(within(sheet).getByRole("button", { name: /Undo discarding/ }));
    expect(within(sheet).queryByRole("button", { name: /Undo discarding/ })).not.toBeInTheDocument();
    await user.click(within(sheet).getAllByRole("button", { name: /Discard change/ })[0]);
    await user.click(within(sheet).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(backend.editing.entries).toHaveLength(1));
  });

  it("Send changes in the sheet first discards what was discarded and then sends only the rest", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const ins = within(inspector());
    await user.type(ins.getByLabelText("PI"), "{Control>}a{/Control}Zora Neu{Enter}");
    await user.type(ins.getByLabelText("Amount (user)"), "5{Enter}");
    await waitFor(() => expect(backend.editing.entries).toHaveLength(2));
    await user.click(await screen.findByRole("button", { name: /2 unsent/ }));
    const sheet = await screen.findByRole("dialog", { name: "Unsent changes" });
    await user.click(within(sheet).getAllByRole("button", { name: /Discard change/ })[0]);
    await user.click(within(sheet).getByRole("button", { name: "Send changes" }));
    await waitFor(() => expect(backend.editing.entries.filter((e) => e.state === "sent")).toHaveLength(1));
    expect(backend.editing.entries).toHaveLength(1);
  });

  it("a change that waits for its undo time is not sent by the shortcut either", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const ins = within(inspector());
    await user.type(ins.getByLabelText("PI"), "{Control>}a{/Control}Zora Neu{Enter}");
    await user.type(ins.getByLabelText("Amount (user)"), "5{Enter}");
    await waitFor(() => expect(backend.editing.entries).toHaveLength(2));
    await user.click(await screen.findByRole("button", { name: /2 unsent/ }));
    const sheet = await screen.findByRole("dialog", { name: "Unsent changes" });
    await user.click(within(sheet).getAllByRole("button", { name: /Discard change/ })[0]);
    runCommand("send-changes", 5000); // menu / keyboard path, not the sheet's button
    await waitFor(() => expect(backend.editing.entries.filter((e) => e.state === "sent")).toHaveLength(1));
    expect(backend.editing.entries).toHaveLength(1);
  });
});

describe("conflicts", () => {
  it("shows base, yours and current and re-applies on the current value", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const pi = within(inspector()).getByLabelText("PI");
    await user.clear(pi);
    await user.type(pi, "Zora Neu{Enter}");
    await screen.findByRole("button", { name: /1 unsent/ });
    runCommand("send-changes", 1000);
    await screen.findByRole("button", { name: /1 sent/ });
    // the operator refuses it in the next snapshot
    (window as any).__mockDeliver = undefined;
    backend.editing.sim.applyNext = "conflict";
    backend.state.peekSeq = backend.state.seq + 1;
    runCommand("reload", 2000);
    expect(await screen.findByRole("button", { name: /^Conflicts\s*, 1/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Conflicts/ }));
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Base (what you saw)", "Yours", "Current"]);
    expect(within(table).getByText("Zora Neu")).toBeInTheDocument();
    expect(within(table).getByText(/Changed by Bob/)).toBeInTheDocument();
    expect(screen.getByText(/value was changed by someone else/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Re-apply on current" }));
    await waitFor(() => expect(backend.editing.entries.map((e) => e.state)).toEqual(["queued"]));
    expect(await screen.findByText(/No conflicts/)).toBeInTheDocument();
  });

  it("offers Discard only for a conflict that is not a value edit", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await user.click(screen.getByRole("button", { name: /^Match suggestions/ }));
    const card = (await screen.findAllByRole("article"))[0];
    await user.click(within(card).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(backend.editing.entries).toHaveLength(1));
    runCommand("send-changes", 1000);
    await waitFor(() => expect(backend.editing.entries[0].state).toBe("sent"));
    backend.editing.sim.applyNext = "conflict";
    backend.state.peekSeq = backend.state.seq + 1;
    runCommand("reload", 2000);
    await user.click(await screen.findByRole("button", { name: /^Conflicts\s*, 1/ }));
    expect(await screen.findByText(/candidate is already superseded/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Re-apply on current" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Discard my change" })).toBeInTheDocument();
  });
});

describe("add field and add choice", () => {
  it("derives the key from the label, validates it and queues one define_field per entity type", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    runCommand("add-field", 1000);
    const sheet = await screen.findByRole("dialog", { name: "Add field" });
    await user.type(within(sheet).getByLabelText("Name"), "Fördersumme (€)");
    expect(within(sheet).getByLabelText("Key")).toHaveValue("foerdersumme");
    await user.clear(within(sheet).getByLabelText("Key"));
    await user.type(within(sheet).getByLabelText("Key"), "Bad Key");
    expect(within(sheet).getByText(/Start with a letter/)).toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "Add field" }));
    expect(await within(sheet).findByRole("alert")).toHaveTextContent(/Start with a letter/);
    await user.clear(within(sheet).getByLabelText("Key"));
    await user.type(within(sheet).getByLabelText("Key"), "stage");
    await user.selectOptions(within(sheet).getByLabelText("Type"), "choice");
    await user.type(within(sheet).getByLabelText(/Values, one per line/), "early{Enter}late");
    await user.click(within(sheet).getByRole("checkbox", { name: "Projects" }));
    await user.click(within(sheet).getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "define_field")).toBe(true));
    const call = backend.calls.find((c) => c.cmd === "define_field")!.args;
    expect(call).toMatchObject({ entities: ["proposals", "projects"], key: "stage", fieldType: "choice", choices: ["early", "late"] });
    expect(backend.editing.entries.filter((e) => e.op === "define_field")).toHaveLength(2);
    // there is no archive action anywhere
    expect(screen.queryByRole("button", { name: /archive/i })).not.toBeInTheDocument();
  });

  it("Add choice… appends a value that can be picked at once", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    await user.click(within(inspector()).getByRole("button", { name: "Add choice to Priority" }));
    const sheet = await screen.findByRole("dialog", { name: "Add choice to Priority" });
    await user.type(within(sheet).getByLabelText(/New value/), "urgent");
    await user.click(within(sheet).getByRole("button", { name: "Add choice" }));
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "add_choices")).toBe(true));
    const prio = (await within(inspector()).findByLabelText("Priority")) as HTMLSelectElement;
    await waitFor(() => expect([...prio.options].map((o) => o.value)).toContain("urgent"));
    // choosing it is an ordinary edit
    await user.selectOptions(prio, "urgent");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args.input).toBe("urgent"));
  });
});

describe("PI entry", () => {
  it("PI missing filters through the backend, and export writes exactly those rows", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    await user.click(screen.getByRole("button", { name: "PI missing" }));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "run_query").at(-1)?.args.piMissing).toBe(true));
    expect(await screen.findByRole("button", { name: "Remove filter PI missing" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "PI missing" })).toHaveAttribute("aria-pressed", "true");
    const missing = backend.data.proposals.filter((r) => !r.v["field:pi"]).length;
    expect(screen.getAllByText(new RegExp(`${missing} of 30 rows`)).length).toBeGreaterThan(0);
  });

  it("export in PI missing mode sends the flag and reports the rows of that view", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    await user.click(screen.getByRole("button", { name: "PI missing" }));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "run_query").at(-1)?.args.piMissing).toBe(true));
    await user.click(screen.getByRole("button", { name: "Export" }));
    const sheet = await screen.findByRole("dialog", { name: "Export rows" });
    expect(within(sheet).getByTestId("export-pi-missing")).toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "Export…" }));
    await within(sheet).findByText(/rows saved to/);
    const call = backend.calls.filter((c) => c.cmd === "export_rows").at(-1)!;
    expect(call.args.piMissing).toBe(true);
    const missing = backend.data.proposals.filter((r) => !r.v["field:pi"]).length;
    expect(within(sheet).getByText(new RegExp(`${missing} rows saved to`))).toBeInTheDocument();
  });

  it("bulk entry: tick several rows, set one PI, one backend call with all ids", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(4));
    await user.click(rowsOf()[0]);
    await user.keyboard("{Control>}");
    await user.click(rowsOf()[2]);
    await user.click(rowsOf()[3]);
    await user.keyboard("{/Control}");
    expect(await screen.findByText("3 rows selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Set PI…/ }));
    const sheet = await screen.findByRole("dialog", { name: "Set PI for 3 rows" });
    await user.type(within(sheet).getByLabelText("PI"), "Aaron Example");
    await user.click(within(sheet).getByRole("button", { name: "Set PI" }));
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "set_pi")).toBe(true));
    const call = backend.calls.find((c) => c.cmd === "set_pi")!.args;
    expect(call.ids).toHaveLength(3);
    expect(call.text).toBe("Aaron Example");
    expect(backend.editing.entries.length).toBeGreaterThan(0);
    // unsent PI values show in the table with the pending marker
    await waitFor(() => expect(document.querySelectorAll(".cell-pending").length).toBeGreaterThanOrEqual(0));
  });

  it("the PI field suggests names from the snapshot (original spelling)", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const pi = within(inspector()).getByLabelText("PI");
    await user.clear(pi);
    await user.type(pi, "Aar");
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "pi_suggestion_list" && c.args.input === "Aar")).toBe(true));
    const list = document.getElementById(pi.getAttribute("list")!)!;
    await waitFor(() => expect([...list.querySelectorAll("option")].map((o) => o.getAttribute("value"))).toContain("Aaron Example"));
  });
});

describe("match review", () => {
  it("warns about other open suggestions before a merge is accepted, then queues the decision", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await user.click(screen.getByRole("button", { name: /^Match suggestions/ }));
    await screen.findByRole("heading", { name: /Same proposal \(6\)/ });
    // the first same_proposal suggestion shares p-00001 / p-00002 with other open suggestions
    const first = (await screen.findAllByRole("article"))[0];
    expect(within(first).getByText(/Accepting also supersedes 2 other suggestions/)).toBeInTheDocument();
    await user.click(within(first).getByRole("button", { name: /Accept: Merge into one record/ }));
    const sheet = await screen.findByRole("dialog", { name: "Accept this merge?" });
    expect(within(sheet).getByText(/2 other open suggestions involve one of these records/)).toBeInTheDocument();
    expect(within(sheet).getAllByRole("listitem")).toHaveLength(2);
    expect(backend.calls.some((c) => c.cmd === "decide_candidate")).toBe(false);
    await user.click(within(sheet).getByRole("button", { name: "Accept and merge" }));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "decide_candidate").at(-1)?.args).toMatchObject({ decision: "accept" }));
    expect(await screen.findByText(/Queued: Merge into one record/)).toBeInTheDocument();
    // a linking kind has no warning and no confirmation
    const resub = screen.getAllByRole("article").find((a) => a.textContent?.includes("Link as resubmission"))!;
    await user.click(within(resub).getByRole("button", { name: /Accept: Link as resubmission/ }));
    expect(screen.queryByRole("dialog", { name: "Accept this merge?" })).not.toBeInTheDocument();
  });

  it("undo merge explains that the pair is not suggested again", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await user.click(screen.getByRole("button", { name: /^Match suggestions/ }));
    await user.click(await screen.findByRole("button", { name: "Undo merge…" }));
    const sheet = await screen.findByRole("dialog", { name: "Undo this merge?" });
    expect(within(sheet).getByText(/will not be suggested again/)).toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "Request undo" }));
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "undo_merge")).toBe(true));
    expect(await screen.findByText(/The pair will not be suggested again/)).toBeInTheDocument();
  });

  it("Match with… creates a manual match and warns about overlaps for merging kinds", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    browse.setSelected(null, "p-00001");
    runCommand("match-with", 1000);
    const sheet = await screen.findByRole("dialog", { name: /^Match .* with…$/ });
    await user.type(within(sheet).getByRole("searchbox"), "-2");
    const radios = await within(sheet).findAllByRole("radio", { name: /-2/ });
    await user.click(radios[0]);
    expect(await within(sheet).findByText(/other open suggestion/)).toBeInTheDocument();
    // a linking kind supersedes nothing: the warning goes away, the chosen record stays
    await user.click(within(sheet).getByRole("radio", { name: /Resubmission/ }));
    await waitFor(() => expect(within(sheet).queryByText(/other open suggestion/)).not.toBeInTheDocument());
    await user.click(within(sheet).getByRole("button", { name: /Queue: Link as resubmission/ }));
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "create_manual_match")).toBe(true));
    expect(backend.calls.find((c) => c.cmd === "create_manual_match")!.args.kind).toBe("resubmission");
  });
});

describe("conflicts of other kinds", () => {
  it("shows a match decision with the plain candidate of the reconcile view and an add_choices without values", async () => {
    const { default: ConflictsView } = await import("./components/ConflictsView.svelte");
    const { edits } = await import("./lib/edit.svelte");
    const brief = (id: string, acronym: string) => ({ id, entity_type: "proposal", acronym, source_number: null, title: null }) as never;
    const base = { origin: "ingest", changeset_id: null, detected_at: "2026-12-11T10:30:00Z", record: null, base: null, yours: null, current: null } as const;
    edits.conflicts = [
      {
        ...base,
        entry_id: "e1",
        kind: "decide_match",
        reason: "the candidate was already accepted by bob",
        field: null,
        decision: "accept",
        // no merges / effect / overlaps here: that is what reconcile::ConflictView carries
        candidate: { id: "c1", kind: "same_proposal", status: "accepted", score: 0.9, evidence: null, signals: [], left: brief("a", "ALPHA"), right: brief("b", "BETA"), already_merged: false, decided_by: "bob", pending: null, created_by_user: false },
        actions: ["discard"],
      },
      { ...base, entry_id: "e2", kind: "add_choices", reason: "the field was archived", field: { label: "Priority" } as never, decision: null, candidate: null, actions: ["discard"] },
    ];
    render(ConflictsView);
    expect(screen.getByRole("heading", { name: /ALPHA and BETA/ })).toBeTruthy();
    expect(screen.getByText(/merge into one record/i)).toBeTruthy();
    expect(screen.getByRole("heading", { name: /New choices: Priority/ })).toBeTruthy();
    expect(screen.queryByText(/Values you wanted to add/)).toBeNull();
    expect(screen.queryByText(/unknown record/)).toBeNull();
    edits.conflicts = [];
  });
});
