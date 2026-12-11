// G-D2 fixes (design/reviews/G-D2/report.md, "Re-review"): breakpoints in rem, the modal inspector sheet, the grid
// focus ring, list-only toolbar controls, the empty message, headings, and the axe matrix (en/de, light/dark,
// 1280/920/700 px, 200 % text). Screenshots for the review come from gd2-review.spec.ts (opt-in).
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousViolations, modifier, ready } from "./helpers";

// many axe scans per test: the Windows CI runner is slow
test.describe.configure({ timeout: 180_000 });

const inView = async (page: Page, name: RegExp) => {
  const box = await page.getByRole("button", { name }).first().boundingBox();
  const vp = page.viewportSize()!;
  expect(box, `${name} has a box`).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.y).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(vp.width + 0.5);
  expect(box!.y + box!.height).toBeLessThanOrEqual(vp.height + 0.5);
};

test.describe("A1 default window 920 x 700", () => {
  test.use({ viewport: { width: 920, height: 700 } });
  test("a selected row opens the inspector as a sheet and Send/Export stay reachable", async ({ page }) => {
    await ready(page);
    await page.getByRole("row").nth(3).click();
    const inspector = page.getByRole("dialog", { name: "Inspector" });
    await expect(inspector).toBeVisible();
    await page.waitForTimeout(350);
    // content behind the sheet is not squeezed: the toolbar is as wide as the window minus the sidebar
    const toolbar = await page.locator(".toolbar").boundingBox();
    expect(toolbar!.width).toBeGreaterThan(920 - 14 * 16 - 2);
    await page.getByLabel("Close inspector").click();
    await inView(page, /^Send/);
    await inView(page, /^Export/);
  });
});

test.describe("A1 docked at 1280 px, sheet below 1100 px", () => {
  test("1280 px docks the inspector, 1000 px makes it a modal dialog", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await ready(page);
    await page.getByRole("row").nth(3).click();
    await expect(page.getByRole("complementary", { name: "Inspector" })).toBeVisible();
    await expect(page.getByRole("dialog", { name: "Inspector" })).toHaveCount(0);
    await page.setViewportSize({ width: 1100, height: 800 });
    await expect(page.getByRole("dialog", { name: "Inspector" })).toBeVisible();
    await page.setViewportSize({ width: 1101, height: 800 });
    await expect(page.getByRole("complementary", { name: "Inspector" })).toBeVisible();
  });
});

test.describe("A3 modal inspector sheet", () => {
  test.use({ viewport: { width: 900, height: 700 } });
  test("inert background, focus in the sheet, Tab wraps, Escape closes and focus returns to the table", async ({ page }) => {
    await ready(page);
    await page.getByRole("row").nth(3).click();
    const inspector = page.getByRole("dialog", { name: "Inspector" });
    await expect(inspector).toBeVisible();
    await expect(page.locator(".content")).toHaveAttribute("inert", "");
    await expect(page.locator(".sidebar")).toHaveAttribute("inert", "");
    await expect(page.locator(".scrim")).toBeVisible();
    expect(await inspector.evaluate((el) => el.contains(document.activeElement))).toBe(true);
    for (let i = 0; i < 60; i++) {
      await page.keyboard.press("Tab");
      expect(await inspector.evaluate((el) => el.contains(document.activeElement)), `Tab stop ${i}`).toBe(true);
    }
    await page.keyboard.press("Escape");
    await expect(inspector).toHaveCount(0);
    await expect(page.locator(".content")).not.toHaveAttribute("inert", "");
    await expect(page.getByRole("grid")).toBeFocused();
    // the scrim closes it too
    await page.getByRole("row").nth(4).click();
    await expect(page.getByRole("dialog", { name: "Inspector" })).toBeVisible();
    await page.mouse.click(30, 400);
    await expect(page.getByRole("dialog", { name: "Inspector" })).toHaveCount(0);
  });
});

test.describe("A4 focus, selection and ticks are distinct", () => {
  for (const scheme of ["light", "dark"] as const) {
    test(`the focus ring sits on the active row, not on every unfilled row (${scheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.setViewportSize({ width: 1280, height: 800 });
      await ready(page);
      await page.getByRole("row").nth(3).click();
      await page.getByRole("grid").focus();
      await page.keyboard.press("Space");
      await page.keyboard.press("Shift+ArrowDown");
      const state = await page.evaluate(() => {
        const grid = document.querySelector(".grid-scroll") as HTMLElement;
        const out = (el: Element) => {
          const cs = getComputedStyle(el);
          return { outline: cs.outlineStyle, width: cs.outlineWidth, bg: cs.backgroundColor };
        };
        const selected = document.querySelector(".grid-row.selected")!;
        const plain = [...document.querySelectorAll(".grid-body .grid-row:not(.selected):not(.marked)")][0];
        return { grid: out(grid), selected: out(selected), plain: out(plain), marked: document.querySelectorAll(".grid-row.marked").length };
      });
      expect(state.grid.outline).toBe("none");
      expect(state.selected.outline).toBe("solid");
      expect(state.selected.width).toBe("3px");
      expect(state.plain.outline).toBe("none");
      expect(state.marked).toBeGreaterThan(0);
    });
  }
});

test.describe("C1 Select All", () => {
  test("Ctrl/Cmd+A in the table ticks all rows of the filter", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await ready(page);
    await page.getByRole("row").nth(3).click();
    await page.getByRole("grid").focus();
    await page.keyboard.press(`${await modifier(page)}+a`);
    await expect.poll(() => page.locator(".grid-row.marked").count()).toBeGreaterThan(10);
  });
});

test.describe("C2 list-only controls", () => {
  test("Matches and Conflicts show no disabled list controls; Send stays", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await ready(page);
    for (const view of [/^Match suggestions/, /^Conflicts/]) {
      await page.getByRole("button", { name: view }).click();
      await expect(page.getByRole("button", { name: /^Send/ })).toBeVisible();
      await expect(page.getByRole("searchbox")).toHaveCount(0);
      await expect(page.getByRole("button", { name: /^(Filters|Columns|Export)/ })).toHaveCount(0);
      await expect(page.locator(".toolbar button")).toHaveCount(1); // Send only
      // one h1 (the view title) and no second heading with the same text
      const title = (await page.getByRole("heading", { level: 1 }).textContent())!.trim();
      await expect(page.getByRole("heading", { name: title })).toHaveCount(1);
    }
  });
});

test.describe("C3 settings buttons", () => {
  test("no more than one primary button, and none without an update offer", async ({ page }) => {
    await page.setViewportSize({ width: 640, height: 900 });
    await page.goto("/?window=settings");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator("button.primary")).toHaveCount(0);
  });
});

test.describe("K1 empty filter result", () => {
  test("the message is directly under the table header, centred, with a way back", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await ready(page);
    await page.getByRole("searchbox").fill("zzzzqq");
    const msg = page.locator(".empty");
    await expect(msg).toBeVisible();
    const head = await page.locator(".grid-head").boundingBox();
    const box = await msg.boundingBox();
    expect(box!.y - (head!.y + head!.height)).toBeLessThan(40);
    const content = await page.locator(".content").boundingBox();
    expect(Math.abs(box!.x + box!.width / 2 - (content!.x + content!.width / 2))).toBeLessThan(4);
    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(page.getByRole("row").nth(2)).toBeVisible();
  });
});

test.describe("A2 text at 200 %", () => {
  for (const width of [1280, 700]) {
    test(`Send and Export reachable at ${width} px, content not crushed`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 });
      await ready(page);
      await page.addStyleTag({ content: "html{font-size:32px}" });
      await page.waitForTimeout(300);
      await inView(page, /^Send/);
      await inView(page, /^Export/);
      const content = await page.locator(".content").boundingBox();
      // sidebar is icon-only at 200 % (47.5 rem = 1520 px) and the inspector is not docked (68.75 rem)
      expect(content!.width).toBeGreaterThan(width * 0.8);
      await page.getByRole("row").nth(3).click();
      await expect(page.getByRole("dialog", { name: "Inspector" })).toBeVisible();
    });
  }
});

// ---- axe matrix ----
for (const lang of ["en", "de"] as const) {
  for (const scheme of ["light", "dark"] as const) {
    test(`axe ${lang} ${scheme}: 1280, 920, 700, 200 % text, inspector open and closed`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.setViewportSize({ width: 1280, height: 800 });
      await page.clock.setFixedTime(new Date("2026-12-11T12:00:00Z"));
      await page.goto(lang === "en" ? "/" : `/?mockLang=${lang}`);
      await expect(page.getByRole("row").nth(2)).toBeVisible();
      await page.waitForTimeout(400);
      const sizes: [number, number][] = [[1280, 800], [920, 700], [700, 800]];
      for (const open of [false, true]) {
        if (open) await page.getByRole("row").nth(3).click();
        for (const [w, h] of sizes) {
          await page.setViewportSize({ width: w, height: h });
          await page.waitForTimeout(450);
          await expectNoSeriousViolations(page, `${lang} ${scheme} ${w}px inspector=${open}`);
        }
        await page.addStyleTag({ content: "html{font-size:32px}" });
        for (const [w, h] of [[1280, 800], [700, 800]] as [number, number][]) {
          await page.setViewportSize({ width: w, height: h });
          await page.waitForTimeout(450);
          await expectNoSeriousViolations(page, `${lang} ${scheme} ${w}px 200% inspector=${open}`);
        }
        await page.evaluate(() => document.head.querySelector("style:last-of-type")?.remove());
      }
    });
  }
}

test("axe on Matches, Conflicts and the empty result at 920 and 700 px, light and dark", async ({ page }) => {
  await page.setViewportSize({ width: 920, height: 700 });
  await ready(page);
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.waitForTimeout(400);
    for (const width of [920, 700]) {
      await page.setViewportSize({ width, height: 700 });
      for (const view of [/^Match suggestions/, /^Conflicts/]) {
        await page.getByRole("button", { name: view }).click();
        await expectNoSeriousViolations(page, `${view} ${scheme} ${width}`);
      }
      await page.getByRole("button", { name: /^Proposals/ }).click();
      await page.getByRole("searchbox").fill("zzzzqq");
      await expect(page.locator(".empty")).toBeVisible();
      await expectNoSeriousViolations(page, `empty ${scheme} ${width}`);
      await page.getByRole("button", { name: "Clear filters" }).click();
    }
  }
});
