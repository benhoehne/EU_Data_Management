// The dictionaries: every locale has exactly the keys of English, with the same placeholders, and
// the plural branches its language needs. A missing or extra key, or a changed placeholder, fails here.
import { beforeEach, describe, expect, it } from "vitest";
import {
  applyLanguagePref,
  columnLabel,
  DICTIONARIES,
  i18n,
  LOCALES,
  msg,
  resolveLocale,
  statusText,
  t,
  tOptional,
  type Locale,
} from "./lib/i18n/index.svelte";
import { formatMessage, placeholders, pluralCategories } from "./lib/i18n/message";

beforeEach(() => applyLanguagePref("en"));

const others = LOCALES.filter((l) => l !== "en");
const keys = (l: Locale) => Object.keys(DICTIONARIES[l]).sort();
const sorted = (set: Set<string>) => [...set].sort();

describe("dictionaries", () => {
  for (const locale of others) {
    it(`${locale} has exactly the keys of en`, () => {
      const en = new Set(keys("en"));
      const mine = new Set(keys(locale));
      expect([...en].filter((k) => !mine.has(k)), `missing in ${locale}`).toEqual([]);
      expect([...mine].filter((k) => !en.has(k)), `extra in ${locale}`).toEqual([]);
    });

    it(`${locale} uses the same placeholders as en in every message`, () => {
      const bad: string[] = [];
      for (const key of keys("en")) {
        const want = sorted(placeholders((DICTIONARIES.en as Record<string, string>)[key]));
        const got = sorted(placeholders((DICTIONARIES[locale] as Record<string, string>)[key]));
        if (want.join() !== got.join()) bad.push(`${key}: en {${want}} vs ${locale} {${got}}`);
      }
      expect(bad).toEqual([]);
    });
  }

  for (const locale of LOCALES) {
    it(`${locale}: no empty text, plural branches exist for the language, `, () => {
      const allowed = new Set([...new Intl.PluralRules(locale).resolvedOptions().pluralCategories, "other"]);
      const bad: string[] = [];
      for (const [key, message] of Object.entries(DICTIONARIES[locale])) {
        if (!message.trim()) bad.push(`${key}: empty`);
        for (const categories of pluralCategories(message)) {
          for (const c of categories) if (!c.startsWith("=") && !allowed.has(c)) bad.push(`${key}: plural category ${c} does not exist in ${locale}`);
          if (!categories.has("other")) bad.push(`${key}: plural without other`);
        }
      }
      expect(bad).toEqual([]);
    });

    it(`${locale}: every message formats without a left-over placeholder`, () => {
      const bad: string[] = [];
      for (const [key, message] of Object.entries(DICTIONARIES[locale])) {
        const params = Object.fromEntries([...placeholders(message)].map((n) => [n, 2]));
        const out = formatMessage(message, params, locale);
        if (/[{}]/.test(out)) bad.push(`${key}: ${out}`);
      }
      expect(bad).toEqual([]);
    });
  }

  it("only the core column keys are translated, one entry per key, in every language", () => {
    const columns = keys("en").filter((k) => k.startsWith("col."));
    expect(columns.length).toBeGreaterThan(30);
    for (const locale of others) {
      // a translation that equals the English text is allowed (Status, Phase), an empty one is not
      for (const k of columns) expect((DICTIONARIES[locale] as Record<string, string>)[k].trim(), `${locale} ${k}`).not.toBe("");
    }
  });
});

describe("message format", () => {
  it("fills placeholders and picks the plural branch of the locale", () => {
    expect(formatMessage("Hello {name}", { name: "Ada" }, "en")).toBe("Hello Ada");
    const m = "{n, plural, =0 {nothing} one {# row} other {# rows}}";
    expect(formatMessage(m, { n: 0 }, "en")).toBe("nothing");
    expect(formatMessage(m, { n: 1 }, "en")).toBe("1 row");
    expect(formatMessage(m, { n: 1234 }, "en")).toBe("1,234 rows");
    expect(formatMessage(m, { n: 1234 }, "de")).toBe("1.234 rows");
    // French treats 0 and 1 as "one"
    expect(formatMessage("{n, plural, one {# ligne} other {# lignes}}", { n: 0 }, "fr")).toBe("0 ligne");
  });

  it("allows placeholders inside plural branches and reports them", () => {
    const m = "{n, plural, one {{who} has # row} other {{who} have # rows}}";
    expect(formatMessage(m, { n: 2, who: "They" }, "en")).toBe("They have 2 rows");
    expect(sorted(placeholders(m))).toEqual(["n", "who"]);
  });

  it("refuses a plural without other and unbalanced braces", () => {
    expect(() => placeholders("{n, plural, one {x}}")).toThrow();
    expect(() => placeholders("{n")).toThrow();
  });
});

describe("language and locale", () => {
  it("resolves system to de/fr/es when the OS language is one of them, else English", () => {
    expect(resolveLocale("system", ["de-AT", "en"])).toBe("de");
    expect(resolveLocale("system", ["fr"])).toBe("fr");
    expect(resolveLocale("system", ["es-MX"])).toBe("es");
    expect(resolveLocale("system", ["en-GB", "de"])).toBe("en"); // the first language decides
    expect(resolveLocale("system", ["pt-BR"])).toBe("en");
    expect(resolveLocale("system", [])).toBe("en");
    expect(resolveLocale("fr", ["de"])).toBe("fr"); // an explicit choice wins
    expect(resolveLocale("klingon", ["de"])).toBe("de"); // not one of ours: treated like system
  });

  it("t follows the current locale and falls back to nothing silently", () => {
    expect(t("nav.proposals")).toBe("Proposals");
    applyLanguagePref("de");
    expect(i18n.locale).toBe("de");
    expect(document.documentElement.lang).toBe("de");
    expect(t("nav.proposals")).toBe("Anträge");
    expect(t("summary.rows", { shown: "3", total: 1 })).toBe("3 von 1 Zeile");
    applyLanguagePref("system"); // jsdom: en-US
    expect(i18n.locale).toBe("en");
    expect(tOptional("col.no_such_column")).toBeNull();
  });

  it("columns are translated by key; unknown keys and user fields keep the core label", () => {
    applyLanguagePref("de");
    expect(columnLabel("acronym", "Acronym")).toBe("Akronym");
    expect(columnLabel("brand_new_core_column", "Brand new")).toBe("Brand new");
    expect(columnLabel("field:pi", "PI")).toBe("PI");
    // a user field called "title" must not be taken for the core column
    expect(columnLabel("field:title", "Title (mine)")).toBe("Title (mine)");
  });

  it("a status made with msg is translated again when the language changes", () => {
    const status = msg("ok", "snapshot.verified");
    expect(statusText(status)).toMatch(/^signature and checksum verified/);
    applyLanguagePref("fr");
    expect(statusText(status)).toMatch(/^signature et somme de contrôle/);
    expect(statusText({ kind: "error", text: "backend text" })).toBe("backend text");
  });
});
