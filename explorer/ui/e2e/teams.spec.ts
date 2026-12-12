// B9 (teams, D18) end to end against the mock backend, which has two synthetic teams: Team Alpha
// (Alice Example, Bob Sample) with the field "Review state", Team Beta (Bob Sample, Carol Demo) with
// "Budget note". The default mock user "tester" is in no team. A member edits a team field, a
// non-member sees it read-only under "Other team", one toggle brings other teams' columns, the
// add-field sheet has the team choice, a team refusal can only be discarded, and the identity is
// picked from the member list. axe (A + AA) in light and dark at 1280 and 700 px, in en and de.
// Screenshots go to explorer/design/reviews/B9.
import { expect, test, type Page } from "@playwright/test";
import { entries, expectNoSeriousViolationsEverywhere, ready } from "./helpers";

const SHOTS_B9 = "../design/reviews/B9";

test.use({ viewport: { width: 1280, height: 800 } });
// many axe scans per test: the Windows CI runner is slow
test.describe.configure({ timeout: 180_000 });

async function readyAs(page: Page, user: string, lang = "en") {
  await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
  await page.goto(`/?mockUser=${encodeURIComponent(user)}&mockLang=${lang}`);
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("row").nth(2)).toBeVisible();
}

async function openRecord(page: Page, inspector = "Inspector") {
  await page.getByRole("row").nth(3).click();
  const pane = page.getByRole("complementary", { name: inspector });
  await expect(pane).toBeVisible();
  await page.waitForTimeout(350); // slide-in
  return pane;
}

test("a member edits a team field under 'My team'", async ({ page }) => {
  await readyAs(page, "Alice Example");
  const pane = await openRecord(page);
  await expect(pane.getByRole("heading", { name: "My team: Team Alpha" })).toBeVisible();
  await expect(pane.getByRole("heading", { name: "Shared fields" })).toBeVisible();
  // order in the pane: my team, my personal fields (Alice owns the mock's personal field), shared, other team
  const order = await pane.locator("h4, summary").allInnerTexts();
  expect(order.map((t) => t.replace(/\s+/g, " ").trim())).toEqual(["My team: Team Alpha", "My fields", "Shared fields", "Other team: Team Beta · read-only"]);
  await pane.getByLabel("Review state", { exact: true }).selectOption("Approved");
  await expect(pane.locator(".uf-state").first()).toContainText("Unsent");
  const queued = await entries(page);
  expect(queued).toHaveLength(1);
  expect(queued[0]).toMatchObject({ op: "set_value", to: "Approved" });
  await page.screenshot({ path: `${SHOTS_B9}/inspector-member-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "inspector as member");
});

test("a non-member sees the team fields read-only under 'Other team'; global fields stay open", async ({ page }) => {
  await readyAs(page, "tester");
  const pane = await openRecord(page);
  await expect(pane.getByRole("heading", { name: /^My team/ })).toHaveCount(0);
  const alpha = pane.locator("details.team-others", { hasText: "Team Alpha" });
  await expect(alpha).toBeVisible();
  expect(await alpha.evaluate((d: HTMLDetailsElement) => d.open)).toBe(false);
  await alpha.locator("summary").click();
  await expect(alpha.getByText("Only members of Team Alpha can change this field.")).toBeVisible();
  await expect(alpha.getByRole("combobox")).toHaveCount(0);
  await expect(alpha.getByRole("textbox")).toHaveCount(0);
  await pane.locator("details.team-others", { hasText: "Team Beta" }).locator("summary").click();
  await expect(pane.getByLabel("PI", { exact: true })).toBeEnabled();
  expect(await entries(page)).toHaveLength(0);
  await page.screenshot({ path: `${SHOTS_B9}/inspector-non-member-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "inspector as non-member");
});

test("one toggle shows other teams' columns; export follows the visible columns", async ({ page }) => {
  await readyAs(page, "Alice Example");
  await page.getByRole("button", { name: "Columns" }).click();
  const panel = page.locator("#columns-panel");
  await expect(panel.getByRole("heading", { name: "My team: Team Alpha" })).toBeVisible();
  await expect(panel.getByRole("checkbox", { name: "Budget note" })).toHaveCount(0);
  await panel.getByRole("checkbox", { name: "Review state" }).check();
  await expect(page.getByRole("columnheader", { name: /Review state/ })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: /Budget note/ })).toHaveCount(0);
  await panel.getByRole("checkbox", { name: "Show other teams' fields" }).check();
  await expect(panel.getByRole("heading", { name: "Other team: Team Beta" })).toBeVisible();
  await panel.getByRole("checkbox", { name: "Budget note" }).check();
  await expect(page.getByRole("columnheader", { name: /Budget note/ })).toBeVisible();
  await page.screenshot({ path: `${SHOTS_B9}/columns-other-teams-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "column chooser with other teams");
  // switching it off hides the column again, nothing is unticked
  await panel.getByRole("checkbox", { name: "Show other teams' fields" }).uncheck();
  await expect(page.getByRole("columnheader", { name: /Budget note/ })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Export" }).click();
  await page.getByRole("button", { name: /^Export/ }).last().click();
  const request = await page.evaluate(() => (window as any).__mock.calls.filter((c: any) => c.cmd === "export_rows").at(-1)?.args.request);
  expect(request.columns).toContain("field:review_state");
  expect(request.columns).not.toContain("field:budget_note");
});

test("the add-field sheet has the team choice with the user's own teams only", async ({ page }) => {
  await readyAs(page, "Alice Example");
  await page.keyboard.press(`${(await page.evaluate(() => /Mac/.test(navigator.platform))) ? "Meta" : "Control"}+Shift+n`).catch(() => {});
  if (!(await page.getByRole("dialog", { name: "Add field" }).isVisible())) {
    await page.getByRole("row").nth(3).click();
    await page.getByRole("button", { name: "Add field…" }).click();
  }
  const sheet = page.getByRole("dialog", { name: "Add field" });
  await expect(sheet).toBeVisible();
  const team = sheet.getByLabel("Team");
  await expect(team).toHaveValue("team_alpha");
  expect(await team.locator("option").allInnerTexts()).toEqual(["Team Alpha", "Shared (all)"]);
  await expect(sheet.getByText("Only members of Team Alpha can change this field.")).toBeVisible();
  await sheet.getByRole("textbox", { name: "Name" }).fill("Stage");
  await page.screenshot({ path: `${SHOTS_B9}/add-field-team-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "add field sheet");
  await sheet.getByRole("button", { name: "Add field" }).click();
  const queued = await entries(page);
  expect(queued.map((e) => e.fieldDef.team_key)).toEqual(["team_alpha"]);
});

test("a team refusal shows the reason and only Discard", async ({ page }) => {
  await readyAs(page, "tester");
  await page.evaluate(() =>
    (window as any).__mock.editing.entries.push({
      id: "e-team", op: "set_value", state: "conflict", entity: "proposals", record: "p-00001", field: "f-rst-p", from: null, to: "Approved",
      reason: "only members of Team Alpha can change this field",
    }),
  );
  await page.getByRole("button", { name: /^Conflicts/ }).click();
  await expect(page.getByText(/only members of Team Alpha can change this field/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Discard my change" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Re-apply on current" })).toHaveCount(0);
  await expect(page.getByText(/This field belongs to Team Alpha/)).toBeVisible();
  await page.screenshot({ path: `${SHOTS_B9}/conflict-team-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "team conflict");
  await page.getByRole("button", { name: "Discard my change" }).click();
  expect(await entries(page)).toHaveLength(0);
});

test("Settings: the name is picked from the known names, with 'New name…' as the fallback", async ({ page }) => {
  await page.goto("/?window=settings&mockUser=tester");
  const pick = page.getByRole("combobox", { name: "Your name" });
  await expect(pick).toBeVisible();
  await expect(pick.locator("option")).toHaveCount(5); // three members, one author (anna) and "New name…"
  await expect(page.getByText("You are not in a team.")).toBeVisible();
  await page.screenshot({ path: `${SHOTS_B9}/settings-identity-other-light.png` });
  await pick.selectOption({ label: "Bob Sample (Team Alpha, Team Beta)" });
  await expect(page.getByText("Your teams: Team Alpha, Team Beta")).toBeVisible();
  await page.screenshot({ path: `${SHOTS_B9}/settings-identity-member-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "settings identity");
});

test.describe("German", () => {
  test("inspector, columns, add field, conflict and settings pass axe and keep the owner's terms", async ({ page }) => {
    await readyAs(page, "Alice Example", "de");
    const pane = await openRecord(page, "Inspektor");
    await expect(pane.getByRole("heading", { name: "Mein Team: Team Alpha" })).toBeVisible();
    await expect(pane.getByRole("heading", { name: "Gemeinsame Felder" })).toBeVisible();
    await pane.locator("details.team-others summary").click();
    await expect(pane.getByText("Nur Mitglieder von Team Beta können dieses Feld ändern.")).toBeVisible();
    await page.screenshot({ path: `${SHOTS_B9}/inspector-member-de.png` });
    await expectNoSeriousViolationsEverywhere(page, "Inspektor Team (de)");
    await page.getByRole("button", { name: "Inspektor schließen" }).click();

    await page.getByRole("button", { name: "Spalten" }).click();
    await page.locator("#columns-panel").getByRole("checkbox", { name: "Felder anderer Teams anzeigen" }).check();
    await expect(page.locator("#columns-panel").getByRole("heading", { name: "Anderes Team: Team Beta" })).toBeVisible();
    await page.screenshot({ path: `${SHOTS_B9}/columns-other-teams-de.png` });
    await expectNoSeriousViolationsEverywhere(page, "Spalten Team (de)");
    await page.keyboard.press("Escape");

    await page.getByRole("row").nth(4).click(); // another row: the inspector opens again
    await page.getByRole("button", { name: "Feld hinzufügen …" }).click();
    const sheet = page.getByRole("dialog", { name: "Feld hinzufügen" });
    await expect(sheet.getByLabel("Team")).toHaveValue("team_alpha");
    await expect(sheet.getByText("Nur Mitglieder von Team Alpha können dieses Feld ändern.")).toBeVisible();
    await expectNoSeriousViolationsEverywhere(page, "Feld hinzufügen Team (de)");
    await page.keyboard.press("Escape");

    await page.goto("/?window=settings&mockUser=tester&mockLang=de");
    await expect(page.getByRole("combobox", { name: "Ihr Name" })).toBeVisible();
    await expect(page.getByText("Sie gehören keinem Team an.")).toBeVisible();
    await page.screenshot({ path: `${SHOTS_B9}/settings-identity-de.png` });
    await expectNoSeriousViolationsEverywhere(page, "Einstellungen Identität (de)");
  });

  test("a team conflict in German", async ({ page }) => {
    await readyAs(page, "tester", "de");
    await page.evaluate(() =>
      (window as any).__mock.editing.entries.push({
        id: "e-team", op: "set_value", state: "conflict", entity: "proposals", record: "p-00001", field: "f-rst-p", from: null, to: "Approved",
        reason: "only members of Team Alpha can change this field",
      }),
    );
    await page.getByRole("button", { name: /^Konflikte/ }).click();
    await expect(page.getByText(/Dieses Feld gehört zu Team Alpha/)).toBeVisible();
    await expectNoSeriousViolationsEverywhere(page, "Konflikt Team (de)");
  });
});

// B11 (contract v1.6): self-service team. The Settings window and the main window are two pages here,
// each with its own mock; the team change is sent to the main window by the shell's "team-changed" event,
// which the mock backend raises as well.
const SHOTS_B11 = "../design/reviews/B11";

test("Settings: choosing a team is pending until sent; one team at a time", async ({ page }) => {
  await page.goto("/?window=settings&mockUser=tester");
  const group = page.getByRole("group", { name: "Your team" });
  await expect(group.getByRole("radio")).toHaveCount(3);
  await expect(group.getByRole("radio", { name: "No team" })).toBeChecked();
  await page.screenshot({ path: `${SHOTS_B11}/settings-team-none-light.png` });
  await group.getByRole("radio", { name: "Team Alpha" }).check();
  await expect(page.getByText("Pending – applies after sending: join Team Alpha.")).toBeVisible();
  await page.screenshot({ path: `${SHOTS_B11}/settings-team-pending-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "settings team pending");
  await group.getByRole("radio", { name: "Team Beta" }).check();
  await expect(page.getByText("Pending – applies after sending: join Team Beta.")).toBeVisible();
  expect((await entries(page)).filter((e) => e.op === "set_team")).toHaveLength(1);
  // keyboard: the group is one tab stop, arrows move between the choices
  await group.getByRole("radio", { name: "Team Beta" }).focus();
  await page.keyboard.press("ArrowUp");
  await expect(group.getByRole("radio", { name: "Team Alpha" })).toBeChecked();
});

test("Settings: a team member can leave; the team text follows", async ({ page }) => {
  await page.goto("/?window=settings&mockUser=Alice%20Example");
  const group = page.getByRole("group", { name: "Your team" });
  await expect(group.getByRole("radio", { name: "Team Alpha" })).toBeChecked();
  await expect(page.getByText("Your team: Team Alpha")).toBeVisible();
  await group.getByRole("radio", { name: "No team" }).check();
  await expect(page.getByText("Pending – applies after sending: leave your team.")).toBeVisible();
  await expectNoSeriousViolationsEverywhere(page, "settings team leave");
});

test("a queued join makes the team's fields editable in the inspector, marked pending", async ({ page }) => {
  await readyAs(page, "tester");
  const pane = await openRecord(page);
  await expect(pane.getByRole("combobox", { name: "Review state" })).toHaveCount(0);
  await page.evaluate(() => (window as any).__mock.handler("set_team", { teamKey: "team_alpha" }));
  await expect(pane.getByRole("heading", { name: /My team: Team Alpha/ })).toContainText("pending – applies after sending");
  await pane.getByLabel("Review state", { exact: true }).selectOption("Approved");
  const queued = await entries(page);
  expect(queued.map((e) => e.op)).toEqual(["set_team", "set_value"]);
  await page.screenshot({ path: `${SHOTS_B11}/inspector-pending-join-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "inspector pending join");
});

test.describe("German", () => {
  test("Settings team section keeps the owner's terms and passes axe", async ({ page }) => {
    await page.goto("/?window=settings&mockUser=tester&mockLang=de");
    const group = page.getByRole("group", { name: "Ihr Team" });
    await expect(group.getByRole("radio", { name: "Kein Team" })).toBeChecked();
    await group.getByRole("radio", { name: "Team Alpha" }).check();
    await expect(page.getByText("Ausstehend – gilt nach dem Senden: Team Alpha beitreten.")).toBeVisible();
    await page.screenshot({ path: `${SHOTS_B11}/settings-team-pending-de.png` });
    await expectNoSeriousViolationsEverywhere(page, "Einstellungen Team (de)");
  });
});
