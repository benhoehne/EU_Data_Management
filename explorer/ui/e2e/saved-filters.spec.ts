// B12: saved filters. Save in Proposals, switch to Projects (which has no partner count and no role column),
// apply with skipped conditions, rename / overwrite / delete with undo, export and import through the dialog
// commands (stubbed by the mock backend), keyboard use, axe (A + AA) in light and dark at 1280 and 700 px.
import { expect, test, type Page } from "@playwright/test";
import { calls, expectNoSeriousViolationsEverywhere, ready } from "./helpers";

test.use({ viewport: { width: 1280, height: 800 } });
test.describe.configure({ timeout: 180_000 });

const trigger = (page: Page) => page.getByRole("button", { name: /^Saved filters/ });
const panel = (page: Page) => page.getByRole("dialog", { name: "Saved filters" });
const status = (page: Page) => page.locator(".statusline");

async function openPanel(page: Page) {
  await trigger(page).click();
  await expect(panel(page)).toBeVisible();
}

/** Partners >= 3, search "a", sorted by Role: three things that Projects does not all have. */
async function setUpFilter(page: Page) {
  await page.getByRole("button", { name: /^Filters/ }).first().click();
  await page.getByText("Partners", { exact: true }).first().click();
  const from = page.getByRole("textbox", { name: /Partners/ }).first();
  await from.fill("3");
  await from.press("Tab");
  await page.keyboard.press("Escape");
  await page.getByRole("searchbox", { name: "Search" }).fill("a");
  await page.getByRole("searchbox", { name: "Search" }).press("Enter");
  await page.getByRole("columnheader", { name: /^Role/ }).click();
  await expect(page.getByText(/Partners:/).first()).toBeVisible();
}

async function saveAs(page: Page, name: string) {
  await panel(page).getByRole("button", { name: "Save current filter…" }).click();
  await panel(page).getByRole("textbox", { name: "Name for the saved filter" }).fill(name);
  await page.keyboard.press("Enter");
}

test("save, switch view, apply with skipped conditions, rename, overwrite, delete and undo", async ({ page }) => {
  await ready(page);

  // nothing to save yet
  await openPanel(page);
  await expect(panel(page).getByRole("button", { name: "Save current filter…" })).toBeDisabled();
  await expect(panel(page).getByText(/Nothing to save yet/)).toBeVisible();
  await page.keyboard.press("Escape");

  await setUpFilter(page);
  await openPanel(page);
  await saveAs(page, "Big projects");
  await expect(panel(page).getByRole("button", { name: /^Big projects/ })).toHaveAttribute("aria-current", "true");
  await expect(page.getByTestId("saved-active")).toHaveText("Saved filter: Big projects");
  const stored = JSON.parse(await page.evaluate(() => localStorage.getItem("savedFilters:v1")!));
  expect(stored.version).toBe(1);
  expect(stored.filters[0]).toMatchObject({ name: "Big projects", search: "a", ranges: { number_of_partners: { min: "3", max: "" } }, sort: { key: "own_role", dir: "asc" } });
  expect(JSON.stringify(stored)).not.toMatch(/widths|order|columns/);

  // a change afterwards shows as modified
  await page.keyboard.press("Escape");
  await page.getByRole("searchbox", { name: "Search" }).fill("ab");
  await page.getByRole("searchbox", { name: "Search" }).press("Enter");
  await expect(page.getByTestId("saved-active")).toHaveText("Saved filter: Big projects (modified)");

  // another view: conditions of columns that are not there are skipped and named, non-modally
  await page.getByRole("button", { name: /^Projects/ }).click();
  await expect(page.getByTestId("saved-active")).toHaveCount(0);
  await openPanel(page);
  await panel(page).getByRole("button", { name: /^Big projects/ }).click();
  await expect(panel(page)).toBeHidden();
  await expect(trigger(page)).toBeFocused();
  await expect(status(page)).toContainText("2 conditions skipped: Partners, sort by Role – not in this view");
  await expect(page.getByTestId("saved-active")).toHaveText("Saved filter: Big projects");
  await expect(page.getByText(/Search:/).first()).toBeVisible();
  await expect(page.getByRole("columnheader", { name: /^Role/ })).toHaveCount(0);

  // rename (keyboard), overwrite with the current filter, delete + undo
  await openPanel(page);
  await panel(page).getByRole("button", { name: "Rename Big projects" }).click();
  const rename = panel(page).getByRole("textbox", { name: "New name for Big projects" });
  await expect(rename).toBeFocused(); // focus moves into the new field
  await page.keyboard.type("Large"); // the text was selected, so this replaces it
  await page.keyboard.press("Enter");
  await expect(panel(page).getByRole("button", { name: "Rename Large" })).toBeFocused();
  await expect(panel(page).getByRole("button", { name: /^Large/ })).toBeVisible();
  await expect(page.getByTestId("saved-active")).toHaveText("Saved filter: Large");

  await panel(page).getByRole("button", { name: "Overwrite Large with the current filter" }).click();
  expect(JSON.parse(await page.evaluate(() => localStorage.getItem("savedFilters:v1")!)).filters[0].sort).toBeNull();

  await panel(page).getByRole("button", { name: "Delete Large" }).click();
  // the row turns into "deleted - Undo" in place, and Undo has focus (keyboard users stay in the popover)
  await expect(panel(page).getByText("Filter “Large” deleted.")).toBeVisible();
  await expect(status(page)).toContainText("Filter “Large” deleted.");
  await expect(panel(page).getByRole("button", { name: "Undo: delete of saved filter Large" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(panel(page).getByRole("button", { name: /^Large/ })).toBeVisible();
});

test("a same-name save asks before it replaces (keyboard only, focus never falls to the page)", async ({ page }) => {
  await ready(page);
  await setUpFilter(page);
  const inPanel = () => panel(page).evaluate((el) => el.contains(document.activeElement));
  await trigger(page).focus();
  await page.keyboard.press("Enter");
  await panel(page).getByRole("button", { name: "Save current filter…" }).focus();
  await page.keyboard.press("Enter");
  await expect(panel(page).getByRole("textbox", { name: "Name for the saved filter" })).toBeFocused();
  await page.keyboard.type("Mine");
  await page.keyboard.press("Enter");
  await expect(panel(page).getByRole("button", { name: /^Mine/ })).toBeVisible();
  await expect(panel(page).getByRole("button", { name: "Save current filter…" })).toBeFocused();

  await page.keyboard.press("Escape");
  await page.getByRole("searchbox", { name: "Search" }).fill("zz");
  await page.getByRole("searchbox", { name: "Search" }).press("Enter");
  await trigger(page).focus();
  await page.keyboard.press("Enter");
  await panel(page).getByRole("button", { name: "Save current filter…" }).focus();
  await page.keyboard.press("Enter");
  await page.keyboard.type("mine");
  await page.keyboard.press("Enter");
  await expect(panel(page).getByText("A saved filter named “mine” exists. Replace it?")).toBeVisible();
  await expect(panel(page).getByRole("button", { name: "Replace", exact: true })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(panel(page).getByRole("button", { name: "Keep existing" })).toBeFocused();
  await page.keyboard.press("Enter");
  expect(await inPanel()).toBe(true);
  await expect(panel(page).getByRole("textbox", { name: "Name for the saved filter" })).toBeFocused();
  expect(JSON.parse(await page.evaluate(() => localStorage.getItem("savedFilters:v1")!)).filters[0].search).toBe("a");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Enter"); // Replace has focus
  const filters = JSON.parse(await page.evaluate(() => localStorage.getItem("savedFilters:v1")!)).filters;
  expect(filters).toHaveLength(1);
  expect(filters[0]).toMatchObject({ name: "Mine", search: "zz" });
  expect(await inPanel()).toBe(true);
  await page.keyboard.press("Escape"); // still reaches the popover
  await expect(panel(page)).toBeHidden();
  await expect(trigger(page)).toBeFocused();
});

test("export writes the file through the dialog command; import merges, asks about same names, rejects bad files", async ({ page }) => {
  await ready(page);
  await setUpFilter(page);
  await openPanel(page);
  await saveAs(page, "Alpha");
  await panel(page).getByRole("button", { name: "Export…" }).click();
  await expect(status(page)).toContainText("1 saved filter exported to");
  const saved = (await calls(page, "save_json_file"))[0];
  expect(saved.suggestedName).toBe("saved-filters.json");
  expect(JSON.parse(saved.content)).toMatchObject({ version: 1, filters: [{ name: "Alpha" }] });

  const feed = (text: string | null) => page.evaluate((t) => ((window as any).__mock.state.openJson = t), text);
  await feed(JSON.stringify({ version: 1, filters: [{ name: "alpha", search: "other" }, { name: "Beta", search: "b" }] }));
  await panel(page).getByRole("button", { name: "Import…" }).click();
  await expect(panel(page).getByText(/same names already exist: alpha/)).toBeVisible();
  await panel(page).getByRole("button", { name: "Replace", exact: true }).click();
  await expect(panel(page).getByRole("button", { name: "Import…" })).toBeFocused();
  await expect(panel(page).getByRole("button", { name: /^alpha/ })).toBeVisible();
  await expect(panel(page).getByRole("button", { name: /^Beta/ })).toBeVisible();

  await feed(JSON.stringify({ version: 9, filters: [] }));
  await panel(page).getByRole("button", { name: "Import…" }).click();
  await expect(status(page)).toContainText("version this app does not know");
  await feed("{ nope");
  await panel(page).getByRole("button", { name: "Import…" }).click();
  await expect(status(page)).toContainText("not valid JSON");
  await feed(JSON.stringify({ version: 1, filters: [{ name: "x", multi: { a: "not a list" } }] }));
  await panel(page).getByRole("button", { name: "Import…" }).click();
  await expect(status(page)).toContainText("damaged");
  expect(JSON.parse(await page.evaluate(() => localStorage.getItem("savedFilters:v1")!)).filters).toHaveLength(2);
});

test("keyboard: open with Enter, focus moves in, Escape closes and returns to the button", async ({ page }) => {
  await ready(page);
  await trigger(page).focus();
  await page.keyboard.press("Enter");
  await expect(panel(page)).toBeVisible();
  expect(await panel(page).evaluate((el) => el.contains(document.activeElement))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(panel(page)).toBeHidden();
  await expect(trigger(page)).toBeFocused();
});

test("axe: the popover with entries, an error and a replace prompt, the active line and the notice; the popover stays inside the window", async ({ page }) => {
  await ready(page);
  await setUpFilter(page);
  await openPanel(page);
  await saveAs(page, "A fairly long name for a saved filter that wraps in the popover");
  await panel(page).getByRole("button", { name: "Save current filter…" }).click();
  await panel(page).getByRole("textbox", { name: "Name for the saved filter" }).fill("   ");
  await page.keyboard.press("Enter");
  await expect(panel(page).getByText("Enter a name.")).toBeVisible();
  await panel(page).getByRole("textbox", { name: "Name for the saved filter" }).fill("a fairly long name for a saved filter that wraps in the popover");
  await page.keyboard.press("Enter");
  await expect(panel(page).getByText(/Replace it\?/)).toBeVisible();
  await page.evaluate(() => ((window as any).__mock.state.openJson = JSON.stringify({ version: 1, filters: [{ name: "A FAIRLY long name for a saved filter that wraps in the popover" }] })));
  await panel(page).getByRole("button", { name: "Import…" }).click();
  await expect(panel(page).getByText(/same names already exist/)).toBeVisible();
  for (const width of [1280, 700, 500]) {
    await page.setViewportSize({ width, height: 800 });
    await page.waitForTimeout(100); // the resize handler re-measures
    const box = (await panel(page).boundingBox())!;
    expect(box.x, `popover left edge at ${width}px`).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, `popover right edge at ${width}px`).toBeLessThanOrEqual(width);
  }
  await page.setViewportSize({ width: 1280, height: 800 });
  await expectNoSeriousViolationsEverywhere(page, "saved filters popover");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /^Projects/ }).click();
  await openPanel(page);
  await panel(page).getByRole("button", { name: /^A fairly/ }).click();
  await expect(status(page)).toContainText("skipped");
  await expectNoSeriousViolationsEverywhere(page, "saved filter applied with a skipped notice");
});
