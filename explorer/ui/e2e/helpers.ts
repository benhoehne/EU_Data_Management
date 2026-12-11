import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page } from "@playwright/test";

export const SHOTS = "../design/reviews/B5";
export const SHOTS_B6 = "../design/reviews/B6";

/** Cmd on macOS, Ctrl elsewhere - the app follows `navigator.platform` the same way. */
export async function modifier(page: Page): Promise<"Meta" | "Control"> {
  return (await page.evaluate(() => /Mac|iPhone|iPad/.test(navigator.platform)))
    ? "Meta"
    : "Control";
}

export async function calls(page: Page, cmd: string): Promise<any[]> {
  return page.evaluate(
    (c) =>
      (window as any).__mock.calls
        .filter((x: any) => x.cmd === c)
        .map((x: any) => x.args),
    cmd,
  );
}

/** Tab until `target` has focus (keyboard only; fails if it is not reached). */
export async function tabTo(page: Page, target: Locator, max = 30) {
  for (let i = 0; i < max; i++) {
    if (
      await target
        .evaluate((el) => el === document.activeElement)
        .catch(() => false)
    )
      return;
    await page.keyboard.press("Tab");
  }
  await expect(target).toBeFocused();
}

export async function ready(page: Page) {
  // frozen clock: relative times ("271 days ago") stay the same between runs, so screenshots only
  // change when the UI does
  await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
  await page.goto("/");
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("row").nth(2)).toBeVisible();
  await expect(page.getByText(/of 2,?000 rows/).first()).toBeVisible();
}

/** No serious or critical accessibility findings (WCAG 2.1 A/AA rules of axe-core). */
export async function expectNoSeriousViolations(page: Page, label: string) {
  // let running CSS transitions finish first: on the slower Windows runner axe otherwise samples a
  // colour mid-fade (e.g. the sidebar counter while its row's background changes) and reports a
  // contrast failure that the settled UI does not have. Bounded: animations that never finish
  // (paused, in hidden subtrees, infinite) must not stall the scan.
  await page.evaluate(() =>
    Promise.race([
      Promise.all(
        document.getAnimations().map((a) => a.finished.catch(() => undefined)),
      ),
      new Promise((resolve) => setTimeout(resolve, 1000)),
    ]),
  );
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const bad = result.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(
    bad.map(
      (v) =>
        `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`,
    ),
    `axe findings in ${label}`,
  ).toEqual([]);
}

/** The same scan in light and dark at 1280 and 700 px wide; restores the page afterwards. */
export async function expectNoSeriousViolationsEverywhere(
  page: Page,
  label: string,
) {
  const before = page.viewportSize();
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.waitForTimeout(400); // colour transitions must have finished before axe reads the colours
    for (const width of [1280, 700]) {
      await page.setViewportSize({ width, height: before?.height ?? 800 });
      await expectNoSeriousViolations(page, `${label} (${scheme}, ${width}px)`);
    }
  }
  await page.emulateMedia({ colorScheme: "light" });
  if (before) await page.setViewportSize(before);
}

/** Run a function on the mock backend in the page (`window.__mock`). */
export async function mock<T>(
  page: Page,
  fn: string,
  arg?: unknown,
): Promise<T> {
  return page.evaluate(([f, a]) => (window as any).__mock[f as string](a), [
    fn,
    arg,
  ] as const) as Promise<T>;
}

export async function entries(page: Page): Promise<any[]> {
  return page.evaluate(() =>
    JSON.parse(JSON.stringify((window as any).__mock.editing.entries)),
  );
}

/** Select the second row and wait for the editing form of the inspector. */
export async function openInspector(page: Page, row = 3) {
  await page.getByRole("row").nth(row).click();
  await expect(page.locator(".inspector")).toBeVisible();
  await expect(page.getByLabel("PI", { exact: true })).toBeVisible();
  await page.waitForTimeout(350); // slide-in
}
