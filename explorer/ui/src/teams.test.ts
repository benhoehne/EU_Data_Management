import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App.svelte";
import { runCommand } from "./lib/commands";
import { edits } from "./lib/edit.svelte";
import { teams as teamStore } from "./lib/teams.svelte";
import { defaultFieldTeam, groupColumns, groupFields, listedColumns, memberChoices, nameKey, teamsOfName } from "./lib/teams";
import type { Column, EditField, TeamView } from "./lib/types";
import { resetState, useMock } from "./test/util";

beforeEach(() => {
  resetState();
  history.replaceState(null, "", "/");
});

function field(key: string, team?: string, editable?: boolean): EditField {
  return {
    field: { id: `f-${key}`, entity_type: "proposal", key, label: key, field_type: "text", is_match_key: false, choices: null, owner: "user", archived: false, pending: false, ...(team ? { team_key: team } : {}) },
    value: null, version: 0, updated_by: null, updated_at: null, pending: null, effective: null, inherited_from: null, inherited_value: null, suggestions: [],
    ...(team ? { team_label: team.toUpperCase(), editable_by_me: editable } : {}),
  };
}
const col = (key: string, team?: string): Column => ({ key, label: key, kind: "text", filter: "none", default: false, ...(team ? { team_key: team } : {}) });
const view = (key: string, label: string, members: string[], mine = false): TeamView => ({ key, label, members, mine });

describe("grouping (pure)", () => {
  it("puts my team first, then the shared fields, then one group per other team", () => {
    const fields = [field("pi"), field("b1", "tb", false), field("a1", "ta", true), field("notes"), field("a2", "ta", true), field("c1", "tc", false)];
    const g = groupFields(fields, ["ta"]);
    expect(g.mine.map((x) => [x.team_key, x.items.map((f) => f.field.key)])).toEqual([["ta", ["a1", "a2"]]]);
    expect(g.shared.map((f) => f.field.key)).toEqual(["pi", "notes"]);
    expect(g.others.map((x) => x.team_key)).toEqual(["tb", "tc"]);
  });

  it("makes one section per team of a user in several teams, in the order of the teams list", () => {
    const g = groupFields([field("b1", "tb", true), field("a1", "ta", true)], ["tb", "ta"]);
    expect(g.mine.map((x) => x.team_key)).toEqual(["tb", "ta"]);
  });

  it("trusts the core's editable flag when the team list is not there yet, and has no team group without team fields", () => {
    expect(groupFields([field("a1", "ta", true)], []).mine).toHaveLength(1);
    const plain = groupFields([field("pi"), field("notes")], []);
    expect(plain.mine).toEqual([]);
    expect(plain.others).toEqual([]);
    expect(plain.shared).toHaveLength(2);
  });

  it("groups columns by team and hides other teams' columns unless they are shown", () => {
    const columns = [col("title"), col("field:pi"), col("field:a", "ta"), col("field:b", "tb")];
    expect(listedColumns(columns, ["ta"], false).map((c) => c.key)).toEqual(["title", "field:pi", "field:a"]);
    expect(listedColumns(columns, ["ta"], true)).toHaveLength(4);
    const g = groupColumns(columns, ["ta"], [{ key: "ta", label: "Team A" }]);
    expect(g.general.map((c) => c.key)).toEqual(["title", "field:pi"]);
    expect(g.mine[0]).toMatchObject({ team_key: "ta", label: "Team A" });
    expect(g.others[0]).toMatchObject({ team_key: "tb", label: "tb" }); // unknown label: the key
  });

  it("defaults the add-field team to the user's team if there is exactly one", () => {
    expect(defaultFieldTeam([{ key: "ta", label: "A" }])).toBe("ta");
    expect(defaultFieldTeam([])).toBeNull();
    expect(defaultFieldTeam([{ key: "ta", label: "A" }, { key: "tb", label: "B" }])).toBeNull();
  });

  it("matches names the way the core does", () => {
    expect(nameKey("Person 1")).toBe("person_1");
    expect(nameKey("Person_1")).toBe("person_1");
    const teams = [view("ta", "A", ["Person 1", "Bo"]), view("tb", "B", ["Person_1"])];
    expect(teamsOfName(teams, "person 1").map((t) => t.key)).toEqual(["ta", "tb"]);
    // two spellings of one person are one choice, listed with both teams
    expect(memberChoices(teams).map((c) => [c.name, c.teams.map((t) => t.key)])).toEqual([["Bo", ["ta"]], ["Person 1", ["ta", "tb"]]]);
  });
});

const rowsOf = () => screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"));
const inspector = () => screen.getByRole("complementary", { name: "Inspector" });

async function openFirstRow(user: ReturnType<typeof userEvent.setup>) {
  await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
  await user.click(rowsOf()[1]);
  await within(inspector()).findByLabelText("PI");
}

describe("inspector", () => {
  it("a member edits the team field under 'My team'; shared fields follow; the other team is collapsed and read-only", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "Alice Example" } });
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const ins = within(inspector());
    await ins.findByRole("heading", { name: "My team: Team Alpha" });
    const headings = ins.getAllByRole("heading", { level: 4 }).map((h) => h.textContent);
    // B9a: Alice also owns the mock's personal field, which sits right after her team's fields
    expect(headings).toEqual(["My team: Team Alpha", "My fields", "Shared fields"]);
    const review = ins.getByLabelText("Review state");
    await user.selectOptions(review, "Approved");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args.input).toBe("Approved"));
    // Team Beta: collapsed, read-only, with the honest note
    const other = inspector().querySelector("details.team-others") as HTMLDetailsElement;
    expect(other).not.toBeNull();
    expect(other.open).toBe(false);
    expect(within(other).getByText("Other team: Team Beta")).toBeInTheDocument();
    const note = within(other).getByText("Only members of Team Beta can change this field.");
    expect(note).toBeInTheDocument();
    expect(within(other).queryByRole("textbox")).not.toBeInTheDocument(); // text, not a disabled input
    expect(within(other).queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("a non-member sees every team field read-only under 'Other team' and nothing is sent", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const ins = within(inspector());
    expect(ins.queryByRole("heading", { name: /^My team/ })).not.toBeInTheDocument();
    expect(ins.getAllByText(/^Other team: /)).toHaveLength(2);
    expect(ins.getByText("Only members of Team Alpha can change this field.")).toBeInTheDocument();
    expect(ins.queryByRole("combobox", { name: "Review state" })).not.toBeInTheDocument();
    expect(ins.queryByRole("textbox", { name: "Budget note" })).not.toBeInTheDocument();
    // global fields stay open
    expect(ins.getByLabelText("PI")).toBeEnabled();
    expect(backend.calls.some((c) => c.cmd === "set_field_value")).toBe(false);
  });

  it("without teams in the snapshot the section stays as before (no team headings)", async () => {
    const backend = useMock();
    // an older snapshot: the backend answers without any team data
    const original = backend.handler;
    const stripped = (cmd: string, args: any) => {
      const out = original(cmd, args) as any;
      if (cmd === "list_teams") return [];
      if (cmd === "edit_state" && out) return { ...out, fields: out.fields.filter((f: any) => !f.field.team_key) };
      return out;
    };
    const { mockIPC } = await import("@tauri-apps/api/mocks");
    mockIPC(stripped as never, { shouldMockEvents: true });
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    expect(within(inspector()).queryAllByRole("heading", { level: 4 })).toHaveLength(0);
  });
});

describe("column chooser", () => {
  it("lists my team's columns and hides other teams' until the one toggle is on; the choice is not destructive", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "Alice Example" } });
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await user.click(screen.getByRole("button", { name: "Columns" }));
    const panel = await screen.findByRole("heading", { name: "Columns" });
    const area = panel.parentElement!.parentElement!;
    const chooser = within(area);
    expect(chooser.getByRole("heading", { name: "My team: Team Alpha" })).toBeInTheDocument();
    expect(chooser.getByRole("checkbox", { name: "Review state" })).toBeInTheDocument();
    expect(chooser.queryByRole("checkbox", { name: "Budget note" })).not.toBeInTheDocument();
    await user.click(chooser.getByRole("checkbox", { name: "Review state" }));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "run_query").at(-1)?.args.request.columns).toContain("field:review_state"));
    // the toggle brings the other team in; ticking its column adds it to the request (and so to an export)
    await user.click(chooser.getByRole("checkbox", { name: "Show other teams' fields" }));
    expect(await chooser.findByRole("heading", { name: "Other team: Team Beta" })).toBeInTheDocument();
    await user.click(chooser.getByRole("checkbox", { name: "Budget note" }));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "run_query").at(-1)?.args.request.columns).toContain("field:budget_note"));
    // switching it off hides the column again without unticking it
    await user.click(chooser.getByRole("checkbox", { name: "Show other teams' fields" }));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "run_query").at(-1)?.args.request.columns).not.toContain("field:budget_note"));
    expect(JSON.parse(localStorage.getItem("columns:proposals")!)).toContain("field:budget_note");
    await user.click(chooser.getByRole("checkbox", { name: "Show other teams' fields" }));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "run_query").at(-1)?.args.request.columns).toContain("field:budget_note"));
  });
});

describe("add field sheet", () => {
  async function sheetFor(user: string) {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user } });
    const ui = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "list_teams")).toBe(true));
    runCommand("add-field", 1000);
    const sheet = await screen.findByRole("dialog", { name: "Add field" });
    return { backend, ui, sheet: within(sheet) };
  }

  it("defaults to the user's team when there is exactly one, offering only the user's own teams", async () => {
    const { sheet, ui, backend } = await sheetFor("Alice Example");
    const team = sheet.getByLabelText("Team") as HTMLSelectElement;
    await waitFor(() => expect(team.value).toBe("team_alpha"));
    expect([...team.options].map((o) => o.textContent)).toEqual(["Team Alpha", "Shared (all)"]);
    expect(sheet.getByText("Only members of Team Alpha can change this field.")).toBeInTheDocument();
    await ui.type(sheet.getByLabelText("Name"), "Stage");
    await ui.click(sheet.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "define_field")).toBe(true));
    expect(backend.calls.find((c) => c.cmd === "define_field")!.args.team).toBe("team_alpha");
    expect(backend.editing.entries.find((e) => e.op === "define_field")!.fieldDef!.team_key).toBe("team_alpha");
  });

  it("defaults to Shared when the user is in several teams or in none, and sends no team", async () => {
    for (const [name, options] of [["Bob Sample", ["Team Alpha", "Team Beta", "Shared (all)"]], ["tester", ["Shared (all)"]]] as const) {
      resetState();
      const { sheet, ui, backend } = await sheetFor(name);
      const team = sheet.getByLabelText("Team") as HTMLSelectElement;
      expect(team.value).toBe("");
      expect([...team.options].map((o) => o.textContent)).toEqual(options);
      await ui.type(sheet.getByLabelText("Name"), "Stage");
      await ui.click(sheet.getByRole("button", { name: "Add field" }));
      await waitFor(() => expect(backend.calls.some((c) => c.cmd === "define_field")).toBe(true));
      expect(backend.calls.find((c) => c.cmd === "define_field")!.args.team).toBeNull();
      document.body.innerHTML = "";
    }
  });
});

describe("conflicts view", () => {
  it("shows the reason of a team refusal and only Discard", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    // an app older than this version queued the edit; the ingest refused it
    backend.editing.entries.push({
      id: "e-x", op: "set_value", state: "conflict", entity: "proposals", record: "p-00001", field: "f-rst-p", from: null, to: "Approved",
      reason: "only members of Team Alpha can change this field",
    });
    backend.editing.sim.applyNext = "applied";
    await user.click(screen.getByRole("button", { name: /Conflicts/ }));
    expect(await screen.findByText(/only members of Team Alpha can change this field/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Discard my change" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Re-apply on current" })).not.toBeInTheDocument();
    expect(screen.getByText(/This field belongs to Team Alpha, and only its members can change it/)).toBeInTheDocument();
  });
});

describe("Settings identity picker", () => {
  function open() {
    history.replaceState(null, "", "/?window=settings");
  }

  it("picks the name from the published members, shows its teams and saves the same setting", async () => {
    open();
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "tester" } });
    const user = userEvent.setup();
    render(App);
    const pick = (await screen.findByRole("combobox", { name: "Your name" })) as HTMLSelectElement;
    await waitFor(() => expect([...pick.options].length).toBeGreaterThan(1));
    expect([...pick.options].map((o) => o.textContent)).toEqual([
      "Alice Example (Team Alpha)",
      "anna", // B11: an author of published changes is a known name without a team
      "Bob Sample (Team Alpha, Team Beta)",
      "Carol Demo (Team Beta)",
      "New name…",
    ]);
    // tester is unknown: "New name…" with the free text filled in
    await waitFor(() => expect(pick.value).toBe("__other__"));
    expect(screen.getByLabelText("New name")).toHaveValue("tester");
    expect(screen.getByText("You are not in a team.")).toBeInTheDocument();
    await user.selectOptions(pick, "Bob Sample");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "save_settings").at(-1)?.args.userName).toBe("Bob Sample"));
    expect(await screen.findByText("Your teams: Team Alpha, Team Beta")).toBeInTheDocument();
    expect(screen.queryByLabelText("New name")).not.toBeInTheDocument();
    expect(screen.getByText(/This is how others see your edits/)).toBeInTheDocument();
    // back to a free-text name
    await user.selectOptions(pick, "New name…");
    const other = await screen.findByLabelText("New name");
    await user.clear(other);
    await user.type(other, "Someone Else{Tab}");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "save_settings").at(-1)?.args.userName).toBe("Someone Else"));
  });

  it("keeps a plain text field when the snapshot has no teams", async () => {
    open();
    const backend = useMock();
    const original = backend.handler;
    const { mockIPC } = await import("@tauri-apps/api/mocks");
    mockIPC(((cmd: string, args: any) => (cmd === "list_teams" ? [] : original(cmd, args))) as never, { shouldMockEvents: true });
    render(App);
    const name = await screen.findByRole("textbox", { name: "Your name" });
    await waitFor(() => expect(name).toHaveValue("tester"));
    expect(screen.queryByRole("combobox", { name: "Your name" })).not.toBeInTheDocument();
  });
});

// ---- B11: self-service team (contract v1.6) ----
describe("self-service team (B11)", () => {
  function openSettings() {
    history.replaceState(null, "", "/?window=settings");
  }

  it("known names list members and other authors once; the operator's spelling wins", () => {
    const teams = [view("ta", "A", ["Person 1"])];
    expect(memberChoices(teams, ["Person_1", "anna", "Zed"]).map((c) => [c.name, c.teams.length])).toEqual([["anna", 0], ["Person 1", 1], ["Zed", 0]]);
  });

  it("Settings offers the published teams and 'No team'; choosing one queues set_team and says it is pending", async () => {
    openSettings();
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "tester" } });
    const user = userEvent.setup();
    render(App);
    const group = await screen.findByRole("group", { name: "Your team" });
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((r) => (r.closest("label") as HTMLElement).textContent?.trim())).toEqual(["Team Alpha", "Team Beta", "No team"]);
    expect(within(group).getByRole("radio", { name: "No team" })).toBeChecked();
    expect(screen.getByText("You are not in a team.")).toBeInTheDocument();
    await user.click(within(group).getByRole("radio", { name: "Team Alpha" }));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_team").at(-1)?.args.teamKey).toBe("team_alpha"));
    expect(await screen.findByText("Pending – applies after sending: join Team Alpha.")).toBeInTheDocument();
    expect(within(group).getByRole("radio", { name: "Team Alpha" })).toBeChecked();
    // a second choice replaces the queued one (one team at a time); going back drops it
    await user.click(within(group).getByRole("radio", { name: "Team Beta" }));
    expect(await screen.findByText("Pending – applies after sending: join Team Beta.")).toBeInTheDocument();
    expect(backend.editing.entries.filter((e) => e.op === "set_team")).toHaveLength(1);
    await user.click(within(group).getByRole("radio", { name: "No team" }));
    await waitFor(() => expect(screen.getByText("You are not in a team.")).toBeInTheDocument());
    expect(backend.editing.entries.filter((e) => e.op === "set_team")).toHaveLength(0);
    // the shell tells the main window after every change
    expect(backend.calls.filter((c) => c.cmd === "set_team")).toHaveLength(3);
  });

  it("a user in a team sees it selected and can leave; leaving is pending too", async () => {
    openSettings();
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "Alice Example" } });
    const user = userEvent.setup();
    render(App);
    const group = await screen.findByRole("group", { name: "Your team" });
    await waitFor(() => expect(within(group).getByRole("radio", { name: "Team Alpha" })).toBeChecked());
    expect(screen.getByText("Your team: Team Alpha")).toBeInTheDocument();
    await user.click(within(group).getByRole("radio", { name: "No team" }));
    expect(await screen.findByText("Pending – applies after sending: leave your team.")).toBeInTheDocument();
    expect(backend.editing.entries.find((e) => e.op === "set_team")?.team).toBeNull();
  });

  it("an unknown team is refused with the core's wording", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "tester" } });
    await expect(Promise.resolve().then(() => backend.handler("set_team", { teamKey: "team_nope" }))).rejects.toBe("unknown team 'team_nope'");
  });

  it("the inspector makes the joined team's fields editable at once, marked pending, and the ingest then confirms it", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "tester" } });
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    let ins = within(inspector());
    expect(ins.queryByRole("combobox", { name: "Review state" })).not.toBeInTheDocument(); // read-only before
    backend.handler("set_team", { teamKey: "team_alpha" }); // chosen in the Settings window
    await ins.findByRole("heading", { name: /My team: Team Alpha/ });
    ins = within(inspector());
    expect(ins.getByText(/pending – applies after sending/)).toBeInTheDocument();
    const review = await ins.findByRole("combobox", { name: "Review state" });
    await user.selectOptions(review, "Approved");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args.input).toBe("Approved"));
    // sent and ingested: the team is the user's in the snapshot, no pending mark any more
    backend.handler("send_changes", {});
    backend.editing.ingest();
    expect(backend.handler("team_status", {})).toMatchObject({ current: "team_alpha", pending: false, effective: "team_alpha" });
  });

  it("discarding the queued join takes the pending mark and the editing rights away again", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "tester" } });
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    backend.handler("set_team", { teamKey: "team_alpha" });
    await within(inspector()).findByRole("combobox", { name: "Review state" });
    expect(teamStore.pendingJoin).toBe("team_alpha");
    await edits.discard([backend.editing.entries.find((e) => e.op === "set_team")!.id]);
    await waitFor(() => expect(teamStore.pendingJoin).toBeNull());
    await waitFor(() => expect(within(inspector()).queryByRole("combobox", { name: "Review state" })).not.toBeInTheDocument());
    expect(within(inspector()).queryByText(/pending – applies after sending/)).not.toBeInTheDocument();
  });
});
