// B10 (D19): a held change (the operator decides after a clash) end to end against the mock backend:
// words and icons, never colour alone; its own count in the status line; a read-only group in the
// Conflicts view without re-apply / discard; the decision shown once. axe in light and dark at 1280 / 700 px.
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousViolationsEverywhere, modifier, openInspector, ready } from "./helpers";

/** "Reload" (Cmd/Ctrl+R) as a key event on the document, so it does not depend on where the focus is. */
async function reload(page: Page) {
  // the 150 ms double-delivery guard of the commands reads performance.now(), which the frozen test clock does not advance
  await page.clock.runFor(1000);
  const mod = await modifier(page);
  await page.evaluate((m) => {
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "r", metaKey: m === "Meta", ctrlKey: m === "Control", bubbles: true, cancelable: true }));
  }, mod);
}

test.use({ viewport: { width: 1280, height: 800 } });
test.describe.configure({ timeout: 180_000 });

async function sendAndHold(page: Page) {
  await ready(page);
  await openInspector(page);
  const pi = page.getByLabel("PI", { exact: true });
  await pi.fill("Zora Neu");
  await pi.press("Enter");
  await page.getByRole("button", { name: /Send changes/ }).click();
  await expect(page.getByRole("button", { name: /1 sent/ })).toBeVisible();
  await page.evaluate(() => (window as any).__mock.deliver("held"));
  await reload(page);
  await expect(page.getByRole("button", { name: /clashed and waits for the operator/ })).toBeVisible();
}

test("a held change reads waiting for the operator in the inspector, the sheet and the Conflicts view", async ({ page }) => {
  await sendAndHold(page);
  await expect(page.locator(".uf-state").first()).toContainText("Waiting for the operator – your value clashed with bob’s change");
  await expect(page.getByRole("contentinfo")).not.toContainText(/not applied/);
  await expect(page.getByRole("button", { name: /^Conflicts\s*, 1/ })).toHaveCount(0);
  await expectNoSeriousViolationsEverywhere(page, "held: inspector");

  await page.getByRole("button", { name: /clashed and waits for the operator/ }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByRole("heading", { name: "Waiting for the operator (1)" })).toBeVisible();
  await expect(sheet.getByText(/clashed with bob’s change/)).toBeVisible();
  await expectNoSeriousViolationsEverywhere(page, "held: pending sheet");
  await sheet.getByRole("button", { name: "Close", exact: true }).click();

  await page.getByRole("button", { name: /^Conflicts/ }).click();
  const group = page.getByTestId("held-group");
  await expect(group).toBeVisible();
  await expect(group.getByText(/Zora Neu/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Re-apply on current" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Discard my change" })).toHaveCount(0);
  await expectNoSeriousViolationsEverywhere(page, "held: conflicts view");
});

test("the table cell is marked with an icon and words", async ({ page }) => {
  await ready(page);
  await page.getByRole("button", { name: "Columns" }).click();
  await page.locator("#columns-panel").getByRole("checkbox", { name: "PI" }).check();
  await page.keyboard.press("Escape");
  await openInspector(page);
  const pi = page.getByLabel("PI", { exact: true });
  await pi.fill("Zora Neu");
  await pi.press("Enter");
  await page.getByRole("button", { name: /Send changes/ }).click();
  await page.evaluate(() => (window as any).__mock.deliver("held"));
  await reload(page);
  const cell = page.locator(".cell-pending").first();
  await expect(cell).toHaveAttribute("title", /Waiting for the operator/);
  await expect(cell.locator(".visually-hidden").first()).toContainText("waiting for the operator");
  await expectNoSeriousViolationsEverywhere(page, "held: table");
});

test("the operator's decision is shown once and then gone", async ({ page }) => {
  await sendAndHold(page);
  await page.evaluate(() => (window as any).__mock.deliverDecision({ decision: "keep_held" }));
  await reload(page);
  const link = page.getByRole("button", { name: /The operator decided on 1 of your changes/ });
  await expect(link).toBeVisible();
  await link.click();
  const out = page.getByTestId("held-outcomes");
  await expect(out).toContainText("The operator kept your value");
  await expectNoSeriousViolationsEverywhere(page, "held: outcome");
  await out.getByRole("button", { name: "Got it" }).click();
  await expect(page.getByTestId("held-outcomes")).toHaveCount(0);
  await page.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
  await expect(page.getByRole("button", { name: /The operator decided/ })).toHaveCount(0);
});

test("the texts exist in German", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
  await page.goto("/?mockLang=de");
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("row").nth(2)).toBeVisible();
  await openInspector(page);
  const pi = page.getByLabel("PI", { exact: true });
  await pi.fill("Zora Neu");
  await pi.press("Enter");
  await page.getByRole("button", { name: /Änderungen senden/ }).click();
  await page.evaluate(() => (window as any).__mock.deliver("held"));
  await reload(page);
  await expect(page.getByRole("contentinfo")).toContainText(/kollidierte und wartet auf den Operator/);
});
