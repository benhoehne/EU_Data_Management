// B14: the team of a proposal or project. Pure helpers (colour, what the user may do, bulk preview, sidebar views)
// and the screens against the mock backend (badge, inspector picker, bulk sheet, sidebar views, saved filters).
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App.svelte";
import { browse, teamBesideAcronym } from "./lib/browse.svelte";
import { runCommand } from "./lib/commands";
import { edits } from "./lib/edit.svelte";
import { savedFilters } from "./lib/saved-filters.svelte";
import { DICTIONARIES, LOCALES } from "./lib/i18n/index.svelte";
import {
  activeTeamView,
  bulkPreview,
  choiceFor,
  refusalReason,
  summarizeOutcome,
  teamColor,
  teamViewValues,
  TEAM_COLORS,
  type RecordTeamInfo,
} from "./lib/record-team";
import { teamReasonText } from "./lib/team-text";
import { resetState, useMock } from "./test/util";

beforeEach(() => {
  resetState();
  history.replaceState(null, "", "/");
});

const T = [{ key: "a" }, { key: "b" }, { key: "c" }, { key: "d" }, { key: "e" }, { key: "f" }, { key: "g" }];

function info(over: Partial<RecordTeamInfo> = {}): RecordTeamInfo {
  return {
    id: "r1", entity_type: "proposal", team_key: null, team_label: null, inherited: false, inherited_from: null, own_team_key: null,
    pending: null, peer: null, may_change: true, reason: null, claim_only: false, allowed_teams: ["a", "b"], can_release: false, ...over,
  };
}

describe("badge colour", () => {
  it("is the position in the teams list modulo the palette, and neutral for an unknown or no team", () => {
    expect(T.slice(0, 6).map((t) => teamColor(t.key, T))).toEqual([1, 2, 3, 4, 5, 6]);
    expect(teamColor("g", T)).toBe(1); // the seventh team wraps around
    expect(TEAM_COLORS).toBe(6);
    expect(teamColor("zzz", T)).toBe(0);
    expect(teamColor(null, T)).toBe(0);
    expect(teamColor("a", [])).toBe(0);
  });

  it("is the same for the same list, whatever else changes", () => {
    expect(teamColor("c", T)).toBe(teamColor("c", [...T]));
    expect(teamColor("b", [{ key: "x" }, { key: "b" }])).toBe(2);
  });
});

describe("what the user may do (picker)", () => {
  it("an unassigned record can be assigned to any team (B14a), also one the user is not in", () => {
    const i = info({ allowed_teams: ["a", "b"] });
    expect(choiceFor(i, "a")).toEqual({ status: "allowed", reason: null });
    expect(choiceFor(i, "b")).toEqual({ status: "allowed", reason: null });
    expect(choiceFor(i, null)).toEqual({ status: "current", reason: null }); // nothing to release
  });

  it("without a team of one's own nothing can be chosen: join a team", () => {
    const i = info({ may_change: false, reason: "Join a team in Settings to assign records to it", allowed_teams: [] });
    expect(choiceFor(i, "a").reason).toEqual({ code: "join" });
    expect(choiceFor(i, null).reason).toEqual({ code: "join" });
  });

  it("a user in a team may reassign and release a record of any team; the current team is marked", () => {
    const i = info({ team_key: "a", team_label: "Team A", own_team_key: "a", allowed_teams: ["b"], can_release: true });
    expect(choiceFor(i, "a").status).toBe("current");
    expect(choiceFor(i, "b").status).toBe("allowed");
    expect(choiceFor(i, null).status).toBe("allowed");
  });

  it("a user in no team is refused everything, also on an assigned record (the only refusal left)", () => {
    const i = info({ team_key: "a", team_label: "Team A", own_team_key: "a", may_change: false, reason: "join a team first: only members of a team can assign records", allowed_teams: [] });
    expect(choiceFor(i, "b")).toEqual({ status: "refused", reason: { code: "join" } });
    expect(choiceFor(i, null).reason).toEqual({ code: "join" });
    expect(choiceFor(i, "a").status).toBe("current");
  });

  it("a project that inherits has nothing of its own to release; picking the inherited team pins it", () => {
    const p = info({ entity_type: "project", team_key: "a", team_label: "Team A", inherited: true, inherited_from: "p1", own_team_key: null, allowed_teams: ["b"], can_release: true });
    expect(choiceFor(p, null)).toEqual({ status: "current", reason: null });
    expect(choiceFor(p, "b").status).toBe("allowed");
    expect(choiceFor(p, "a").status).toBe("current"); // what it shows already
    const own = { ...p, inherited: false, inherited_from: null, own_team_key: "b", team_key: "b" };
    expect(choiceFor(own, null).status).toBe("allowed"); // release falls back to the proposal's team
  });

  it("says the reason in the app language and falls back to the core's text", () => {
    expect(teamReasonText({ code: "noRelease" })).toMatch(/no team of its own/);
    expect(teamReasonText({ code: "join" })).toMatch(/^Join a team in Settings/);
    expect(teamReasonText(null, "raw core text")).toBe("raw core text");
  });
});

describe("bulk preview and result", () => {
  const rows = [
    info({ id: "free", allowed_teams: ["a"] }),
    info({ id: "mine", team_key: "a", own_team_key: "a", allowed_teams: ["b"], can_release: true }),
    info({ id: "theirs", team_key: "b", team_label: "Team B", own_team_key: "b", allowed_teams: ["a"], can_release: true }),
    info({ id: "locked", team_key: "b", team_label: "Team B", own_team_key: "b", may_change: false, allowed_teams: [], reason: "x" }),
  ];

  it("counts what changes, what already is so and what is refused, with the reason per row", () => {
    expect(bulkPreview(rows, "a")).toEqual({
      assign: ["free", "theirs"],
      same: ["mine"],
      refused: [{ id: "locked", reason: { code: "join" } }],
    });
    const release = bulkPreview(rows, null);
    expect(release.assign).toEqual(["mine", "theirs"]);
    expect(release.same).toEqual(["free"]);
    expect(release.refused.map((r) => r.id)).toEqual(["locked"]);
  });

  it("summarises the core's answer and maps its refusals back to a reason", () => {
    const outcome = { queued: 2, replaced: 1, reverted: 1, unchanged: 3, refused: [{ entity_id: "locked", reason: "join a team first: only members of a team can assign records" }] };
    expect(summarizeOutcome(outcome)).toEqual({ changed: 3, reverted: 1, unchanged: 3, refused: 1 });
    expect(refusalReason(rows, "locked", "a")).toEqual({ code: "join" });
    expect(refusalReason(rows, "unknown", "a")).toBeNull();
    expect(refusalReason(rows, "free", "a")).toBeNull(); // not refused by the preview: the core's text is shown
  });
});

describe("sidebar views (filter presets)", () => {
  it("My team = the user's team(s) incl. a pending join, Unassigned = the blank value", () => {
    expect(teamViewValues("mine", ["a", "b"])).toEqual(["a", "b"]);
    expect(teamViewValues("mine", [])).toBeNull();
    expect(teamViewValues("unassigned", [])).toEqual(["(blank)"]);
  });

  it("recognises the view from the filter on the team column, whatever the order", () => {
    expect(activeTeamView({}, ["a"])).toBeNull();
    expect(activeTeamView({ assigned_team: ["a"] }, ["a"])).toBe("mine");
    expect(activeTeamView({ assigned_team: ["b", "a"] }, ["a", "b"])).toBe("mine");
    expect(activeTeamView({ assigned_team: ["a", "x"] }, ["a"])).toBeNull();
    expect(activeTeamView({ assigned_team: ["(blank)"] }, ["a"])).toBe("unassigned");
    expect(activeTeamView({ assigned_team: [] }, ["a"])).toBeNull();
  });
});

describe("i18n", () => {
  it("every language has the team keys with the same placeholders", () => {
    const keys = Object.keys(DICTIONARIES.en).filter((k) => /^(team\.|nav\.(teamViews|myTeam|unassigned)|ctx\.assignTeam|col\.assigned_team|cmd\.selectRowsTeam)/.test(k));
    expect(keys.length).toBeGreaterThan(30);
    for (const locale of LOCALES) {
      for (const key of keys) {
        const text = (DICTIONARIES[locale] as Record<string, string>)[key];
        expect(text, `${locale} ${key}`).toBeTruthy();
        const names = (s: string) => [...s.matchAll(/\{(\w+)/g)].map((m) => m[1]).filter((n) => n !== "plural").sort();
        expect(names(text).filter((n) => !["one", "other"].includes(n)), `${locale} ${key}`).toEqual(names((DICTIONARIES.en as Record<string, string>)[key]).filter((n) => !["one", "other"].includes(n)));
      }
    }
  });
});

// ---------------------------------------------------------------------------------------------- screens
const rowsOf = () => screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"));
const inspector = () => screen.getByRole("complementary", { name: "Inspector" });

/** Render the app on a mock with the given user and show the record `rid` (by its acronym) in the list. */
async function show(user: string, entity: "proposals" | "projects", rid: string) {
  const backend = useMock({ proposals: 30, projects: 8, settings: { user } });
  const u = userEvent.setup();
  render(App);
  await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
  if (entity === "projects") {
    await u.click(screen.getByRole("button", { name: /^Projects/ }));
    await waitFor(() => expect(browse.entity).toBe("projects"));
  }
  // the source number is unique (the acronym is a prefix of others: "-1" and "-10")
  await browse.setSearch(String(backend.data[entity].find((r) => r.id === rid)!.v.source_number));
  await waitFor(() => expect(rowsOf()).toHaveLength(1));
  return { backend, u, row: () => rowsOf()[0] };
}

const menuItems = (scope: HTMLElement) => Array.from(scope.querySelectorAll<HTMLElement>('[role^="menuitem"]'));

async function openPicker(u: ReturnType<typeof userEvent.setup>, row: HTMLElement) {
  await u.click(row);
  const pane = within(inspector());
  const trigger = await pane.findByRole("button", { name: /^Team:/ });
  await u.click(trigger);
  return { pane, trigger, menu: await pane.findByRole("menu", { name: "Choose a team" }) };
}

describe("team column", () => {
  it("shows a coloured badge with the label; unassigned shows a blank", async () => {
    const { row } = await show("Alice Example", "proposals", "p-00001");
    const badge = row().querySelector(".team-badge")!;
    expect(badge).toHaveTextContent("Team Alpha");
    expect(badge).toHaveClass("team-c1"); // first team of the list
    expect(badge).not.toHaveClass("team-inherited");
  });

  it("unassigned records show a blank, not a badge", async () => {
    const { row } = await show("Alice Example", "proposals", "p-00003");
    expect(row().querySelector(".team-badge")).toBeNull();
  });

  it("is visible by default, and a project that inherits the proposal's team shows an outlined, labelled badge", async () => {
    const { row } = await show("Alice Example", "projects", "q-00001"); // q-1 inherits p-1 (Team Alpha)
    expect(browse.visible).toContain("assigned_team");
    const badge = row().querySelector(".team-badge")!;
    expect(badge).toHaveClass("team-inherited");
    expect(badge).toHaveTextContent("Team Alpha");
    expect(badge).toHaveTextContent("inherited from the linked proposal"); // never colour or outline only
    expect(row().querySelector('[role="gridcell"][title^="Inherited"]')).not.toBeNull();
  });

  it("a project with a team of its own is a filled badge", async () => {
    const { row } = await show("Alice Example", "projects", "q-00000"); // own Team Beta
    const badge = row().querySelector(".team-badge")!;
    expect(badge).toHaveClass("team-c2");
    expect(badge).not.toHaveClass("team-inherited");
  });

  it("your unsent assignment shows the pending mark; the hidden inherited flag is not a column", async () => {
    const { backend, u, row } = await show("Alice Example", "proposals", "p-00003");
    await edits.assignTeam(["p-00003"], "team_alpha");
    await waitFor(() => expect(row().querySelector(".team-badge")).toHaveTextContent("Team Alpha"));
    expect(row().querySelector(".cell-pending")).not.toBeNull();
    expect(within(row()).getByText("Unsent change:", { exact: false })).toBeInTheDocument();
    expect(browse.shown.map((c) => c.key)).not.toContain("assigned_team_inherited");
    const request = backend.calls.filter((c) => c.cmd === "run_query").at(-1)!.args.request;
    expect(request.columns.at(-1)).toBe("assigned_team_inherited");
    void u;
  });

  it("a peer's unpublished assignment is marked like a peer's value", async () => {
    const { backend, row } = await show("Alice Example", "proposals", "p-00003");
    backend.editing.peerTeamSim.add({ entity: "proposals", rid: "p-00003", applied: { team_key: "team_beta", author: "Bob Sample", at: "2026-12-11T10:00:00Z" }, held: [] });
    await browse.refresh(false, false);
    await waitFor(() => expect(row().querySelector(".cell-peer")).not.toBeNull());
    expect(row().querySelector(".team-badge")).toHaveTextContent("Team Beta");
  });

  it("sits right after the acronym by default (in view next to the inspector); a column order the user set wins", async () => {
    expect(teamBesideAcronym(["source_number", "acronym", "title", "own_role", "assigned_team"])).toEqual(["source_number", "acronym", "assigned_team", "title", "own_role"]);
    expect(teamBesideAcronym(["title", "assigned_team"])).toEqual(["title", "assigned_team"]); // no acronym: unchanged
    useMock({ proposals: 30, projects: 5 });
    await browse.open("proposals");
    expect(browse.effective.slice(0, 4)).toEqual(["source_number", "acronym", "assigned_team", "title"]);
    await browse.moveColumn("assigned_team", "own_role", "after"); // the user moves it: the order is theirs
    expect(browse.effective.at(-1)).toBe("assigned_team");
  });

  it("the team column is added once to a stored column choice; a later hide stays hidden", async () => {
    localStorage.setItem("columns:proposals", JSON.stringify(["acronym", "title"]));
    useMock({ proposals: 30, projects: 5 });
    await browse.open("proposals");
    expect(browse.visible).toEqual(["acronym", "title", "assigned_team"]);
    await browse.setVisible(["acronym", "title"]);
    await browse.open("projects");
    await browse.open("proposals");
    expect(browse.visible).toEqual(["acronym", "title"]);
  });
});

describe("team picker in the inspector", () => {
  it("an unassigned record can go to any team, also one the user is not in; the release is not offered", async () => {
    const { backend, u, row } = await show("Alice Example", "proposals", "p-00003");
    const { pane, menu } = await openPicker(u, row());
    const alpha = within(menu).getByRole("menuitemradio", { name: /Team Alpha/ });
    const beta = within(menu).getByRole("menuitemradio", { name: /Team Beta/ });
    expect(alpha).not.toHaveAttribute("aria-disabled");
    expect(beta).not.toHaveAttribute("aria-disabled"); // B14a: the target team need not be the user's own
    const release = within(menu).getByRole("menuitem", { name: /No team/ });
    expect(release).toHaveAttribute("aria-disabled", "true"); // nothing to release
    await u.click(beta);
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "assign_team")).toHaveLength(1));
    expect(backend.calls.find((c) => c.cmd === "assign_team")!.args).toMatchObject({ entity: "proposals", ids: ["p-00003"], teamKey: "team_beta" });
    const trigger = await pane.findByRole("button", { name: /^Team: Team Beta/ });
    expect(trigger).toHaveAccessibleName(/Unsent change/);
    expect(edits.notice?.text).toMatch(/team Team Beta queued/);
    expect(backend.editing.entries.filter((e) => e.op === "assign_team")).toHaveLength(1);
  });

  it("a user without a team is told to join one", async () => {
    const { u, row } = await show("tester", "proposals", "p-00003");
    const { menu } = await openPicker(u, row());
    for (const item of menuItems(menu)) expect(item).toHaveAttribute("aria-disabled", "true");
    expect(within(menu).getAllByText("Join a team in Settings to assign records to it.").length).toBeGreaterThan(0);
  });

  it("another team's record: reassigned to the user's team or released by any user who is in a team", async () => {
    const { backend, u, row } = await show("Alice Example", "proposals", "p-00002"); // Team Beta
    const { menu } = await openPicker(u, row());
    expect(within(menu).getByRole("menuitemradio", { name: /Team Alpha/ })).not.toHaveAttribute("aria-disabled");
    expect(within(menu).getByRole("menuitem", { name: /No team/ })).not.toHaveAttribute("aria-disabled");
    expect(within(menu).queryByText(/Only members of/)).toBeNull();
    await u.click(within(menu).getByRole("menuitemradio", { name: /Team Alpha/ }));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "assign_team")).toHaveLength(1));
    expect(backend.calls.find((c) => c.cmd === "assign_team")!.args).toMatchObject({ ids: ["p-00002"], teamKey: "team_alpha" });
  });

  it("a member reassigns and releases; the project override falls back to the inherited team on release", async () => {
    const { u, row } = await show("Bob Sample", "projects", "q-00001"); // inherits Team Alpha from p-00001; Bob is in both teams
    const first = await openPicker(u, row());
    expect(within(first.menu).getByText(/inherited from proposal/)).toBeInTheDocument();
    expect(within(first.menu).getByRole("menuitem", { name: /Release own team/ })).toHaveAttribute("aria-disabled", "true"); // nothing of its own
    await u.click(within(first.menu).getByRole("menuitemradio", { name: /Team Beta/ }));
    const beta = await first.pane.findByRole("button", { name: /^Team: Team Beta/ });
    expect(beta).not.toHaveAccessibleName(/inherited/);
    await u.click(beta);
    await u.click(await first.pane.findByRole("menuitem", { name: /Release own team/ }));
    const back = await first.pane.findByRole("button", { name: /^Team: Team Alpha, inherited from proposal/ });
    expect(back).toBeInTheDocument();
  });

  it("is keyboard operable: Down opens, arrows move, Enter chooses, Escape closes without closing the inspector", async () => {
    const { u, row } = await show("Alice Example", "proposals", "p-00001"); // Team Alpha, member
    await u.click(row());
    const pane = within(inspector());
    const trigger = await pane.findByRole("button", { name: /^Team:/ });
    trigger.focus();
    await u.keyboard("{ArrowDown}");
    await pane.findByRole("menu");
    const items = menuItems(inspector());
    expect(document.activeElement).toBe(items[0]);
    await u.keyboard("{Escape}");
    expect(pane.queryByRole("menu")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(trigger);
    expect(inspector()).toHaveClass("open");
    await u.keyboard("{Enter}");
    await pane.findByRole("menu");
    await u.keyboard("{ArrowDown}{Enter}"); // Team Beta (the current team is the first, checked)
    await waitFor(() => expect(pane.getByRole("button", { name: /^Team: Team Beta/ })).toBeInTheDocument());
  });
});

describe("bulk assign", () => {
  it("queues records of any team; the ones that already are so are skipped", async () => {
    const backend = useMock({ proposals: 30, projects: 8, settings: { user: "Alice Example" } });
    const u = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    const ids = ["p-00001", "p-00002", "p-00003", "p-00004"]; // Alpha (mine), Beta (theirs), unassigned, unassigned
    browse.marked = ids;
    runCommand("assign-team", performance.now(), true);
    const dialog = await screen.findByRole("dialog", { name: /Assign 4 records to a team/ });
    const d = within(dialog);
    expect(d.getByRole("button", { name: "Assign" })).toBeDisabled();
    await u.click(d.getByRole("radio", { name: "Team Alpha" }));
    await waitFor(() => expect(d.getByText("3 records will be assigned to Team Alpha.")).toBeInTheDocument());
    expect(d.getByText(/1 already are so/)).toBeInTheDocument();
    expect(d.queryByText(/cannot be changed/)).toBeNull();
    await u.click(d.getByRole("button", { name: "Assign" }));
    await waitFor(() => expect(d.getByText("3 changes queued.")).toBeInTheDocument());
    expect(backend.calls.find((c) => c.cmd === "assign_team")!.args).toMatchObject({ entity: "proposals", ids, teamKey: "team_alpha" });
    expect(backend.editing.entries.filter((e) => e.op === "assign_team")).toHaveLength(3);
    expect(edits.notice?.text).toBe("3 team assignments queued. Send changes to share them.");
    expect(browse.marked).toEqual([]);
    await u.click(d.getByRole("button", { name: "Done" }));
  });

  it("a user in no team: every row is refused with the join hint and nothing is queued", async () => {
    const backend = useMock({ proposals: 30, projects: 8, settings: { user: "tester" } });
    const u = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    browse.marked = ["p-00002", "p-00003"];
    runCommand("assign-team", performance.now(), true);
    const d = within(await screen.findByRole("dialog", { name: /Assign 2 records to a team/ }));
    await u.click(d.getByRole("radio", { name: "Team Alpha" }));
    await waitFor(() => expect(d.getByText("2 records cannot be changed:")).toBeInTheDocument());
    expect(d.getAllByText("Join a team in Settings to assign records to it.").length).toBeGreaterThan(0);
    expect(backend.editing.entries.filter((e) => e.op === "assign_team")).toHaveLength(0);
  });

  it("without rows selected it says so; the context menu offers it with the number of rows", async () => {
    useMock({ proposals: 30, projects: 8, settings: { user: "Alice Example" } });
    const u = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    runCommand("assign-team", performance.now(), true);
    expect(edits.notice?.text).toMatch(/Select one or more rows first/);
    browse.marked = [browse.rowAt(0)!.id, browse.rowAt(1)!.id];
    await u.pointer({ keys: "[MouseRight]", target: rowsOf()[0] });
    expect(await screen.findByRole("menuitem", { name: "Assign 2 rows to a team…" })).toBeInTheDocument();
  });
});

describe("sidebar views", () => {
  it("My team and Unassigned filter the effective team and toggle; the buttons say which one is on", async () => {
    const backend = useMock({ proposals: 30, projects: 8, settings: { user: "Alice Example" } });
    const u = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    const mine = screen.getByRole("button", { name: "My team" });
    const unassigned = screen.getByRole("button", { name: "Unassigned" });
    expect(mine).toHaveAttribute("aria-pressed", "false");
    await u.click(mine);
    await waitFor(() => expect(browse.multi.assigned_team).toEqual(["team_alpha"]));
    expect(mine).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(browse.total).toBe(6)); // p-1, 6, 11, 16, 21, 26
    expect(backend.calls.filter((c) => c.cmd === "run_query").at(-1)!.args.request.multi).toContainEqual({ key: "assigned_team", values: ["team_alpha"] });
    await u.click(unassigned);
    await waitFor(() => expect(browse.multi.assigned_team).toEqual(["(blank)"]));
    expect(mine).toHaveAttribute("aria-pressed", "false");
    await waitFor(() => expect(browse.total).toBe(18)); // indexes 0, 3, 4 (mod 5) have no team
    await u.click(unassigned);
    await waitFor(() => expect(browse.multi.assigned_team).toBeUndefined());
    expect(browse.total).toBe(30);
  });

  it("they also work on projects, and from the Matches view they open the list that was shown last", async () => {
    useMock({ proposals: 30, projects: 8, settings: { user: "Alice Example" } });
    const u = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    await u.click(screen.getByRole("button", { name: /^Projects/ }));
    await waitFor(() => expect(browse.entity).toBe("projects"));
    await u.click(screen.getByRole("button", { name: "My team" }));
    await waitFor(() => expect(browse.multi.assigned_team).toEqual(["team_alpha"]));
    // projects inherit the proposal's team (q-n -> p-n); q-0 and q-7 have Team Beta of their own
    await waitFor(() => expect(browse.total).toBeGreaterThan(0));
    await u.click(screen.getByRole("button", { name: /^Match suggestions/ }));
    await u.click(screen.getByRole("button", { name: "Unassigned" }));
    await waitFor(() => expect(browse.multi.assigned_team).toEqual(["(blank)"]));
    expect(screen.getByRole("grid")).toBeInTheDocument();
  });

  it("without a team My team is disabled and says why; Unassigned still works", async () => {
    useMock({ proposals: 30, projects: 8, settings: { user: "tester" } });
    const u = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    const mine = screen.getByRole("button", { name: "My team" });
    expect(mine).toHaveAttribute("aria-disabled", "true");
    expect(mine).toHaveAccessibleDescription("Join a team in Settings to use this view.");
    await u.click(mine);
    expect(browse.multi.assigned_team).toBeUndefined();
    await u.click(screen.getByRole("button", { name: "Unassigned" }));
    await waitFor(() => expect(browse.multi.assigned_team).toEqual(["(blank)"]));
  });

  it("a pending team join counts as the user's team", async () => {
    const backend = useMock({ proposals: 30, projects: 8, settings: { user: "tester" } });
    const u = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    backend.handler("set_team", { teamKey: "team_beta" });
    const { teams } = await import("./lib/teams.svelte");
    await teams.loadStatus();
    await u.click(await screen.findByRole("button", { name: "My team" }));
    await waitFor(() => expect(browse.multi.assigned_team).toEqual(["team_beta"]));
  });
});

describe("saved filters with the team column", () => {
  it("a condition on the team column is saved by its column key and applied in the other view", async () => {
    useMock({ proposals: 30, projects: 8, settings: { user: "Alice Example" } });
    await browse.open("proposals");
    await browse.toggleMulti("assigned_team", "team_beta");
    expect(savedFilters.save("Beta work")).toBe("saved");
    expect(savedFilters.list[0].multi).toEqual({ assigned_team: ["team_beta"] });
    expect(savedFilters.list[0].labels.assigned_team).toBe("Team");
    await browse.open("projects");
    expect(browse.multi).toEqual({});
    await savedFilters.apply("Beta work");
    expect(browse.multi).toEqual({ assigned_team: ["team_beta"] });
    expect(savedFilters.notice?.key).toBe("saved.applied"); // nothing skipped: the column exists in both views
    await waitFor(() => expect(browse.total).toBeGreaterThan(0));
    // the export of the filtered rows is the same request without the helper column
    expect(browse.request(1).columns).toContain("assigned_team"); // the export carries the Team column (the key) ...
    expect(browse.request(1).columns).not.toContain("assigned_team_inherited"); // ... but not the helper flag of the badge
  });
});
