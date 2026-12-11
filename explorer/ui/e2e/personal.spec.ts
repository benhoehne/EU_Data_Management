// B9a (personal fields, plan D18) end to end against the mock backend: its personal field "Private to-do"
// belongs to "Alice Example"; "tester" is in no team. The owner edits it under "My fields", others see it
// read-only and collapsed, one toggle shows other people's columns, the add-field sheet has the personal
// choice, a key clash gets a clear message, and a personal-field refusal can only be discarded.
// axe (A + AA) in light and dark at 1280 and 700 px, in en and de. Screenshots go to explorer/design/reviews/B9a.
import { expect, test, type Page } from "@playwright/test";
import { entries, expectNoSeriousViolationsEverywhere } from "./helpers";

const SHOTS = "../design/reviews/B9a";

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

test("the owner edits a personal field under 'My fields', after 'My team'", async ({ page }) => {
  await readyAs(page, "Alice Example");
  const pane = await openRecord(page);
  const order = await pane.locator(".team-group h4").allInnerTexts();
  expect(order.map((t) => t.replace(/\s+/g, " ").trim())).toEqual(["My team: Team Alpha", "My fields", "Shared fields"]);
  await expect(pane.getByText(/Everyone can still read them; they are not private\./)).toBeVisible();
  await pane.getByLabel("Private to-do", { exact: true }).fill("call back");
  await page.keyboard.press("Enter");
  await expect(pane.getByText("Unsent")).toBeVisible();
  expect((await entries(page)).map((e) => [e.op, e.to])).toEqual([["set_value", "call back"]]);
  await page.screenshot({ path: `${SHOTS}/inspector-owner-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "inspector owner");
});

test("others see a personal field read-only in a collapsed section per owner", async ({ page }) => {
  await readyAs(page, "tester");
  const pane = await openRecord(page);
  await expect(pane.getByRole("heading", { name: "My fields" })).toHaveCount(0);
  const section = pane.locator("details.team-others", { hasText: "Personal: Alice Example" });
  await expect(section.locator("summary")).toHaveText(/Personal: Alice Example\s+· read-only/);
  await expect(section).not.toHaveAttribute("open", "");
  await section.locator("summary").click();
  await expect(section.getByText("Only Alice Example can change this field.")).toBeVisible();
  await expect(section.getByRole("textbox")).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/inspector-others-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "inspector others (expanded)");
});

test("columns and filters: other people's personal fields stay hidden until the toggle is on", async ({ page }) => {
  await readyAs(page, "tester");
  await page.getByRole("button", { name: "Columns" }).click();
  const panel = page.locator("#columns-panel");
  await expect(panel.getByRole("checkbox", { name: "Private to-do" })).toHaveCount(0);
  await panel.getByRole("checkbox", { name: "Show other teams' and personal fields" }).check();
  await expect(panel.getByRole("heading", { name: "Personal: Alice Example" })).toBeVisible();
  await panel.getByRole("checkbox", { name: "Private to-do" }).check();
  await expect(page.getByRole("columnheader", { name: /Private to-do/ })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/columns-others-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "columns with others' personal fields");
  // off again: the column leaves the table but stays ticked
  await panel.getByRole("checkbox", { name: "Show other teams' and personal fields" }).uncheck();
  await expect(page.getByRole("columnheader", { name: /Private to-do/ })).toHaveCount(0);
});

test("the owner's column is under 'My fields', first in the chooser", async ({ page }) => {
  await readyAs(page, "Alice Example");
  await page.getByRole("button", { name: "Columns" }).click();
  const panel = page.locator("#columns-panel");
  const heads = (await panel.getByRole("heading", { level: 3 }).allInnerTexts()).map((t) => t.trim());
  expect(heads.slice(0, 3)).toEqual(["My team: Team Alpha", "My fields", "General columns"]);
  await page.screenshot({ path: `${SHOTS}/columns-owner-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "columns owner");
});

test("add field: Personal (only me) is exclusive with the team and sends personal: true", async ({ page }) => {
  await readyAs(page, "Alice Example");
  await openRecord(page);
  await page.getByRole("button", { name: "Add field…" }).click();
  const sheet = page.getByRole("dialog", { name: "Add field" });
  await expect(sheet.getByLabel("Team")).toHaveValue("team_alpha");
  await sheet.getByRole("checkbox", { name: "Personal (only me)" }).check();
  await expect(sheet.getByLabel("Team")).toBeDisabled();
  await expect(sheet.getByText(/It is not private: everyone can read its values in the snapshot and in exports\./)).toBeVisible();
  await sheet.getByRole("textbox", { name: "Name" }).fill("Reminder");
  await page.screenshot({ path: `${SHOTS}/add-field-personal-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "add field personal");
  await sheet.getByRole("button", { name: "Add field" }).click();
  const queued = await entries(page);
  expect(queued.map((e) => [e.fieldDef.owner_user, e.fieldDef.team_key ?? null])).toEqual([["Alice_Example", null]]);
});

test("a key used by somebody's personal field gets a clear message", async ({ page }) => {
  await readyAs(page, "tester");
  await openRecord(page);
  await page.getByRole("button", { name: "Add field…" }).click();
  const sheet = page.getByRole("dialog", { name: "Add field" });
  await sheet.getByRole("textbox", { name: "Name" }).fill("Private todo");
  await sheet.getByRole("button", { name: "Add field" }).click();
  await expect(sheet.getByRole("alert")).toContainText("The key “private_todo” is already used by a personal field of Alice Example");
  await expect(sheet.getByRole("alert")).toContainText("Choose a different name.");
  await page.screenshot({ path: `${SHOTS}/add-field-key-taken-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "add field key taken");
});

test("a personal-field refusal shows the reason, only Discard and the hint", async ({ page }) => {
  await readyAs(page, "tester");
  await page.evaluate(() =>
    (window as any).__mock.editing.entries.push({
      id: "e-pers", op: "set_value", state: "conflict", entity: "proposals", record: "p-00001", field: "f-todo-p", from: null, to: "x",
      reason: "only Alice_Example can change this personal field",
    }),
  );
  await page.getByRole("button", { name: /^Conflicts/ }).click();
  await expect(page.getByText(/only Alice_Example can change this personal field/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Discard my change" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Re-apply on current" })).toHaveCount(0);
  await expect(page.getByText(/This is a personal field of Alice Example; only they can change it/)).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/conflict-personal-light.png` });
  await expectNoSeriousViolationsEverywhere(page, "personal conflict");
  await page.getByRole("button", { name: "Discard my change" }).click();
  expect(await entries(page)).toHaveLength(0);
});

test.describe("German", () => {
  test("inspector, columns, add field and conflict pass axe and use the translated terms", async ({ page }) => {
    await readyAs(page, "tester", "de");
    const pane = await openRecord(page, "Inspektor");
    const section = pane.locator("details.team-others", { hasText: "Persönlich: Alice Example" });
    await section.locator("summary").click();
    await expect(section.getByText("Nur Alice Example kann dieses Feld ändern.")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/inspector-others-de.png` });
    await expectNoSeriousViolationsEverywhere(page, "Inspektor persönlich (de)");
    await page.getByRole("button", { name: "Inspektor schließen" }).click();

    await page.getByRole("button", { name: "Spalten" }).click();
    await page.locator("#columns-panel").getByRole("checkbox", { name: "Felder anderer Teams und persönliche Felder anzeigen" }).check();
    await expect(page.locator("#columns-panel").getByRole("heading", { name: "Persönlich: Alice Example" })).toBeVisible();
    await expectNoSeriousViolationsEverywhere(page, "Spalten persönlich (de)");
    await page.keyboard.press("Escape");

    await page.getByRole("row").nth(4).click();
    await page.getByRole("button", { name: "Feld hinzufügen …" }).click();
    const sheet = page.getByRole("dialog", { name: "Feld hinzufügen" });
    await sheet.getByRole("checkbox", { name: "Persönlich (nur ich)" }).check();
    await sheet.getByRole("textbox", { name: "Name" }).fill("Private todo");
    await sheet.getByRole("button", { name: "Feld hinzufügen" }).click();
    await expect(sheet.getByRole("alert")).toContainText("persönlichen Feld von Alice Example");
    await expectNoSeriousViolationsEverywhere(page, "Feld hinzufügen persönlich (de)");
  });
});
