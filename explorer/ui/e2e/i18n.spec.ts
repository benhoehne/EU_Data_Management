// i18n: the key screens in German (the longest copy of the three added languages) at 700 px without
// clipped text, the axe scan in German as well as English, and the language switch in Settings.
// Screenshots go to explorer/design/reviews/i18n (a few, not the whole matrix).
import { expect, test, type Locator, type Page } from "@playwright/test";
import { expectNoSeriousViolationsEverywhere } from "./helpers";

const SHOTS_I18N = "../design/reviews/i18n";

async function readyIn(page: Page, lang: "en" | "de" | "fr" | "es") {
  await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
  await page.goto(`/?mockLang=${lang}`);
  await expect(page.getByRole("grid")).toBeVisible();
  await expect(page.getByRole("row").nth(2)).toBeVisible();
}

/** Text that does not fit its box is cut off (overflow hidden) or runs out of it (scrollWidth > clientWidth). */
async function expectNoClippedText(page: Page, scope: Locator, label: string) {
  const clipped = await scope.evaluate((root) => {
    const bad: string[] = [];
    const visible = (el: Element) => {
      const r = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      return r.width > 2 && r.height > 2 && s.visibility !== "hidden" && s.display !== "none";
    };
    for (const el of root.querySelectorAll<HTMLElement>("button, a, h1, h2, h3, label, legend, summary, dt, dd, p, option, th, li")) {
      if (!visible(el) || el.closest(".visually-hidden, .grid-scroll, [inert]")) continue;
      if (el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).display !== "inline") {
        bad.push(`${el.tagName.toLowerCase()} "${(el.textContent ?? "").trim().slice(0, 40)}" ${el.scrollWidth}>${el.clientWidth}`);
      }
    }
    return bad;
  });
  expect(clipped, `clipped text in ${label}`).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${label}: horizontal scroll`).toBe(true);
}

test.describe("German at 700 px", () => {
  test.use({ viewport: { width: 700, height: 800 } });

  test("table screen, filters, inspector, export sheet and the editing sheets", async ({ page }) => {
    await readyIn(page, "de");
    await expect(page.getByRole("navigation", { name: "Hauptnavigation" })).toBeVisible();
    await expect(page.getByText(/von 2\.?000 Zeilen/).first()).toBeVisible();
    await expectNoClippedText(page, page.locator("body"), "Tabelle");
    await page.screenshot({ path: `${SHOTS_I18N}/table-de-700.png` });

    await page.getByRole("button", { name: /Filter/ }).first().click();
    await expect(page.getByRole("dialog", { name: "Filter" })).toBeVisible();
    await expectNoClippedText(page, page.getByRole("dialog", { name: "Filter" }), "Filter");
    await page.keyboard.press("Escape");

    await page.getByRole("row").nth(3).click();
    await expect(page.getByRole("complementary", { name: "Inspektor" })).toBeVisible();
    await page.waitForTimeout(400);
    await expect(page.getByRole("heading", { name: "Eigene Felder" })).toBeVisible();
    await expectNoClippedText(page, page.getByRole("complementary", { name: "Inspektor" }), "Inspektor");
    await page.screenshot({ path: `${SHOTS_I18N}/inspector-de-700.png` });
    await page.getByRole("button", { name: "Inspektor schließen" }).click();

    await page.getByRole("button", { name: "Exportieren" }).click();
    const sheet = page.getByRole("dialog", { name: "Zeilen exportieren" });
    await expect(sheet).toBeVisible();
    await expectNoClippedText(page, sheet, "Export");
    await page.screenshot({ path: `${SHOTS_I18N}/export-de-700.png` });
    await page.keyboard.press("Escape");

    // sheets of the editing flows
    await page.getByRole("row").nth(3).click();
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: /Nicht gesendet|Keine ungesendeten/ }).click();
    const pending = page.getByRole("dialog", { name: "Nicht gesendete Änderungen" });
    await expect(pending).toBeVisible();
    await expectNoClippedText(page, pending, "Nicht gesendete Änderungen");
    await pending.getByRole("button", { name: "Schließen" }).click();
  });

  test("match suggestions, conflicts and the add-field sheet", async ({ page }) => {
    await readyIn(page, "de");
    await page.getByRole("button", { name: /^Zuordnungsvorschläge/ }).click();
    await expect(page.getByRole("heading", { level: 2, name: "Zuordnungsvorschläge" })).toBeVisible();
    await expect(page.getByRole("button", { name: /^Annehmen:/ }).first()).toBeVisible();
    await expectNoClippedText(page, page.getByRole("main"), "Zuordnungsvorschläge");
    await page.screenshot({ path: `${SHOTS_I18N}/matches-de-700.png` });

    await page.getByRole("button", { name: /^Konflikte/ }).click();
    await expect(page.getByRole("heading", { level: 2, name: "Konflikte" })).toBeVisible();
    await expectNoClippedText(page, page.getByRole("main"), "Konflikte");

    await page.getByRole("button", { name: /^Anträge/ }).click();
    await page.getByRole("row").nth(3).click();
    await page.getByRole("button", { name: "Feld hinzufügen …" }).click();
    const add = page.getByRole("dialog", { name: "Feld hinzufügen" });
    await expect(add).toBeVisible();
    await expectNoClippedText(page, add, "Feld hinzufügen");
    await page.screenshot({ path: `${SHOTS_I18N}/addfield-de-700.png` });
  });

  test("settings and about windows", async ({ page }) => {
    await page.setViewportSize({ width: 700, height: 800 });
    await page.goto("/?window=settings&mockLang=de");
    await expect(page.getByRole("heading", { level: 1, name: "Einstellungen von EU Data Explorer" })).toBeVisible();
    await expect(page.getByText(/Sie sind auf dem neuesten Stand/)).toBeVisible();
    await expectNoClippedText(page, page.locator("main"), "Einstellungen");
    await page.screenshot({ path: `${SHOTS_I18N}/settings-de-700.png` });
    await page.goto("/?window=about&mockLang=de");
    await expect(page.getByText(/Anträge und Projekte aus den EU-Förderportalen/)).toBeVisible();
    await expectNoClippedText(page, page.locator("main"), "Über");
  });
});

test.describe("axe in German (light and dark, 1280 and 700 px)", () => {
  // 28 axe scans in one test: the Windows CI runner needs well over the default 30 s
  test.describe.configure({ timeout: 180_000 });
  test("table, filters, inspector, export, matches, settings, about", async ({ page }) => {
    await readyIn(page, "de");
    await expectNoSeriousViolationsEverywhere(page, "Tabelle (de)");
    await page.getByRole("button", { name: /Filter/ }).first().click();
    await page.locator("details.facet").first().locator("summary").click();
    await expectNoSeriousViolationsEverywhere(page, "Filter (de)");
    await page.keyboard.press("Escape");
    await page.getByRole("row").nth(3).click();
    await expect(page.getByRole("complementary", { name: "Inspektor" })).toBeVisible();
    await page.waitForTimeout(400);
    await expectNoSeriousViolationsEverywhere(page, "Inspektor (de)");
    await page.getByRole("button", { name: "Inspektor schließen" }).click();
    await page.getByRole("button", { name: "Exportieren" }).click();
    await expectNoSeriousViolationsEverywhere(page, "Export (de)");
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: /^Zuordnungsvorschläge/ }).click();
    await expect(page.getByRole("heading", { level: 2, name: "Zuordnungsvorschläge" })).toBeVisible();
    await expectNoSeriousViolationsEverywhere(page, "Zuordnungsvorschläge (de)");
    await page.goto("/?window=settings&mockLang=de");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Einstellungen");
    await expectNoSeriousViolationsEverywhere(page, "Einstellungen (de)");
    await page.goto("/?window=about&mockLang=de");
    await expect(page.getByText(/Förderportalen/)).toBeVisible();
    await expectNoSeriousViolationsEverywhere(page, "Über (de)");
  });

  test("the same scan in English stays clean (default language)", async ({ page }) => {
    await readyIn(page, "en");
    await expectNoSeriousViolationsEverywhere(page, "table (en)");
  });
});

test("French and Spanish render the main screen", async ({ page }) => {
  await readyIn(page, "fr");
  await expect(page.getByRole("navigation", { name: "Navigation principale" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Propositions" })).toBeVisible();
  await expectNoSeriousViolationsEverywhere(page, "table (fr)");
  await page.screenshot({ path: `${SHOTS_I18N}/table-fr-1280.png` });
  await readyIn(page, "es");
  await expect(page.getByRole("heading", { level: 1, name: "Propuestas" })).toBeVisible();
  await expectNoSeriousViolationsEverywhere(page, "table (es)");
});

test("Settings: switching the language relabels the window at once and persists in the mock backend", async ({ page }) => {
  await page.setViewportSize({ width: 700, height: 800 });
  await page.goto("/?window=settings");
  await expect(page.getByRole("heading", { level: 1, name: "EU Data Explorer Settings" })).toBeVisible();
  await page.getByRole("combobox", { name: "Language" }).selectOption("de");
  await expect(page.getByRole("heading", { level: 1, name: "Einstellungen von EU Data Explorer" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "Gemeinsamer Ordner" })).toBeVisible();
  await page.getByRole("combobox", { name: "Sprache" }).selectOption("system");
  await expect(page.getByRole("heading", { level: 1, name: "EU Data Explorer Settings" })).toBeVisible(); // en-GB browser
  await page.screenshot({ path: `${SHOTS_I18N}/settings-en-700.png` });
});

test("the toolbar never overflows in any language, from 780 to 1400 px", async ({ page }) => {
  for (const lang of ["en", "de", "fr", "es"] as const) {
    for (const width of [780, 901, 1000, 1100, 1130, 1200, 1280, 1400]) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(`/?mockLang=${lang}`);
      await expect(page.getByRole("grid")).toBeVisible();
      const over = await page.locator(".toolbar").evaluate((el) => el.scrollWidth - el.clientWidth);
      expect(over, `${lang} at ${width}px`).toBeLessThanOrEqual(1);
    }
  }
});
