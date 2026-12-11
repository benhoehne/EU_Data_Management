// Keyboard-only flows against the mocked IPC, and checks of what the app sends to the backend.
import { expect, test } from "@playwright/test";
import { calls, modifier, ready, tabTo } from "./helpers";

test.use({ viewport: { width: 1280, height: 800 } });

test("keyboard only: search, filter, export (and what the backend receives)", async ({ page }) => {
  await ready(page);
  const mod = await modifier(page);

  // search with the shortcut
  await page.keyboard.press(`${mod}+f`);
  await expect(page.getByRole("searchbox", { name: "Search" })).toBeFocused();
  await page.keyboard.type("quantum");
  await page.keyboard.press("Enter");
  await expect(page.getByText(/^\d[\d,]* of 2,000 rows$/).first()).toBeVisible();
  await expect(page.locator(".chip", { hasText: "Search:" })).toBeVisible();

  // filter: shortcut opens the popover, the first summary has focus; open it and tick the first facet
  await page.keyboard.press(`${mod}+Shift+f`);
  await expect(page.getByRole("dialog", { name: "Filters" })).toBeVisible();
  await page.keyboard.press("Enter"); // opens the "Status" facet group
  await page.keyboard.press("Tab");
  await page.keyboard.press("Space");
  await expect(page.getByRole("list").filter({ hasText: "Status:" }).first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Filters" })).toBeHidden();

  // sort via the header: Tab through the toolbar, chips and the grid to the Acronym header button
  // (the header row is one tab stop since A5: Tab reaches it, the arrow keys move to the Acronym header)
  await tabTo(page, page.locator('.grid-head .sort[tabindex="0"]'));
  const acronym = page.getByRole("columnheader", { name: /Acronym/ }).getByRole("button");
  for (let i = 0; i < 12 && !(await acronym.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press("ArrowRight");
  await expect(acronym).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("columnheader", { name: /Acronym/ })).toHaveAttribute("aria-sort", "ascending");

  // export with the shortcut, choose CSV with the arrow keys, run
  await page.keyboard.press(`${mod}+e`);
  const sheet = page.getByRole("dialog", { name: "Export rows" });
  await expect(sheet).toBeVisible();
  // focus enters the sheet by itself; arrows choose the format; Tab reaches Cancel, then Export…
  await expect(sheet.getByRole("radio", { name: /Excel/ })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(sheet.getByRole("radio", { name: /CSV/ })).toBeChecked();
  await page.keyboard.press("Tab");
  await expect(sheet.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(sheet.getByRole("button", { name: "Export…" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(sheet.getByText(/rows saved to/)).toBeVisible();

  const [request] = (await calls(page, "export_rows")).slice(-1);
  expect(request.format).toBe("csv");
  expect(request.request.entity).toBe("proposals");
  expect(request.request.search).toBe("quantum");
  expect(request.request.multi).toHaveLength(1);
  expect(request.request.multi[0].key).toBe("status_code");
  expect(request.request.sort).toBe("acronym");
  expect(request.request.direction).toBe("asc");
  // the visible columns of the table are exactly what is exported
  const headers = await page.getByRole("columnheader").allInnerTexts();
  expect(request.request.columns).toHaveLength(headers.length);
  expect(request.request.columns).toContain("acronym");

  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();
});

test("the settings shortcut opens the Settings window (backend command)", async ({ page }) => {
  await ready(page);
  const mod = await modifier(page);
  await page.keyboard.press(`${mod}+,`);
  await expect.poll(async () => (await calls(page, "open_settings")).length).toBe(1);
  // a double delivery of the same key press (menu + page) is dropped
  await page.keyboard.press(`${mod}+,`);
  await page.keyboard.press(`${mod}+,`);
  await page.waitForTimeout(300);
  expect((await calls(page, "open_settings")).length).toBeLessThanOrEqual(2);
});

test("the table is virtualised and fully keyboard operable", async ({ page }) => {
  await ready(page);
  const grid = page.getByRole("grid");
  await expect(grid).toHaveAttribute("aria-rowcount", "2001");
  // ~2,000 rows, only a window of them exists in the DOM
  expect(await page.getByRole("row").count()).toBeLessThan(80);

  await grid.focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(page.locator('[role="row"][aria-selected="true"]')).toHaveAttribute("aria-rowindex", "3");
  await expect(page.locator(".inspector")).toBeVisible();
  await expect(page.getByRole("heading", { level: 2 }).filter({ hasText: /-\d+$/ }).first()).toBeVisible();

  await page.keyboard.press("End");
  await expect(page.locator('[role="row"][aria-selected="true"]')).toHaveAttribute("aria-rowindex", "2001");
  // the last page was fetched lazily
  await expect(page.locator('[role="row"][aria-selected="true"] [role="gridcell"]').first()).not.toBeEmpty();
  expect(await page.getByRole("row").count()).toBeLessThan(80);
  const queries = await calls(page, "run_query");
  expect(queries.some((q) => q.request.page === 10)).toBe(true);

  await page.keyboard.press("Home");
  await expect(page.locator('[role="row"][aria-selected="true"]')).toHaveAttribute("aria-rowindex", "2");

  // sorting by a column header with the mouse reverses on the second click
  await page.getByRole("columnheader", { name: /Total cost/ }).getByRole("button").click();
  await expect(page.getByRole("columnheader", { name: /Total cost/ })).toHaveAttribute("aria-sort", "ascending");
  await page.getByRole("columnheader", { name: /Total cost/ }).getByRole("button").click();
  await expect(page.getByRole("columnheader", { name: /Total cost/ })).toHaveAttribute("aria-sort", "descending");

  // context menu with the keyboard
  await grid.focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Shift+F10");
  await expect(page.getByRole("menu", { name: "Row actions" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu", { name: "Row actions" })).toBeHidden();
});

test("range filters for number user fields, blank handling and inline errors", async ({ page }) => {
  await ready(page);
  await page.getByRole("button", { name: /Filters/ }).click();
  const range = page.locator("details.facet", { hasText: "Amount (user)" });
  await range.locator("summary").click();
  await page.getByLabel("Amount (user) from").fill("12,5");
  await page.getByLabel("Amount (user) from").blur();
  await expect(page.getByRole("alert").first()).toContainText("Error:");
  await expect(page.getByRole("alert").first()).toContainText("not a number");
  // the previous rows stay visible
  await expect(page.getByText(/of 2,?000 rows/).first()).toBeVisible();

  await page.getByLabel("Amount (user) from").fill("100");
  await page.getByLabel("Amount (user) to").fill("2000");
  await page.getByLabel("Amount (user) to").blur();
  await expect(page.getByText("Amount (user):").first()).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);

  // "(blank)" is its own facet value
  await page.locator("details.facet", { hasText: "Status" }).locator("summary").click();
  await expect(page.getByRole("checkbox", { name: /\(blank\)/ })).toBeVisible();
});

test("a newer snapshot is offered after a focus check and reloads on demand", async ({ page }) => {
  await page.goto("/?mockPeek=9");
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByText(/snapshot 8/).first()).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByText("New snapshot 9 available")).toBeVisible();
  expect((await calls(page, "peek_snapshot")).length).toBeGreaterThan(0);
  const loadsBefore = (await calls(page, "load_snapshot")).length;
  await page.getByRole("button", { name: "Reload" }).click();
  await expect(page.getByText("New snapshot 9 available")).toBeHidden();
  await expect(page.getByText(/snapshot 9/).first()).toBeVisible();
  expect((await calls(page, "load_snapshot")).length).toBe(loadsBefore + 1);
});

test("the logo is the colour version in light mode and the negative version in dark mode", async ({ browser }) => {
  for (const scheme of ["light", "dark"] as const) {
    const context = await browser.newContext({ colorScheme: scheme, viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    await ready(page);
    const logo = page.locator(".brand-logo img");
    // wait for the image itself, not just the element: decoding can finish after the app is ready
    await expect.poll(() => logo.evaluate((img: HTMLImageElement) => (img.complete ? img.naturalWidth : 0))).toBeGreaterThan(0);
    expect(await logo.evaluate((img: HTMLImageElement) => img.currentSrc)).toContain(
      scheme === "dark" ? "logo-negative-120w" : "logo-color-120w",
    );
    // no filter, opacity or transform on the artwork (brief 10.2)
    const style = await logo.evaluate((img) => {
      const s = getComputedStyle(img);
      return { filter: s.filter, opacity: s.opacity, transform: s.transform, fit: s.objectFit };
    });
    expect(style).toEqual({ filter: "none", opacity: "1", transform: "none", fit: "fill" });
    await context.close();
  }
});

test("narrow window: no logo in the sidebar, icon-only items keep their names", async ({ page }) => {
  await page.setViewportSize({ width: 700, height: 800 });
  await ready(page);
  await expect(page.locator(".brand-logo")).toBeHidden();
  await expect(page.getByRole("button", { name: /^Proposals/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Match suggestions/ })).toBeVisible();
});
