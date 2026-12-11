// Accessibility scan (axe) and screenshots: light/dark x narrow/wide, plus the popover, inspector,
// export sheet, Settings and About. Screenshots are written (design review), never compared:
// fonts differ between macOS and Windows runners.
import { expect, test } from "@playwright/test";
import { expectNoSeriousViolations, ready, SHOTS } from "./helpers";

const SIZES = {
  wide: { width: 1280, height: 800 },
  narrow: { width: 700, height: 800 },
} as const;

for (const scheme of ["light", "dark"] as const) {
  for (const [size, viewport] of Object.entries(SIZES)) {
    test.describe(`${scheme} ${size}`, () => {
      test.use({ colorScheme: scheme, viewport });

      test("table screen", async ({ page }) => {
        await ready(page);
        await expectNoSeriousViolations(page, `table ${scheme} ${size}`);
        await page.screenshot({ path: `${SHOTS}/table-${size}-${scheme}.png` });
      });

      test("filters popover, inspector and export sheet", async ({ page }) => {
        await ready(page);
        // filters popover with an active facet
        await page.getByRole("button", { name: /Filters/ }).click();
        const status = page.locator("details.facet", { hasText: "Status" });
        await status.locator("summary").click();
        await page.getByRole("checkbox", { name: /Submitted/ }).check();
        await expect(page.getByRole("list").filter({ hasText: "Status:" }).first()).toBeVisible();
        await expectNoSeriousViolations(page, `filters ${scheme} ${size}`);
        if (size === "wide") await page.screenshot({ path: `${SHOTS}/filters-${size}-${scheme}.png` });
        await page.keyboard.press("Escape");

        // inspector (docked when wide, sheet when narrow)
        await page.getByRole("row").nth(3).click();
        await expect(page.getByRole("heading", { level: 2 }).filter({ hasText: /-\d+$/ }).first()).toBeVisible();
        await expect(page.getByRole("complementary", { name: "Inspector" })).toBeVisible();
        await page.waitForTimeout(400); // slide-in
        await expectNoSeriousViolations(page, `inspector ${scheme} ${size}`);
        await page.screenshot({ path: `${SHOTS}/inspector-${size}-${scheme}.png` });
        await page.getByRole("button", { name: "Close inspector" }).click();

        // export sheet
        await page.getByRole("button", { name: "Export" }).click();
        await expect(page.getByRole("dialog", { name: "Export rows" })).toBeVisible();
        await expectNoSeriousViolations(page, `export sheet ${scheme} ${size}`);
        if (size === "wide") await page.screenshot({ path: `${SHOTS}/export-${size}-${scheme}.png` });
      });
    });
  }
}

for (const scheme of ["light", "dark"] as const) {
  test.describe(`windows ${scheme}`, () => {
    test.use({ colorScheme: scheme, viewport: { width: 640, height: 720 } });

    test("settings window", async ({ page }) => {
      await page.goto("/?window=settings");
      await expect(page.getByRole("heading", { level: 1, name: "EU Data Explorer Settings" })).toBeVisible();
      await expect(page.getByText(/you are up to date/)).toBeVisible();
      await expectNoSeriousViolations(page, `settings ${scheme}`);
      await page.screenshot({ path: `${SHOTS}/settings-${scheme}.png` });
    });

    test("about window", async ({ page }) => {
      await page.setViewportSize({ width: 460, height: 520 });
      await page.goto("/?window=about");
      const logo = page.getByRole("img", { name: "Universität Heidelberg" });
      await expect(logo).toBeVisible();
      // the logo file really loads (axe would not notice a 403 from the dev server)
      expect(await logo.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
      expect(await logo.evaluate((img: HTMLImageElement) => img.currentSrc)).toContain(
        scheme === "dark" ? "logo-negative-240w" : "logo-color-240w",
      );
      await expectNoSeriousViolations(page, `about ${scheme}`);
      await page.screenshot({ path: `${SHOTS}/about-${scheme}.png` });
    });
  });
}

test("welcome screen without a shared folder", async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 600 });
  await page.goto("/?mockRoot=none");
  await expect(page.getByRole("button", { name: /Open Settings/ })).toBeVisible();
  await expectNoSeriousViolations(page, "welcome");
});
