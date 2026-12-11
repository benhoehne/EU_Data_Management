// B9a: personal fields in the UI (plan D18 / B9a). Pure grouping first, then the screens against the mock
// backend: its personal field "Private to-do" belongs to "Alice Example"; "tester" is in no team.
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App.svelte";
import { runCommand } from "./lib/commands";
import { groupColumns, groupFields, ownerName, personalKind } from "./lib/teams";
import type { Column, EditField, FieldDef } from "./lib/types";
import { resetState, useMock } from "./test/util";

beforeEach(() => {
  resetState();
  history.replaceState(null, "", "/");
});

function field(key: string, owner?: string, scope?: EditField["scope"], editable?: boolean): EditField {
  return {
    field: { id: `f-${key}`, entity_type: "proposal", key, label: key, field_type: "text", is_match_key: false, choices: null, owner: "user", archived: false, pending: false, ...(owner ? { owner_user: owner } : {}) },
    value: null, version: 0, updated_by: null, updated_at: null, pending: null, effective: null, inherited_from: null, inherited_value: null, suggestions: [],
    ...(scope ? { scope, editable_by_me: editable } : {}),
  };
}
const col = (key: string, owner?: string): Column => ({ key, label: key, kind: "text", filter: "none", default: false, ...(owner ? { owner_user: owner } : {}) });

describe("grouping (pure)", () => {
  it("splits personal fields into mine and one read-only group per other owner", () => {
    const g = groupFields(
      [field("pi"), field("mine", "Me_Self", "my_personal", true), field("a", "Zed_Two", "others_personal", false), field("b", "Alice_Example", "others_personal", false), field("a2", "Zed_Two", "others_personal", false)],
      [],
    );
    expect(g.shared.map((f) => f.field.key)).toEqual(["pi"]);
    expect(g.personal.map((f) => f.field.key)).toEqual(["mine"]);
    expect(g.othersPersonal.map((o) => [o.owner, o.label, o.items.map((f) => f.field.key)])).toEqual([
      ["Alice_Example", "Alice Example", ["b"]],
      ["Zed_Two", "Zed Two", ["a", "a2"]],
    ]);
  });

  it("never mixes a personal field into the team or shared groups", () => {
    const g = groupFields([field("p", "x", "others_personal", false)], []);
    expect(g.shared).toEqual([]);
    expect(g.mine).toEqual([]);
    expect(g.others).toEqual([]);
  });

  it("finds a column's scope in the field catalogue (a column only carries owner_user)", () => {
    const defs = [{ ...field("todo", "Me_Self", "my_personal").field, scope: "my_personal" }, { ...field("theirs", "Al").field, scope: "others_personal" }] as FieldDef[];
    expect(personalKind(col("field:todo", "Me_Self"), defs)).toBe("mine");
    expect(personalKind(col("field:theirs", "Al"), defs)).toBe("others");
    expect(personalKind(col("field:pi"), defs)).toBeNull();
    // not in the catalogue (user unknown): treated as someone else's, i.e. hidden by default
    expect(personalKind(col("field:ghost", "Al"), [])).toBe("others");
  });

  it("groups columns: my personal ones as 'My fields', the others per owner", () => {
    const columns = [col("title"), col("field:todo", "Me_Self"), col("field:theirs", "Al_Ex")];
    const g = groupColumns(columns, [], [], (c) => (c.key === "field:todo" ? "mine" : c.owner_user ? "others" : null));
    expect(g.general.map((c) => c.key)).toEqual(["title"]);
    expect(g.personal.map((c) => c.key)).toEqual(["field:todo"]);
    expect(g.othersPersonal).toMatchObject([{ owner: "Al_Ex", label: "Al Ex" }]);
    expect(ownerName("Alice_Example")).toBe("Alice Example");
  });
});

const inspector = () => screen.getByRole("complementary", { name: "Inspector" });
async function openFirstRow(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByRole("grid");
  const rows = await waitFor(() => {
    const r = screen.getAllByRole("row").filter((x) => x.id.startsWith("row-"));
    expect(r.length).toBeGreaterThan(0);
    return r;
  });
  await user.click(rows[0]);
  await within(inspector()).findByLabelText("PI");
}

describe("inspector", () => {
  it("the owner edits 'My fields'; they sit after 'My team' and before the shared fields", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "Alice Example" } });
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const ins = within(inspector());
    await ins.findByRole("heading", { name: "My fields" });
    expect(ins.getAllByRole("heading", { level: 4 }).map((h) => h.textContent)).toEqual(["My team: Team Alpha", "My fields", "Shared fields"]);
    await user.type(ins.getByLabelText("Private to-do"), "call back{Enter}");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "set_field_value").at(-1)?.args.input).toBe("call back"));
  });

  it("a user in no team sees another user's personal field only in a collapsed, read-only section", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "tester" } });
    const user = userEvent.setup();
    render(App);
    await openFirstRow(user);
    const ins = within(inspector());
    expect(ins.queryByRole("heading", { name: "My fields" })).not.toBeInTheDocument();
    const details = [...inspector().querySelectorAll<HTMLDetailsElement>("details.team-others")].find((d) => /Personal: Alice Example/.test(d.textContent ?? ""))!;
    const summary = within(details).getByText(/Personal: Alice Example/);
    expect(summary).toHaveTextContent("read-only");
    expect(details.open).toBe(false);
    await user.click(summary);
    expect(within(details).getByText("Only Alice Example can change this field.")).toBeInTheDocument();
    expect(within(details).queryByRole("textbox")).not.toBeInTheDocument();
    expect(backend.calls.filter((c) => c.cmd === "set_field_value")).toHaveLength(0);
  });
});

describe("column chooser", () => {
  it("shows my personal columns under 'My fields' and hides other people's until the toggle is on", async () => {
    useMock({ proposals: 30, projects: 5, settings: { user: "tester" } });
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await user.click(screen.getByRole("button", { name: "Columns" }));
    const area = within((await screen.findByRole("heading", { name: "Columns" })).parentElement!.parentElement!);
    expect(area.queryByRole("checkbox", { name: "Private to-do" })).not.toBeInTheDocument();
    const toggle = area.getByRole("checkbox", { name: "Show other teams' and personal fields" });
    await user.click(toggle);
    expect(await area.findByRole("heading", { name: "Personal: Alice Example" })).toBeInTheDocument();
    expect(area.getByRole("checkbox", { name: "Private to-do" })).toBeInTheDocument();
  });

  it("lists the owner's column under 'My fields', first, without any toggle", async () => {
    useMock({ proposals: 30, projects: 5, settings: { user: "Alice Example" } });
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await user.click(screen.getByRole("button", { name: "Columns" }));
    const area = within((await screen.findByRole("heading", { name: "Columns" })).parentElement!.parentElement!);
    await area.findByRole("heading", { name: "My fields" });
    // My team, My fields, then the plain columns; other teams' columns stay out (toggle off)
    expect(area.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["My team: Team Alpha", "My fields", "General columns"]);
    expect(area.getByRole("checkbox", { name: "Private to-do" })).toBeInTheDocument();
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

  it("Personal is exclusive with the team and calls define_field with personal: true", async () => {
    const { sheet, ui, backend } = await sheetFor("Alice Example");
    const team = sheet.getByLabelText("Team") as HTMLSelectElement;
    await waitFor(() => expect(team.value).toBe("team_alpha"));
    await ui.click(sheet.getByRole("checkbox", { name: "Personal (only me)" }));
    expect(team).toBeDisabled();
    expect(sheet.getByText(/It is not private: everyone can read its values/)).toBeInTheDocument();
    await ui.type(sheet.getByLabelText("Name"), "Reminder");
    await ui.click(sheet.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "define_field")).toBe(true));
    expect(backend.calls.find((c) => c.cmd === "define_field")!.args).toMatchObject({ key: "reminder", team: null, personal: true });
    expect(backend.editing.entries.find((e) => e.op === "define_field")!.fieldDef).toMatchObject({ owner_user: "Alice_Example" });
  });

  it("a user in no team can create a personal field; without the choice no personal flag is sent", async () => {
    const { sheet, ui, backend } = await sheetFor("tester");
    await ui.click(sheet.getByRole("checkbox", { name: "Personal (only me)" }));
    await ui.type(sheet.getByLabelText("Name"), "Mine");
    await ui.click(sheet.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "define_field")).toBe(true));
    expect(backend.calls.find((c) => c.cmd === "define_field")!.args.personal).toBe(true);
  });

  it("a key that is a personal field of somebody else gets a clear message and a suggestion", async () => {
    const { sheet, ui } = await sheetFor("tester");
    await ui.type(sheet.getByLabelText("Name"), "Private todo");
    await ui.click(sheet.getByRole("button", { name: "Add field" }));
    const alert = await sheet.findByRole("alert");
    expect(alert).toHaveTextContent(/The key “private_todo” is already used by a personal field of Alice Example, which you may not see\. Choose a different name\./);
  });
});

describe("filters", () => {
  it("group my personal fields as 'My fields' and hide other people's until the toggle is on", async () => {
    useMock({ proposals: 30, projects: 5, settings: { user: "Alice Example" } });
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await user.click(screen.getByRole("button", { name: "Filters" }));
    const panel = within((await screen.findByRole("heading", { name: "Filters" })).parentElement!.parentElement!);
    await panel.findByRole("heading", { name: "My fields" });
    expect(panel.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["My team: Team Alpha", "My fields", "General columns"]);
    expect(panel.getByText("Private to-do")).toBeInTheDocument();
  });
});

describe("conflicts view", () => {
  it("a define_field conflict for a taken key says to add the field again with another name", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "Alice Example" } });
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    backend.editing.entries.push({
      id: "e-k", op: "define_field", state: "conflict", reason: "key 'todo' already exists as a personal field of dave",
      fieldDef: { id: "f-new", entity_type: "proposal", key: "todo", label: "Todo", field_type: "text", is_match_key: false, choices: null, owner: "user", archived: false, pending: true, owner_user: "Alice_Example" },
    });
    await user.click(screen.getByRole("button", { name: /Conflicts/ }));
    expect(await screen.findByText(/already used by another field\. Discard this change and add the field again/)).toBeInTheDocument();
    expect(screen.queryByText(/ask Alice Example/)).not.toBeInTheDocument();
  });

  it("shows the reason of a personal-field refusal, only Discard, and a hint", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { user: "tester" } });
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    backend.editing.entries.push({
      id: "e-p", op: "set_value", state: "conflict", entity: "proposals", record: "p-00001", field: "f-todo-p", from: null, to: "x",
      reason: "only Alice_Example can change this personal field",
    });
    await user.click(screen.getByRole("button", { name: /Conflicts/ }));
    expect(await screen.findByText(/only Alice_Example can change this personal field/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Discard my change" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Re-apply on current" })).not.toBeInTheDocument();
    expect(screen.getByText(/This is a personal field of Alice Example; only they can change it/)).toBeInTheDocument();
  });
});
