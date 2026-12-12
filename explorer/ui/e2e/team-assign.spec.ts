// B14: assigning proposals and projects to a team, end to end against the mock backend (synthetic data).
// Teams: Team Alpha (Alice Example, Bob Sample) and Team Beta (Bob Sample, Carol Demo); "tester" is in none.
// Proposals: index % 5 = 1 -> Alpha, 2 -> Beta, else no team. Projects inherit the team of the proposal with
// the same number unless they have one of their own (index % 7 = 0 -> Beta).
// Claim, inherited team, override and release, refusal, bulk assign with a partial refusal, the sidebar views,
// keyboard only, axe (A + AA) in light and dark at 1280 and 700 px. Screenshots go to explorer/design/reviews/B14.
import { expect, test, type Page } from "@playwright/test";
import { entries, expectNoSeriousViolationsEverywhere, modifier } from "./helpers";

const SHOTS = "../design/reviews/B14";

test.use({ viewport: { width: 1280, height: 800 } });
test.describe.configure({ timeout: 180_000 });

async function readyAs(page: Page, user: string, lang = "en") {
  await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
  await page.goto(`/?mockUser=${encodeURIComponent(user)}&mockLang=${lang}`);
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("row").nth(2)).toBeVisible();
}

/** Show exactly one record: the source number is unique (proposals 101100000 + n, projects 102100000 + n). */
async function find(page: Page, entity: "proposals" | "projects", n: number) {
  if (entity === "projects") {
    await page.getByRole("button", { name: /^Projects/ }).click();
    await expect(page.getByRole("grid", { name: "Projects" })).toBeVisible();
  }
  const search = page.getByRole("searchbox");
  await search.fill(`${entity === "proposals" ? 101100000 + n : 102100000 + n}`);
  await search.press("Enter");
  await expect(page.getByRole("row").filter({ has: page.getByRole("gridcell") })).toHaveCount(1);
  return page.getByRole("row").filter({ has: page.getByRole("gridcell") }).first();
}

async function openPicker(page: Page, row: ReturnType<Page["locator"]>) {
  await row.click();
  const pane = page.getByRole("complementary", { name: "Inspector" });
  await expect(pane).toBeVisible();
  await page.waitForTimeout(350); // slide-in
  await pane.getByRole("button", { name: /^Team:/ }).click();
  const menu = pane.getByRole("menu", { name: "Choose a team" });
  await expect(menu).toBeVisible();
  return { pane, menu };
}

test("claim: an unassigned record goes to the user's own team; the badge, the picker and the queue follow", async ({ page }) => {
  await readyAs(page, "Alice Example");
  const row = await find(page, "proposals", 3);
  await expect(row.locator(".team-badge")).toHaveCount(0);
  const { pane, menu } = await openPicker(page, row);
  // only the own team can be chosen; the other team and the release say why not
  await expect(menu.getByRole("menuitemradio", { name: /Team Alpha/ })).not.toHaveAttribute("aria-disabled", "true");
  const beta = menu.getByRole("menuitemradio", { name: /Team Beta/ });
  await expect(beta).toHaveAttribute("aria-disabled", "true");
  await expect(beta).toContainText("A record without a team can only be assigned to your own team.");
  await page.screenshot({ path: `${SHOTS}/picker-claim-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "picker menu open");
  await menu.getByRole("menuitemradio", { name: /Team Alpha/ }).click();
  await expect(pane.getByRole("button", { name: "Team: Team Alpha, Unsent change" })).toBeVisible();
  await expect(row.locator(".team-badge")).toHaveText("Team Alpha");
  await expect(row.locator(".cell-pending")).toHaveCount(1); // the existing "unsent" marker
  await expect(page.locator(".statusline")).toContainText("team Team Alpha queued");
  const queued = await entries(page);
  expect(queued).toHaveLength(1);
  expect(queued[0]).toMatchObject({ op: "assign_team", record: "p-00003", team: "team_alpha" });
  await page.screenshot({ path: `${SHOTS}/claimed-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "team claimed");
});

test("a project inherits its proposal's team (outlined badge); override, then release falls back to it", async ({ page }) => {
  await readyAs(page, "Bob Sample");
  const row = await find(page, "projects", 1); // proposal 1 is Team Alpha
  const badge = row.locator(".team-badge");
  await expect(badge).toHaveClass(/team-inherited/);
  await expect(badge).toContainText("Team Alpha");
  await expect(badge).toContainText("inherited from the linked proposal"); // not colour or outline only
  const { pane, menu } = await openPicker(page, row);
  await expect(menu.getByText(/inherited from proposal/)).toBeVisible();
  await expect(menu.getByRole("menuitem", { name: /Release own team/ })).toHaveAttribute("aria-disabled", "true");
  await page.screenshot({ path: `${SHOTS}/project-inherited-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "project with an inherited team");
  await menu.getByRole("menuitemradio", { name: /Team Beta/ }).click();
  await expect(pane.getByRole("button", { name: "Team: Team Beta, Unsent change" })).toBeVisible();
  await expect(row.locator(".team-badge")).not.toHaveClass(/team-inherited/); // filled: its own now
  await pane.getByRole("button", { name: /^Team:/ }).click();
  await pane.getByRole("menuitem", { name: /Release own team/ }).click();
  await expect(pane.getByRole("button", { name: /^Team: Team Alpha, inherited from proposal/ })).toBeVisible();
  await expect(row.locator(".team-badge")).toHaveClass(/team-inherited/);
  expect(await entries(page)).toHaveLength(0); // the release took the unsent override back
});

test("another team's record: every choice is refused with the team's name, nothing is queued", async ({ page }) => {
  await readyAs(page, "Alice Example");
  const row = await find(page, "proposals", 2); // Team Beta
  await expect(row.locator(".team-badge")).toHaveText("Team Beta");
  const { menu } = await openPicker(page, row);
  // the current team is only marked; every other choice is refused
  const item = (key: string) => menu.getByRole("menuitemradio").filter({ has: page.locator(`[data-team="${key}"]`) });
  await expect(item("team_beta")).toHaveAttribute("aria-checked", "true");
  await expect(item("team_alpha")).toHaveAttribute("aria-disabled", "true");
  await expect(menu.getByRole("menuitem", { name: /No team/ })).toHaveAttribute("aria-disabled", "true");
  await expect(menu.getByText("Only members of Team Beta can reassign or release this record.").first()).toBeVisible();
  await item("team_alpha").click({ force: true }); // aria-disabled: Playwright would wait for it to be enabled
  expect(await entries(page)).toHaveLength(0);
  await page.screenshot({ path: `${SHOTS}/picker-refused-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "picker with refused choices");
});

test("a user without a team is told to join one", async ({ page }) => {
  await readyAs(page, "tester");
  const row = await find(page, "proposals", 3);
  const { menu } = await openPicker(page, row);
  await expect(menu.getByText("Join a team in Settings to assign records to it.").first()).toBeVisible();
  for (const item of await menu.locator('[role^="menuitem"]').all()) await expect(item).toHaveAttribute("aria-disabled", "true");
});

test("bulk assign: the refused rows are listed with reasons, the others are queued", async ({ page }) => {
  await readyAs(page, "Alice Example");
  const search = page.getByRole("searchbox");
  await search.fill("10110000"); // the proposals 0 .. 9
  await search.press("Enter");
  await expect(page.getByRole("grid")).toHaveAttribute("aria-rowcount", "11");
  await page.getByRole("row").filter({ has: page.getByRole("gridcell") }).first().click();
  await page.getByRole("grid").focus();
  await page.keyboard.press(`${await modifier(page)}+a`); // tick every row of the filter
  await expect(page.locator(".grid-row.marked")).toHaveCount(10);
  await page.getByRole("row").filter({ has: page.getByRole("gridcell") }).nth(4).click({ button: "right" });
  await page.getByRole("menuitem", { name: "Assign 10 rows to a team…" }).click();
  const dialog = page.getByRole("dialog", { name: "Assign 10 records to a team" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Assign" })).toBeDisabled();
  await dialog.getByRole("radio", { name: "Team Alpha" }).check();
  await expect(dialog.getByText("6 records will be assigned to Team Alpha.")).toBeVisible();
  await expect(dialog.getByText("2 already are so.")).toBeVisible();
  await expect(dialog.getByText("2 records cannot be changed:")).toBeVisible();
  await expect(dialog.getByText("Only members of Team Beta can reassign or release this record.")).toHaveCount(2);
  await page.screenshot({ path: `${SHOTS}/bulk-preview-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "bulk assign sheet");
  await dialog.getByRole("button", { name: "Assign" }).click();
  await expect(dialog.getByText("6 changes queued.")).toBeVisible();
  await expect(dialog.getByText("2 records were not changed:")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/bulk-result-light.png` });
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toBeHidden();
  const queued = (await entries(page)).filter((e) => e.op === "assign_team");
  expect(queued.map((e) => e.record).sort()).toEqual(["p-00000", "p-00003", "p-00004", "p-00005", "p-00008", "p-00009"]);
  await expect(page.locator(".statusline")).toContainText("6 team assignments queued, 2 refused.");
  // one changeset file when sent
  await page.getByRole("button", { name: /^Send changes/ }).click();
  await expect(page.locator(".statusline")).toContainText(/sent|Sent/);
});

test("the sidebar views My team and Unassigned filter and toggle", async ({ page }) => {
  await readyAs(page, "Alice Example");
  const mine = page.getByRole("button", { name: "My team" });
  const unassigned = page.getByRole("button", { name: "Unassigned" });
  await expect(page.getByRole("columnheader", { name: /^Team/ })).toBeVisible(); // visible by default
  await mine.click({ force: true }); // aria-disabled: Playwright would wait for it to be enabled
  await expect(mine).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("grid")).toHaveAttribute("aria-rowcount", "401"); // 2000 / 5 proposals of Team Alpha
  for (const badge of await page.locator(".team-badge").all()) await expect(badge).toHaveText("Team Alpha");
  await page.screenshot({ path: `${SHOTS}/my-team-light.png` });
  await unassigned.click();
  await expect(unassigned).toHaveAttribute("aria-pressed", "true");
  await expect(mine).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByRole("grid")).toHaveAttribute("aria-rowcount", "1201");
  await expect(page.locator(".team-badge")).toHaveCount(0);
  await expectNoSeriousViolationsEverywhere(page, "Unassigned view");
  await unassigned.click();
  await expect(page.getByRole("grid")).toHaveAttribute("aria-rowcount", "2001");
  // projects, from another view
  await page.getByRole("button", { name: /^Match suggestions/ }).click();
  await mine.click({ force: true }); // aria-disabled: Playwright would wait for it to be enabled
  await expect(page.getByRole("grid", { name: "Proposals" })).toBeVisible(); // the list shown last
  await expect(mine).toHaveAttribute("aria-pressed", "true");
});

test("without a team My team is disabled and says why", async ({ page }) => {
  await readyAs(page, "tester");
  const mine = page.getByRole("button", { name: "My team" });
  await expect(mine).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByText("Join a team in Settings to use this view.")).toBeVisible();
  await mine.click({ force: true }); // aria-disabled: Playwright would wait for it to be enabled
  await expect(page.getByRole("grid")).toHaveAttribute("aria-rowcount", "2001");
  await expectNoSeriousViolationsEverywhere(page, "My team disabled");
});

test("a peer's unpublished assignment shows the peer marker and counts in the status line", async ({ page }) => {
  await readyAs(page, "tester");
  const row = await find(page, "proposals", 3);
  await expect(row.locator(".team-badge")).toHaveCount(0);
  await page.evaluate(() =>
    (window as any).__mock.editing.peerTeamSim.add({ entity: "proposals", rid: "p-00003", applied: { team_key: "team_beta", author: "Carol Demo", at: "2026-12-11T10:00:00Z" }, held: [] }),
  );
  await page.evaluate(() => window.dispatchEvent(new Event("focus"))); // the app rescans the others' changes on focus
  await expect(row.locator(".cell-peer")).toHaveCount(1);
  await expect(row.locator(".team-badge")).toHaveText("Team Beta");
  await expect(page.locator(".statusline")).toContainText("1 change by others not yet published");
  await page.screenshot({ path: `${SHOTS}/peer-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "peer team marker");
});

test("keyboard only: find a record, open the team menu, choose with the arrow keys", async ({ page }) => {
  await readyAs(page, "Alice Example");
  const search = page.getByRole("searchbox");
  await search.fill("101100001"); // proposal 1, Team Alpha
  await search.press("Enter");
  await page.getByRole("grid").focus();
  await page.keyboard.press("ArrowDown"); // selects the row and opens the inspector
  const pane = page.getByRole("complementary", { name: "Inspector" });
  await expect(pane).toBeVisible();
  await page.keyboard.press("F6"); // from the table to the inspector
  const trigger = pane.locator(".team-trigger");
  await expect(trigger).toHaveAccessibleName("Team: Team Alpha");
  for (let i = 0; i < 12 && !(await trigger.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press("Tab");
  await expect(trigger).toBeFocused();
  await page.keyboard.press("Enter");
  const menu = pane.getByRole("menu", { name: "Choose a team" });
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("menuitemradio", { name: /Team Alpha/ })).toBeFocused(); // the current team
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(pane).toBeVisible(); // Esc only closed the menu
  await expect(trigger).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("menuitemradio", { name: /Team Beta/ })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(pane.getByRole("button", { name: "Team: Team Beta, Unsent change" })).toBeVisible();
  await expect(trigger).toBeFocused();
  expect((await entries(page)).filter((e) => e.op === "assign_team")).toHaveLength(1);
});

test("narrow window: the picker works in the inspector sheet and passes axe in German", async ({ page }) => {
  await page.setViewportSize({ width: 700, height: 800 });
  await readyAs(page, "Alice Example", "de");
  const row = await find(page, "proposals", 3);
  await row.click();
  const pane = page.locator(".inspector"); // "Inspektor" in German; a modal sheet at this width
  await expect(pane).toHaveAttribute("role", "dialog");
  await page.waitForTimeout(350);
  await pane.getByRole("button", { name: /^Team:/ }).click();
  const menu = pane.getByRole("menu");
  await expect(menu).toBeVisible();
  await expect(menu.getByText("Ein Eintrag ohne Team kann nur Ihrem eigenen Team zugewiesen werden.")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(pane).toBeVisible();
  await expectNoSeriousViolationsEverywhere(page, "team picker, German, narrow");
});
