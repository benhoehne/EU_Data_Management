// D19 / B10 end to end against the mock backend: other users' sent changes show on top of the
// published values, marked "not yet published" (icon + dotted underline + words, never colour
// alone), clashes read "waiting for the operator", the status bar counts them, and the window
// focus rescans. axe (A + AA) in light and dark at 1280 and 700 px.
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousViolationsEverywhere, ready } from "./helpers";

test.use({ viewport: { width: 1280, height: 800 } });
test.describe.configure({ timeout: 180_000 });

/** Seed what "other users sent" for every proposal, then let the window focus trigger the rescan. */
async function seed(page: Page, kind: "applied" | "clash") {
  await page.evaluate((k) => {
    const mock = (window as any).__mock;
    for (const r of mock.data.proposals) {
      mock.editing.peerSim.add({
        entity: "proposals",
        rid: r.id,
        key: "pi",
        applied: k === "applied" ? { value: "Peer Person", author: "bob", at: "2026-12-11T09:30:00Z" } : null,
        held: k === "clash" ? [{ value: "Other Person", author: "carol", at: "2026-12-11T09:45:00Z" }] : [],
      });
    }
    window.dispatchEvent(new Event("focus"));
  }, kind);
}

async function showPiColumn(page: Page) {
  await page.getByRole("button", { name: "Columns" }).click();
  await page.locator("#columns-panel").getByRole("checkbox", { name: "PI" }).check();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("columnheader", { name: /^PI/ })).toBeVisible();
}

test("a peer value is shown with author and time, marked not yet published", async ({ page }) => {
  await ready(page);
  await showPiColumn(page);
  await seed(page, "applied");
  const cell = page.locator(".cell-peer").first();
  await expect(cell).toContainText("Peer Person");
  await expect(cell).toHaveAttribute("title", /Sent by bob, .*not yet published.*published values/);
  await expect(cell.locator(".visually-hidden").first()).toContainText("not yet published");
  await expect(page.getByRole("contentinfo")).toContainText(/changes by others not yet published/);
  await page.screenshot({ path: "../design/reviews/B10/table-peer-light.png" });

  await page.getByRole("row").nth(3).click();
  const pane = page.getByRole("complementary", { name: "Inspector" });
  await expect(pane).toBeVisible();
  await page.waitForTimeout(350);
  await expect(pane.getByLabel("PI", { exact: true })).toHaveValue("Peer Person");
  await expect(pane.getByText(/Sent by bob, .* – not yet published/)).toBeVisible();
  await expect(pane.getByText(/published value:/)).toBeVisible();
  await page.screenshot({ path: "../design/reviews/B10/inspector-peer-light.png" });
  await expectNoSeriousViolationsEverywhere(page, "peer overlay: applied");
});

test("a clash reads waiting for the operator and keeps the published value", async ({ page }) => {
  await ready(page);
  await showPiColumn(page);
  await seed(page, "clash");
  const cell = page.locator(".cell-peer").first();
  await expect(cell).toHaveAttribute("title", /Conflict: waiting for the operator/);
  await expect(cell.locator(".visually-hidden").first()).toContainText("Conflict, waiting for the operator");
  await expect(page.getByRole("contentinfo")).toContainText(/waiting for the operator/);
  await page.getByRole("row").nth(3).click();
  const pane = page.getByRole("complementary", { name: "Inspector" });
  await expect(pane.getByText("Conflict – waiting for the operator")).toBeVisible();
  await expect(pane.getByText(/Also sent: Other Person \(carol, /)).toBeVisible();
  await page.waitForTimeout(350);
  await page.screenshot({ path: "../design/reviews/B10/inspector-clash-light.png" });
  await expectNoSeriousViolationsEverywhere(page, "peer overlay: clash");
});

test("the texts exist in German", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
  await page.goto("/?mockLang=de");
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("row").nth(2)).toBeVisible();
  await seed(page, "applied");
  await expect(page.getByRole("contentinfo")).toContainText(/Änderungen anderer noch nicht veröffentlicht/);
});

test("nothing is marked when nobody sent anything", async ({ page }) => {
  await ready(page);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.locator(".cell-peer")).toHaveCount(0);
  await expect(page.getByRole("contentinfo")).not.toContainText(/by others/);
});
