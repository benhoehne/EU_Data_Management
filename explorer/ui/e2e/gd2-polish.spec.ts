// G-D2 polish (design/reviews/G-D2*/report.md: N1, N3, C6, K4, P3, P5) against the mock backend.
import { expect, test } from "@playwright/test";
import { entries, expectNoSeriousViolations, openInspector, ready } from "./helpers";

test.use({ viewport: { width: 1280, height: 800 } });

async function makeConflict(page: import("@playwright/test").Page) {
  await ready(page);
  await openInspector(page);
  await page.getByLabel("PI", { exact: true }).fill("Zora Neu");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: /Send changes/ }).click();
  await expect(page.getByRole("button", { name: /1 sent/ })).toBeVisible();
  await page.evaluate(() => (window as any).__mock.deliver("conflict"));
  await page.keyboard.press(`${(await page.evaluate(() => /Mac/.test(navigator.platform))) ? "Meta" : "Control"}+r`);
  await page.getByRole("button", { name: /^Conflicts/ }).click();
}

test("C6: discarding a conflict shows 'Change discarded - Undo'; Undo restores the same entry; it fades after 8 s", async ({ page }) => {
  await makeConflict(page);
  const before = await entries(page);
  expect(before.map((e) => e.state)).toEqual(["conflict"]);
  await page.getByRole("button", { name: "Discard my change" }).click();
  await expect(page.getByText(/No conflicts/)).toBeVisible();
  expect(await entries(page)).toHaveLength(0);
  const notice = page.locator(".undo-notice");
  await expect(notice).toHaveAttribute("role", "status");
  await expect(notice).toContainText("Change discarded.");
  await expectNoSeriousViolations(page, "undo notice");
  // keyboard reachable
  const undo = page.getByRole("button", { name: "Undo discarding the change" });
  await undo.focus();
  await expect(undo).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(notice).toBeEmpty();
  const after = await entries(page);
  expect(after).toHaveLength(1);
  expect(after[0].id).toBe(before[0].id);
  expect(after[0].state).toBe("conflict");
  await expect(page.getByRole("button", { name: "Discard my change" })).toBeVisible();

  // without Undo the notice goes away by itself
  await page.getByRole("button", { name: "Discard my change" }).click();
  await expect(notice).toContainText("Change discarded.");
  await expect(notice).toBeEmpty({ timeout: 12_000 });
});

test("K4: a field without a message has no reserved hint line; one with a message has it", async ({ page }) => {
  await ready(page);
  await openInspector(page);
  const pi = page.getByLabel("PI", { exact: true });
  await expect(pi).toBeVisible();
  const empty = await page.locator(".uf").evaluateAll((els) => els.filter((e) => !e.querySelector(".uf-hint")).length);
  expect(empty).toBeGreaterThan(0);
  await pi.fill("Zora Neu");
  await page.keyboard.press("Enter");
  await expect(page.locator(".uf-state").first()).toContainText("Unsent");
  await expect(page.locator(".uf-hint").first()).toBeVisible();
});

const SHOTS = "../design/reviews/G-D2-polish";
for (const lang of ["en", "de"]) {
  test(`N3: the version never wraps onto its own line at 920 px (${lang})`, async ({ page }) => {
    await page.setViewportSize({ width: 920, height: 700 });
    await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
    await page.goto(`/?mockLang=${lang}`);
    await expect(page.getByRole("row").nth(2)).toBeVisible();
    await page.getByRole("row").nth(3).click();
    const pi = page.getByLabel("PI", { exact: true });
    await pi.fill("Zora Neu");
    await page.keyboard.press("Enter");
    const line = page.locator("footer.statusline");
    await expect(line).toContainText(lang === "de" ? "nicht gesendet" : "unsent");
    const box = await line.boundingBox();
    expect(box!.height).toBeLessThan(40); // one line
    await expect(line.locator(".version")).toBeHidden();
    if (process.env.POLISH_SHOTS) await page.screenshot({ path: `${SHOTS}/status-${lang}-920.png` });
  });
}

test("P3/P5: dark selected row and popover (screenshots on demand)", async ({ page }) => {
  test.skip(!process.env.POLISH_SHOTS, "review screenshots only");
  await page.emulateMedia({ colorScheme: "dark" });
  await ready(page);
  await page.getByRole("row").nth(3).click();
  await page.getByRole("button", { name: /^Filters/ }).first().click();
  await page.screenshot({ path: `${SHOTS}/dark-selected-popover.png` });
});

test("N1: the docked inspector is a complementary landmark, the sheet a dialog, never an aside", async ({ page }) => {
  await ready(page);
  await openInspector(page);
  expect(await page.locator("aside").count()).toBe(0);
  await expect(page.getByRole("complementary", { name: /inspector/i })).toBeVisible();
});
