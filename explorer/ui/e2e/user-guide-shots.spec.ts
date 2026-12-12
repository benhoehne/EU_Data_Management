// Screenshots for docs/user-guide.md: English, light mode, mock backend (synthetic data only),
// 1280 x 800 at device scale 1. Opt-in (USER_GUIDE_SHOTS=1) so the normal suite does not rewrite the
// images:  USER_GUIDE_SHOTS=1 npx playwright test e2e/user-guide-shots.spec.ts
import { expect, test, type Page } from "@playwright/test";
import { modifier, openInspector, ready } from "./helpers";

const OUT = "../../docs/images/user-guide";
test.skip(
  !process.env.USER_GUIDE_SHOTS,
  "set USER_GUIDE_SHOTS=1 to write the user-guide screenshots",
);
test.use({
  viewport: { width: 1280, height: 800 },
  colorScheme: "light",
  deviceScaleFactor: 1,
});

async function shot(page: Page, name: string) {
  await page.mouse.move(1, 1);
  await page.waitForTimeout(450); // slide-in and colour transitions
  await page.screenshot({ path: `${OUT}/${name}.png` });
}

async function readyAs(page: Page, user: string, path = "/") {
  await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
  await page.goto(
    `${path}${path.includes("?") ? "&" : "?"}mockUser=${encodeURIComponent(user)}`,
  );
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("row").nth(2)).toBeVisible();
}

test("main window", async ({ page }) => {
  await ready(page);
  await page.getByRole("row").nth(3).click();
  await expect(page.locator(".inspector")).toBeVisible();
  await shot(page, "main-window");
});

test("filters", async ({ page }) => {
  await ready(page);
  await page.getByRole("button", { name: /Filters/ }).click();
  const facets = page.locator("details.facet");
  await facets.first().locator("summary").click();
  await facets.first().locator("input[type=checkbox]").first().check();
  // a range filter, if the panel has one in the first few columns
  const from = page.getByLabel(/ from$/).first();
  if (await from.count()) {
    await from
      .locator("xpath=ancestor::details[1]")
      .evaluate((d: HTMLDetailsElement) => (d.open = true));
    await from.fill("100000");
  }
  await shot(page, "filters");
});

test("inspector", async ({ page }) => {
  await ready(page);
  await openInspector(page);
  // the lower part of the inspector: user fields, partners, linked records, history
  await page
    .locator(".inspector")
    .getByRole("heading", { name: /^User fields/ })
    .scrollIntoViewIfNeeded();
  await page.locator(".inspector").evaluate((el) => {
    const s = el.querySelector(".body, .scroll, section")?.parentElement;
    (s ?? el).scrollTop = 400;
  });
  await shot(page, "inspector");
});

test("editing with unsent changes, Unsent sheet and Send", async ({ page }) => {
  await ready(page);
  await openInspector(page);
  await page.getByLabel("PI", { exact: true }).fill("Zora Example");
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("button", { name: "1 unsent", exact: true }),
  ).toBeVisible();
  await shot(page, "editing-unsent");
  await page.getByRole("button", { name: "1 unsent", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Unsent changes" }),
  ).toBeVisible();
  await shot(page, "unsent-changes");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /Send changes/ }).click();
  await expect(page.getByRole("button", { name: /^1 sent/ })).toBeVisible();
  await shot(page, "send");
});

test("conflicts", async ({ page }) => {
  await ready(page);
  await openInspector(page);
  await page.getByLabel("PI", { exact: true }).fill("Zora Example");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: /Send changes/ }).click();
  await expect(page.getByRole("button", { name: /^1 sent/ })).toBeVisible();
  await page.evaluate(() => (window as any).__mock.deliver("conflict"));
  await page.keyboard.press(`${await modifier(page)}+r`);
  await expect(
    page.getByRole("button", { name: /^Conflicts\s*, 1/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: /^Conflicts/ }).click();
  await expect(
    page.getByRole("button", { name: "Re-apply on current" }),
  ).toBeVisible();
  await shot(page, "conflicts");
});

test("match review", async ({ page }) => {
  await ready(page);
  await page.getByRole("button", { name: /^Match suggestions/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await shot(page, "match-review");
});

test("set PI for several rows, export, empty result", async ({ page }) => {
  await ready(page);
  await page.getByRole("button", { name: "PI missing", exact: true }).click();
  await page.getByRole("grid").focus();
  await page.keyboard.press("Space");
  await page.keyboard.press("Shift+ArrowDown");
  await page.keyboard.press("Shift+ArrowDown");
  await page.getByRole("button", { name: "Set PI…" }).first().click();
  await expect(
    page.getByRole("heading", { name: /^Set PI for/ }),
  ).toBeVisible();
  await shot(page, "set-pi");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "PI missing", exact: true }).click();
  await page.getByRole("button", { name: "Export", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Export rows" }),
  ).toBeVisible();
  await shot(page, "export");
  await page.keyboard.press("Escape");
  await page.getByRole("searchbox").fill("zzzzqq");
  await expect(
    page.getByRole("button", { name: "Clear filters" }),
  ).toBeVisible();
  await shot(page, "empty-result");
});

test("narrow window: inspector as a sheet", async ({ page }) => {
  await page.setViewportSize({ width: 960, height: 700 });
  await ready(page);
  await page.getByRole("row").nth(3).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await shot(page, "inspector-sheet");
});

test("settings", async ({ page }) => {
  await page.setViewportSize({ width: 720, height: 900 });
  await page.goto("/?window=settings");
  await expect(page.getByLabel("Language")).toBeVisible();
  await shot(page, "settings");
});

test("teams: inspector, columns, name picker", async ({ page }) => {
  await readyAs(page, "Alice Example");
  await page.getByRole("row").nth(3).click();
  const pane = page.locator(".inspector");
  await expect(
    pane.getByRole("heading", { name: "My team: Team Alpha" }),
  ).toBeVisible();
  await page.waitForTimeout(350);
  // show the user fields from "My team" down to "Shared fields" and the folded other team
  await pane.getByRole("heading", { name: "User fields" }).evaluate((el) => {
    el.scrollIntoView({ block: "start" });
  });
  await shot(page, "teams-inspector");
  await page.getByRole("button", { name: /Columns/ }).click();
  await expect(page.getByText("Show other teams' fields")).toBeVisible();
  await shot(page, "teams-columns");
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 720, height: 900 });
  await page.goto("/?window=settings&mockUser=Alice%20Example");
  await expect(page.getByText("Your team: Team Alpha")).toBeVisible();
  await shot(page, "teams-settings");
});

test("assigning records to a team: picker and bulk sheet", async ({ page }) => {
  await readyAs(page, "Alice Example");
  const search = page.getByRole("searchbox", { name: "Search" });
  await search.fill("10110000"); // proposals 0 .. 9: some without a team, some Team Alpha, some Team Beta
  await search.press("Enter");
  await expect(page.getByRole("grid")).toHaveAttribute("aria-rowcount", "11");
  const rows = page.getByRole("row").filter({ has: page.getByRole("gridcell") });
  await rows.nth(2).click();
  const pane = page.locator(".inspector");
  await expect(pane).toBeVisible();
  await page.waitForTimeout(350);
  await pane.getByRole("button", { name: /^Team:/ }).click();
  await expect(pane.getByRole("menu")).toBeVisible();
  await shot(page, "team-picker");
  await page.keyboard.press("Escape");
  await page.getByRole("grid").focus();
  await page.keyboard.press(`${await modifier(page)}+a`);
  await rows.nth(1).click({ button: "right" });
  await page.getByRole("menuitem", { name: /^Assign \d+ rows to a team/ }).click();
  const dialog = page.getByRole("dialog", { name: /^Assign \d+ records to a team/ });
  await dialog.getByRole("radio", { name: "Team Alpha" }).check();
  await expect(dialog.getByText(/will be assigned to Team Alpha/)).toBeVisible();
  await shot(page, "team-bulk");
});
