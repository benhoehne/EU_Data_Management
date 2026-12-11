// B6 / B6a end to end against the mock backend: edit -> pending -> send, conflict re-apply, add field,
// bulk PI, match accept with the overlap warning; keyboard-only paths; axe scans in light and dark at
// 1280 and 700 px; screenshots for the design review (explorer/design/reviews/B6).
import { expect, test } from "@playwright/test";
import { calls, entries, expectNoSeriousViolations, expectNoSeriousViolationsEverywhere, mock, modifier, openInspector, ready, SHOTS_B6, tabTo } from "./helpers";

test.use({ viewport: { width: 1280, height: 800 } });

test("edit -> pending -> send, with the unsent count, the pending marker and the list", async ({ page }) => {
  await ready(page);
  await openInspector(page);
  const pi = page.getByLabel("PI", { exact: true });
  await pi.fill("Zora Neu");
  await pi.press("Enter");
  await expect(page.locator(".uf-state").first()).toContainText("Unsent");
  await expect(page.getByRole("button", { name: "1 unsent", exact: true })).toBeVisible();
  const send = page.getByRole("button", { name: /Send changes/ });
  await expect(send).toBeEnabled();
  expect(await entries(page)).toHaveLength(1);

  // the list: one line, discardable
  await page.getByRole("button", { name: "1 unsent", exact: true }).click();
  const sheet = page.getByRole("dialog", { name: "Unsent changes" });
  await expect(sheet.getByText(/PI of .*Zora Neu/)).toBeVisible();
  await expectNoSeriousViolationsEverywhere(page, "pending sheet");
  await page.screenshot({ path: `${SHOTS_B6}/pending-sheet-light.png` });
  await sheet.getByRole("button", { name: "Close" }).click();

  // send with the shortcut
  const mod = await modifier(page);
  await page.keyboard.press("Escape"); // leaves the field... closes nothing else
  await page.locator(".inspector").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press(`${mod}+s`);
  await expect(page.getByText(/Sent 1 change to the shared folder/)).toBeVisible();
  await expect(page.getByRole("button", { name: /1 sent, waiting for the operator/ })).toBeVisible();
  expect((await calls(page, "send_changes")).length).toBe(1);
  expect((await entries(page))[0].state).toBe("sent");
});

test("offline: the queue is kept and the status line says so", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
  await page.goto("/?mockOffline=1");
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("row").nth(2)).toBeVisible();
  await openInspector(page);
  await page.getByLabel("PI", { exact: true }).fill("Zora Neu");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: /Send changes/ }).click();
  const status = page.getByRole("contentinfo");
  await expect(status.getByText(/shared folder is not reachable. 1 change is kept on this computer/)).toBeVisible();
  expect((await entries(page)).map((e) => e.state)).toEqual(["queued"]);
  await expectNoSeriousViolationsEverywhere(page, "offline status");
  await page.screenshot({ path: `${SHOTS_B6}/offline-light.png` });
});

test("conflict: re-apply on the current value", async ({ page }) => {
  await ready(page);
  await openInspector(page);
  await page.getByLabel("PI", { exact: true }).fill("Zora Neu");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: /Send changes/ }).click();
  await expect(page.getByRole("button", { name: /1 sent/ })).toBeVisible();
  await page.evaluate(() => (window as any).__mock.deliver("conflict"));
  const mod = await modifier(page);
  await page.keyboard.press(`${mod}+r`);
  await expect(page.getByRole("button", { name: /^Conflicts\s*, 1/ })).toBeVisible();
  await page.getByRole("button", { name: /^Conflicts/ }).click();
  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader")).toHaveText(["Base (what you saw)", "Yours", "Current"]);
  await expect(table.getByText("Zora Neu")).toBeVisible();
  await expect(table.getByText(/Changed by Bob/)).toBeVisible();
  await expectNoSeriousViolationsEverywhere(page, "conflicts");
  await page.screenshot({ path: `${SHOTS_B6}/conflicts-wide-light.png` });
  await page.getByRole("button", { name: "Re-apply on current" }).click();
  await expect(page.getByText(/No conflicts/)).toBeVisible();
  expect((await entries(page)).map((e) => e.state)).toEqual(["queued"]);
});

test("add field: key from the label, a choice field for both entity types", async ({ page }) => {
  await ready(page);
  const mod = await modifier(page);
  await page.keyboard.press(`${mod}+Shift+n`);
  const sheet = page.getByRole("dialog", { name: "Add field" });
  await expect(sheet).toBeVisible();
  await sheet.getByLabel("Name", { exact: true }).fill("Fördersumme (€)");
  await expect(sheet.getByLabel("Key", { exact: true })).toHaveValue("foerdersumme");
  await sheet.getByRole("combobox", { name: "Type" }).selectOption("choice");
  await sheet.getByLabel(/Values, one per line/).fill("early\nlate");
  await sheet.getByRole("checkbox", { name: "Projects" }).check();
  await expectNoSeriousViolationsEverywhere(page, "add field sheet");
  await page.screenshot({ path: `${SHOTS_B6}/add-field-light.png` });
  await sheet.getByRole("button", { name: "Add field" }).click();
  await expect(sheet).toBeHidden();
  const [call] = await calls(page, "define_field");
  expect(call).toMatchObject({ entities: ["proposals", "projects"], key: "foerdersumme", fieldType: "choice", choices: ["early", "late"] });
  await expect(page.getByRole("button", { name: "2 unsent", exact: true })).toBeVisible();
});

test("bulk PI: PI missing filter, select all rows of the filter, one set_pi call", async ({ page }) => {
  await ready(page);
  await page.getByRole("button", { name: "PI missing" }).click();
  await expect(page.getByRole("button", { name: "Remove filter PI missing" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Export" })).toBeDisabled();
  const total = await page.evaluate(() => (window as any).__mock.data.proposals.filter((r: any) => !r.v["field:pi"]).length);
  await expect(page.getByText(`${total} of 2,000 rows`).first()).toBeVisible();
  // keyboard: focus the grid, select every row of the filter
  const mod = await modifier(page);
  await page.getByRole("grid").focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press(`${mod}+a`);
  await expect(page.getByText(`${total} rows selected`)).toBeVisible();
  await page.keyboard.press(`${mod}+Shift+p`);
  const sheet = page.getByRole("dialog", { name: `Set PI for ${total} rows` });
  await expect(sheet).toBeVisible();
  await sheet.getByLabel("PI").fill("Aaron Example");
  await expectNoSeriousViolationsEverywhere(page, "PI sheet");
  await page.screenshot({ path: `${SHOTS_B6}/pi-sheet-light.png` });
  await page.keyboard.press("Enter");
  await expect(sheet).toBeHidden();
  const [call] = await calls(page, "set_pi");
  expect(call.ids).toHaveLength(total);
  expect(call.text).toBe("Aaron Example");
  expect((await entries(page)).length).toBe(total); // one set_value per row
  // none of them is missing any more: the filtered list empties
  await expect(page.getByText(/No rows match/)).toBeVisible();
});

test("match accept shows the overlap warning first; undo merge explains the consequence", async ({ page }) => {
  await ready(page);
  await page.getByRole("button", { name: /^Match suggestions/ }).click();
  await expect(page.getByRole("heading", { name: /Same proposal \(6\)/ })).toBeVisible();
  await expectNoSeriousViolationsEverywhere(page, "match view");
  await page.screenshot({ path: `${SHOTS_B6}/matches-wide-light.png` });
  const first = page.getByRole("article").first();
  await expect(first.getByText(/Accepting also supersedes 2 other suggestions/)).toBeVisible();
  await first.getByRole("button", { name: /Accept: Merge into one record/ }).click();
  const sheet = page.getByRole("dialog", { name: "Accept this merge?" });
  await expect(sheet.getByText(/2 other open suggestions involve one of these records/)).toBeVisible();
  await expectNoSeriousViolationsEverywhere(page, "accept merge sheet");
  await page.screenshot({ path: `${SHOTS_B6}/accept-merge-light.png` });
  expect(await calls(page, "decide_candidate")).toHaveLength(0);
  await sheet.getByRole("button", { name: "Accept and merge" }).click();
  expect((await calls(page, "decide_candidate"))[0].decision).toBe("accept");
  await expect(page.getByText(/Queued: Merge into one record/)).toBeVisible();

  await page.getByRole("button", { name: "Undo merge…" }).first().click();
  const undo = page.getByRole("dialog", { name: "Undo this merge?" });
  await expect(undo.getByText(/will not be suggested again/)).toBeVisible();
  await undo.getByRole("button", { name: "Request undo" }).click();
  expect((await calls(page, "undo_merge")).length).toBe(1);
});

test("match with…: context menu on a row, keyboard only", async ({ page }) => {
  await ready(page);
  await page.getByRole("row").nth(3).click({ button: "right" });
  const menu = page.getByRole("menu", { name: "Row actions" });
  // B9a Part 3b: a right click on a cell adds "Copy value" and (for a filterable cell) "Filter by this value"
  const items = (await menu.getByRole("menuitem").allInnerTexts()).map((x) => x.trim());
  expect(items).toEqual(expect.arrayContaining(["Edit…", "Set PI…", "Match with…", "Copy value", "Copy row", "Copy ID", "Show inspector"]));
  await menu.getByRole("menuitem", { name: "Match with…" }).click();
  const sheet = page.getByRole("dialog", { name: /^Match .* with…$/ });
  await expect(sheet).toBeVisible();
  await sheet.getByRole("searchbox").fill("QUAN");
  const radio = sheet.getByRole("radio", { name: /QUAN/ }).first();
  await radio.check();
  await expectNoSeriousViolationsEverywhere(page, "match with sheet");
  await page.screenshot({ path: `${SHOTS_B6}/match-with-light.png` });
  await sheet.getByRole("button", { name: /^Queue:/ }).click();
  expect((await calls(page, "create_manual_match")).length).toBe(1);
});

test("keyboard only: Enter in the table edits the PI, Escape cancels, Tab commits", async ({ page }) => {
  await ready(page);
  const grid = page.getByRole("grid");
  await grid.focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  const pi = page.getByLabel("PI", { exact: true });
  await expect(pi).toBeFocused();
  await page.keyboard.type("Temp Name");
  await page.keyboard.press("Escape"); // cancels the edit, the pane stays
  await expect(page.locator(".inspector")).toBeVisible();
  expect((await calls(page, "set_field_value")).length).toBe(0);
  await page.keyboard.type("Real Name");
  await page.keyboard.press("Tab"); // leaving the field commits
  await expect.poll(async () => (await calls(page, "set_field_value")).length).toBe(1);
  expect((await calls(page, "set_field_value"))[0].input).toBe("Real Name");
  // number field: German input
  const amount = page.getByLabel("Amount (user)", { exact: true });
  await amount.fill("1.234,56");
  await amount.press("Enter");
  await expect.poll(async () => (await calls(page, "set_field_value")).length).toBe(2);
  expect((await calls(page, "set_field_value"))[1].input).toBe("1234.56");
  await tabTo(page, page.getByRole("button", { name: "Close inspector" }), 5).catch(() => {});
});

for (const scheme of ["light", "dark"] as const) {
  for (const [size, viewport] of [["wide", { width: 1280, height: 800 }], ["narrow", { width: 700, height: 800 }]] as const) {
    test.describe(`axe and screenshots ${scheme} ${size}`, () => {
      test.use({ colorScheme: scheme, viewport });

      test("inspector with pending fields", async ({ page }) => {
        await ready(page);
        await openInspector(page);
        await page.getByLabel("PI", { exact: true }).fill("Zora Neu");
        await page.keyboard.press("Enter");
        await page.getByLabel("Amount (user)", { exact: true }).fill("12abc");
        await page.keyboard.press("Enter");
        await expect(page.getByRole("alert").first()).toBeVisible();
        await expectNoSeriousViolations(page, `editing inspector ${scheme} ${size}`);
        await page.screenshot({ path: `${SHOTS_B6}/inspector-edit-${size}-${scheme}.png` });
      });

      test("conflicts, matches, sheets", async ({ page }) => {
        await ready(page);
        await page.getByRole("button", { name: /^Match suggestions/ }).click();
        await expect(page.getByRole("heading", { name: /Same proposal/ })).toBeVisible();
        await expectNoSeriousViolations(page, `matches ${scheme} ${size}`);
        await page.screenshot({ path: `${SHOTS_B6}/matches-${size}-${scheme}.png` });
        await page.getByRole("article").first().getByRole("button", { name: /Accept:/ }).click();
        await expect(page.getByRole("dialog", { name: "Accept this merge?" })).toBeVisible();
        await expectNoSeriousViolations(page, `accept sheet ${scheme} ${size}`);
        await page.screenshot({ path: `${SHOTS_B6}/accept-${size}-${scheme}.png` });
        await page.keyboard.press("Escape");
        await page.getByRole("button", { name: /^Conflicts/ }).click();
        await expect(page.getByText(/No conflicts/)).toBeVisible();
        await expectNoSeriousViolations(page, `no conflicts ${scheme} ${size}`);
        await page.getByRole("button", { name: /^Proposals/ }).click();
        await page.keyboard.press((await modifier(page)) + "+Shift+n");
        await expect(page.getByRole("dialog", { name: "Add field" })).toBeVisible();
        await expectNoSeriousViolations(page, `add field ${scheme} ${size}`);
        await page.screenshot({ path: `${SHOTS_B6}/add-field-${size}-${scheme}.png` });
      });
    });
  }
}
