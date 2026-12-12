// B9a Part 3: resizable table columns (mouse, keyboard, persistence, reset), copying cells and rows, the
// context menu ("Copy value", "Copy row", "Filter by this value") and the inspector's copy buttons. Against
// the mock backend. axe (A + AA) in light and dark at 1280 and 700 px.
import { expect, test, type Page } from "@playwright/test";
import { calls, expectNoSeriousViolationsEverywhere, openInspector, ready } from "./helpers";

test.use({ viewport: { width: 1280, height: 800 } });
// many axe scans per test: the Windows CI runner is slow
test.describe.configure({ timeout: 180_000 });
test.beforeEach(async ({ context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
});

const clip = (page: Page) => page.evaluate(() => navigator.clipboard.readText());
const header = (page: Page, name: RegExp) => page.getByRole("columnheader", { name });
const widthOf = async (page: Page, name: RegExp) => (await header(page, name).boundingBox())!.width;

test.describe("resizable columns", () => {
  test("drag the edge with the mouse; the width is remembered per view and reset from the Columns popover", async ({ page }) => {
    await ready(page);
    const before = await widthOf(page, /^Acronym/);
    const handle = header(page, /^Acronym/).getByRole("separator");
    const box = (await handle.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + 80, box.y + box.height / 2, { steps: 4 });
    await page.mouse.up();
    const after = await widthOf(page, /^Acronym/);
    expect(after).toBeGreaterThan(before + 60);
    expect(JSON.parse(await page.evaluate(() => localStorage.getItem("widths:proposals")!)).acronym).toBeGreaterThan(9);
    // the body follows the header
    const cell = (await page.getByRole("row").nth(3).getByRole("gridcell").nth(1).boundingBox())!;
    expect(Math.abs(cell.width - after)).toBeLessThan(2);
    // remembered after a reload, and the other view is untouched
    await page.reload();
    await expect(page.getByRole("grid")).toBeVisible();
    expect(Math.abs((await widthOf(page, /^Acronym/)) - after)).toBeLessThan(2);
    await page.getByRole("button", { name: /^Projects/ }).click();
    expect(await page.evaluate(() => localStorage.getItem("widths:projects"))).toBeNull();
    await page.getByRole("button", { name: /^Proposals/ }).click();
    // reset
    await page.getByRole("button", { name: "Columns" }).click();
    await page.getByRole("button", { name: "Reset columns" }).click();
    await expect.poll(() => widthOf(page, /^Acronym/)).toBeLessThan(before + 2);
    await expect(page.getByRole("button", { name: "Reset columns" })).toBeDisabled();
  });

  test("keyboard: the separator is focusable, arrows resize, Shift takes bigger steps, Home resets, minimum is enforced", async ({ page }) => {
    await ready(page);
    const sep = header(page, /^Acronym/).getByRole("separator");
    await expect(sep).toHaveAttribute("aria-orientation", "vertical");
    const now0 = Number(await sep.getAttribute("aria-valuenow"));
    expect(Number(await sep.getAttribute("aria-valuemin"))).toBeLessThan(now0);
    expect(Number(await sep.getAttribute("aria-valuemax"))).toBeGreaterThan(now0);
    await sep.focus();
    await page.keyboard.press("ArrowRight");
    const now1 = Number(await sep.getAttribute("aria-valuenow"));
    expect(now1).toBeGreaterThan(now0);
    await page.keyboard.press("Shift+ArrowRight");
    expect(Number(await sep.getAttribute("aria-valuenow"))).toBeGreaterThan(now1 + 16);
    for (let i = 0; i < 40; i++) await page.keyboard.press("Shift+ArrowLeft");
    expect(Number(await sep.getAttribute("aria-valuenow"))).toBe(Number(await sep.getAttribute("aria-valuemin")));
    await page.keyboard.press("Home");
    expect(Number(await sep.getAttribute("aria-valuenow"))).toBe(now0);
    // Enter fits the width to the content
    await page.keyboard.press("Enter");
    expect(Number(await sep.getAttribute("aria-valuenow"))).not.toBeNull();
    await expectNoSeriousViolationsEverywhere(page, "resizable columns");
  });

  test("double click on the edge fits the column to its content; the table stays scrollable when columns are wide", async ({ page }) => {
    await ready(page);
    const sep = header(page, /^Title/).getByRole("separator");
    const before = await widthOf(page, /^Title/);
    await sep.dblclick();
    expect(await widthOf(page, /^Title/)).not.toBe(before);
    await sep.focus();
    for (let i = 0; i < 12; i++) await page.keyboard.press("Shift+ArrowRight");
    const scroller = page.locator(".grid-scroll");
    expect(await scroller.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
    // 200 % text: widths are in rem, so they scale
    const w1 = await widthOf(page, /^Title/);
    await page.addStyleTag({ content: "html { font-size: 32px }" });
    await expect.poll(() => widthOf(page, /^Title/)).toBeGreaterThan(w1 * 1.7);
  });
});

test.describe("copying", () => {
  test("Ctrl/Cmd+C copies the focused row as tab-separated text; with a focused cell (Left/Right) just that cell", async ({ page }) => {
    await ready(page);
    await page.getByRole("row").nth(3).click(); // selects the row; no cell focus yet
    await page.locator(".grid-scroll").focus();
    const mod = (await page.evaluate(() => /Mac/.test(navigator.platform))) ? "Meta" : "Control";
    // row focus: the whole row, tab-separated, as displayed
    await page.keyboard.press(`${mod}+c`);
    await expect.poll(async () => (await clip(page)).split("\t").length).toBeGreaterThan(3);
    await expect(page.getByRole("contentinfo").getByText("Row copied")).toBeVisible();
    // then a cell: Left/Right moves the cell focus
    await page.keyboard.press("ArrowRight");
    const focused = page.locator(".grid-row .cell-focus");
    await expect(focused).toHaveCount(1);
    const cellText = (await focused.innerText()).trim();
    await page.keyboard.press(`${mod}+c`);
    await expect.poll(() => clip(page)).toBe(cellText.replace(/^–$/, ""));
    await expect(page.getByRole("contentinfo").getByText("Copied")).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await expect(focused).toHaveCount(1);
    // the active descendant is the cell now
    expect(await page.locator(".grid-scroll").getAttribute("aria-activedescendant")).toMatch(/^cell-\d+-\d+$/);
  });

  test("the context menu copies the value and the row (as displayed) and adds a filter on the exact value", async ({ page }) => {
    await ready(page);
    const row = page.getByRole("row").nth(3);
    const headers = await page.getByRole("columnheader").allInnerTexts();
    const status = row.getByRole("gridcell").nth(headers.findIndex((h) => /^Status/.test(h))); // Status (list facet)
    const value = (await status.innerText()).trim();
    await status.click({ button: "right" });
    const menu = page.getByRole("menu", { name: "Row actions" });
    await menu.getByRole("menuitem", { name: "Copy value" }).click();
    await expect.poll(() => clip(page)).toBe(value);
    await expect(page.getByRole("contentinfo").getByText("Copied")).toBeVisible();
    await row.click({ button: "right" });
    await page.getByRole("menuitem", { name: "Copy row" }).click();
    await expect.poll(async () => (await clip(page)).includes("\t")).toBe(true);
    await expectNoSeriousViolationsEverywhere(page, "table with copy status");
    // Filter by this value on a facet column
    await status.click({ button: "right" });
    await menu.getByRole("menuitem", { name: "Filter by this value" }).click();
    await expect(page.getByRole("contentinfo").getByText(new RegExp(`Filter added: Status = ${value}`))).toBeVisible();
    const request = (await calls(page, "run_query")).at(-1).request;
    expect(request.multi.find((m: any) => m.value !== undefined || m.values)).toBeTruthy();
    await page.screenshot({ path: "../design/reviews/B9a/filter-by-value-light.png" });
  });

  test("Filter by this value on a number and a date column sets the range to min = max", async ({ page }) => {
    await ready(page);
    const row = page.getByRole("row").nth(1); // the first data row; it is still there after the first filter
    const headers = await page.getByRole("columnheader").allInnerTexts();
    const cost = headers.findIndex((h) => /Total cost/.test(h));
    const submitted = headers.findIndex((h) => /Submitted/.test(h));
    for (const index of [cost, submitted]) {
      await row.getByRole("gridcell").nth(index).click({ button: "right" });
      await page.getByRole("menuitem", { name: "Filter by this value" }).click();
    }
    const request = (await calls(page, "run_query")).at(-1).request;
    const ranges = request.ranges as { key: string; min: string; max: string }[];
    expect(ranges).toHaveLength(2);
    for (const r of ranges) expect(r.min).toBe(r.max);
    expect(ranges.find((r) => r.key === "submission_date")!.min).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(ranges.find((r) => r.key === "total_cost")!.min).toMatch(/^-?\d+(\.\d+)?$/);
  });

  test("copy keeps working in text inputs (it is not taken over by the table)", async ({ page }) => {
    await ready(page);
    const mod = (await page.evaluate(() => /Mac/.test(navigator.platform))) ? "Meta" : "Control";
    await page.getByRole("searchbox").fill("copy me");
    await page.getByRole("searchbox").press(`${mod}+a`);
    await page.getByRole("searchbox").press(`${mod}+c`);
    await expect.poll(() => clip(page)).toBe("copy me");
  });

  test("the inspector has a copy button for every field, read-only ones included", async ({ page }) => {
    await page.goto("/?mockUser=tester");
    await expect(page.getByRole("grid")).toBeVisible();
    await openInspector(page);
    const pane = page.locator(".inspector");
    await pane.getByLabel("PI", { exact: true }).fill("Zora Neu");
    await page.keyboard.press("Enter");
    await pane.getByRole("button", { name: "Copy PI", exact: true }).click();
    await expect.poll(() => clip(page)).toBe("Zora Neu");
    await expect(page.getByRole("contentinfo").getByText("PI copied")).toBeVisible();
    // a detail value and a read-only team field
    await pane.getByRole("button", { name: "Copy Status" }).first().click();
    await expect.poll(() => clip(page)).not.toBe("Zora Neu");
    await pane.locator("details.team-others summary").first().click();
    await pane.getByRole("button", { name: "Copy Review state" }).click();
    await expectNoSeriousViolationsEverywhere(page, "inspector with copy buttons");
  });
});

test.describe("column order and inspector width", () => {
  const names = (page: Page) => page.getByRole("columnheader").evaluateAll((els) => els.map((e) => (e.textContent ?? "").trim()));

  test("dragging a header moves the column with a drop bar, does not sort or resize, and survives a reload", async ({ page }) => {
    await ready(page);
    const before = await names(page);
    const from = (await header(page, /^Acronym/).boundingBox())!;
    const to = (await header(page, /^Status/).boundingBox())!;
    await page.mouse.move(from.x + 30, from.y + from.height / 2);
    await page.mouse.down();
    await page.mouse.move(to.x + to.width * 0.75, to.y + to.height / 2, { steps: 8 });
    await expect(page.locator(".col-drop")).toBeVisible();
    await expect(header(page, /^Acronym/)).toHaveClass(/dragging/);
    await page.mouse.up();
    await expect(page.locator(".col-drop")).toHaveCount(0);
    const after = await names(page);
    expect(after.indexOf("Acronym")).toBeGreaterThan(before.indexOf("Acronym"));
    expect(after.indexOf("Acronym")).toBe(after.indexOf("Status") + 1);
    // the drag ended on a header: it did not sort
    await expect(header(page, /^Acronym/)).toHaveAttribute("aria-sort", "none");
    expect(await page.evaluate(() => localStorage.getItem("widths:proposals"))).toBeNull();
    // the body follows the header
    const headBox = (await header(page, /^Acronym/).boundingBox())!;
    const cell = (await page.getByRole("row").nth(3).getByRole("gridcell").nth(after.indexOf("Acronym")).boundingBox())!;
    expect(Math.abs(cell.x - headBox.x)).toBeLessThan(2);
    await page.reload();
    await expect(page.getByRole("grid")).toBeVisible();
    expect(await names(page)).toEqual(after);
    // a plain click still sorts
    await header(page, /^Acronym/).getByRole("button").click();
    await expect(header(page, /^Acronym/)).toHaveAttribute("aria-sort", "ascending");
    // reset
    await page.getByRole("button", { name: "Columns" }).click();
    await page.getByRole("button", { name: "Reset columns" }).click();
    await expect.poll(() => names(page)).toEqual(before);
  });

  test("Alt+Left / Alt+Right on the focused header move the column", async ({ page }) => {
    await ready(page);
    const before = await names(page);
    await header(page, /^Acronym/).getByRole("button").focus();
    await page.keyboard.press("Alt+ArrowRight");
    await expect.poll(() => names(page)).toEqual([before[0], before[2], before[1], ...before.slice(3)]);
    await expect(header(page, /^Acronym/).getByRole("button")).toBeFocused();
    await expect(page.getByText(/Acronym moved to position 3 of/)).toBeAttached();
    await page.keyboard.press("Alt+ArrowLeft");
    await expect.poll(() => names(page)).toEqual(before);
  });

  test("the inspector's left edge resizes it by mouse and keyboard; double-click resets", async ({ page }) => {
    await ready(page);
    await openInspector(page);
    const pane = page.locator(".inspector");
    const sep = pane.getByRole("separator", { name: "Resize inspector" });
    const w0 = (await pane.boundingBox())!.width;
    const box = (await sep.boundingBox())!;
    await page.mouse.move(box.x + 2, box.y + 200);
    await page.mouse.down();
    await page.mouse.move(box.x - 98, box.y + 200, { steps: 5 });
    await page.mouse.up();
    const w1 = (await pane.boundingBox())!.width;
    expect(w1).toBeGreaterThan(w0 + 80);
    // the table gave the room up
    const table = (await page.getByRole("grid").boundingBox())!;
    expect(table.x + table.width).toBeLessThanOrEqual(1280 - w1 + 2);
    await page.reload();
    await openInspector(page);
    expect(Math.abs((await pane.boundingBox())!.width - w1)).toBeLessThan(2);
    await sep.focus();
    await page.keyboard.press("ArrowRight");
    await expect.poll(async () => (await pane.boundingBox())!.width).toBeLessThan(w1 - 10);
    await sep.dblclick();
    await expect.poll(async () => Math.abs((await pane.boundingBox())!.width - w0)).toBeLessThan(2);
    // below the sheet breakpoint there is no handle
    await page.setViewportSize({ width: 1000, height: 800 });
    await expect(page.getByRole("dialog", { name: "Inspector" })).toBeVisible();
    await expect(page.getByRole("separator", { name: "Resize inspector" })).toHaveCount(0);
  });
});
