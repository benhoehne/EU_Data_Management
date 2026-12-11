// G-D2 design review: fresh screenshots (light/dark, text scaling, forced colours, keyboard focus, FR/ES)
// plus a few measured checks. Opt-in (G_D2_SHOTS=1) so the normal suite does not rewrite the images.
// Output: explorer/design/reviews/G-D2/after/ (the first review shots are in G-D2/).
import { expect, test, type Page } from "@playwright/test";
import { openInspector, ready } from "./helpers";

const OUT = "../design/reviews/G-D2/after";
test.skip(!process.env.G_D2_SHOTS, "set G_D2_SHOTS=1 to write the G-D2 review screenshots");

async function shot(page: Page, name: string) {
  await page.waitForTimeout(350);
  await page.screenshot({ path: `${OUT}/${name}.png` });
}

for (const scheme of ["light", "dark"] as const) {
  test.describe(scheme, () => {
    test.use({ colorScheme: scheme, viewport: { width: 1280, height: 800 } });

    test("selected + hover + inspector + marks", async ({ page }) => {
      await ready(page);
      await page.getByRole("row").nth(3).click();
      await page.getByRole("row").nth(6).hover();
      await page.waitForTimeout(400);
      await shot(page, `table-selected-hover-${scheme}`);
      // bulk marks
      await page.getByRole("grid").focus();
      await page.keyboard.press("Space");
      await page.keyboard.press("Shift+ArrowDown");
      await shot(page, `table-marked-${scheme}`);
    });

    test("editing, pending and filters", async ({ page }) => {
      await ready(page);
      await openInspector(page);
      await page.getByLabel("PI", { exact: true }).fill("Zora Neu");
      await page.keyboard.press("Enter");
      await shot(page, `inspector-pending-${scheme}`);
      await page.getByRole("button", { name: /Filters/ }).click();
      await page.locator("details.facet").first().locator("summary").click();
      await shot(page, `filters-${scheme}`);
    });

    test("views", async ({ page }) => {
      await ready(page);
      await page.getByRole("button", { name: /^Conflicts/ }).click();
      await shot(page, `conflicts-empty-${scheme}`);
      await page.getByRole("button", { name: /^Match suggestions/ }).click();
      await shot(page, `matches-${scheme}`);
      await page.getByRole("button", { name: /^Proposals/ }).click();
      await page.getByRole("searchbox").fill("zzzzqq");
      await page.waitForTimeout(600);
      await shot(page, `empty-filtered-${scheme}`);
    });

    test("settings", async ({ page }) => {
      await page.setViewportSize({ width: 640, height: 900 });
      await page.goto("/?window=settings");
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await shot(page, `settings-${scheme}`);
    });
  });
}

test.describe("text scale 200 %", () => {
  test.use({ viewport: { width: 1280, height: 800 } });
  test("main window and sheet", async ({ page }) => {
    await ready(page);
    await page.addStyleTag({ content: "html{font-size:32px}" });
    await page.getByRole("row").nth(3).click();
    await shot(page, "scale200-table");
    await page.getByRole("button", { name: "Close inspector" }).click();
    await page.getByRole("button", { name: "Export" }).click();
    await shot(page, "scale200-export");
  });
  test("narrow 700 px at 200 %", async ({ page }) => {
    await page.setViewportSize({ width: 700, height: 800 });
    await ready(page);
    await page.addStyleTag({ content: "html{font-size:32px}" });
    await shot(page, "scale200-narrow");
  });
});

test.describe("forced colours (Windows high contrast)", () => {
  test.use({ viewport: { width: 1280, height: 800 }, forcedColors: "active" });
  test("selection visible?", async ({ page }) => {
    await ready(page);
    await page.getByRole("row").nth(3).click();
    await shot(page, "forced-colors-table");
  });
});

test.describe("keyboard focus", () => {
  test.use({ viewport: { width: 1280, height: 800 } });
  test("tab order screenshots and sequence", async ({ page }) => {
    await ready(page);
    const seq: string[] = [];
    for (let i = 0; i < 14; i++) {
      await page.keyboard.press("Tab");
      seq.push(await page.evaluate(() => {
        const e = document.activeElement as HTMLElement;
        const cs = getComputedStyle(e);
        return `${e.tagName.toLowerCase()}|${e.getAttribute("aria-label") ?? e.textContent?.trim().slice(0, 24) ?? ""}|outline:${cs.outlineStyle} ${cs.outlineWidth}`;
      }));
      if (i === 3 || i === 9) await shot(page, `focus-${i}`);
    }
    console.log("TAB SEQUENCE\n" + seq.join("\n"));
  });
});

test.describe("languages", () => {
  for (const lang of ["de", "fr", "es"] as const) {
    test(`${lang} 1280 + 700 inspector`, async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 800 });
      await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
      await page.goto(`/?mockLang=${lang}`);
      await expect(page.getByRole("row").nth(2)).toBeVisible();
      await page.getByRole("row").nth(3).click();
      await shot(page, `${lang}-1280-inspector`);
      await page.setViewportSize({ width: 700, height: 800 });
      await shot(page, `${lang}-700`);
    });
  }
});

test.describe("hit targets", () => {
  test.use({ viewport: { width: 1280, height: 800 } });
  test("interactive elements under 24 x 24 px", async ({ page }) => {
    await ready(page);
    await page.getByRole("row").nth(3).click();
    await page.getByRole("button", { name: /Filters/ }).click();
    await page.locator("details.facet").first().locator("summary").click();
    await page.waitForTimeout(400);
    const small = await page.evaluate(() => {
      const out: string[] = [];
      for (const el of document.querySelectorAll<HTMLElement>("button, a, input, select, summary, [role=checkbox], [role=row] ")) {
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0 || el.closest("[inert]")) continue;
        if (r.width < 24 || r.height < 24) out.push(`${el.tagName.toLowerCase()}.${el.className} "${(el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 30)}" ${Math.round(r.width)}x${Math.round(r.height)}`);
      }
      return out;
    });
    console.log("SMALL TARGETS\n" + small.join("\n"));
  });
});

test.describe("default window 920 px", () => {
  test.use({ viewport: { width: 920, height: 700 } });
  test("inspector open at the default size", async ({ page }) => {
    await ready(page);
    await page.getByRole("row").nth(3).click();
    await shot(page, "default-920-inspector");
    console.log("TOOLBAR OVERFLOW", await page.evaluate(() => { const t = document.querySelector(".toolbar") as HTMLElement; const a = document.querySelector(".toolbar .actions") as HTMLElement; return `${t.scrollWidth}>${t.clientWidth}; actions right ${Math.round(a.getBoundingClientRect().right)} toolbar right ${Math.round(t.getBoundingClientRect().right)}`; }));
  });
});
