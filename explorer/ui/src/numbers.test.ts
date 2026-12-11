import { describe, expect, it } from "vitest";
import { keyFromLabel, KEY_PATTERN } from "./lib/fieldkey";
import { parseNumberInput, showNumber } from "./lib/number";

describe("number input", () => {
  const ok: [string, string][] = [
    ["", ""],
    ["   ", ""],
    ["1234", "1234"],
    ["1234.56", "1234.56"],
    ["1234,56", "1234.56"],
    ["1.234,56", "1234.56"],
    ["1,234.56", "1234.56"],
    ["1.234.567", "1234567"],
    ["1,234,567.5", "1234567.5"],
    ["1 234,5", "1234.5"],
    ["1 234,5", "1234.5"],
    ["1'234.5", "1234.5"],
    ["0,5", "0.5"],
    [",5", "0.5"],
    ["0.5", "0.5"],
    ["12,", "12"],
    [".5", "0.5"],
    ["12.5", "12.5"],
    ["1.2345", "1.2345"],
    ["1234.567", "1234.567"],
    ["-12,5", "-12.5"],
    ["+7", "7"],
    ["007", "7"],
    ["-0", "0"],
  ];
  for (const [input, want] of ok) {
    it(`"${input}" -> "${want}"`, () => {
      expect(parseNumberInput(input)).toEqual({ ok: true, text: want });
    });
  }
  const bad = ["abc", "1e5", "12,34,56", "1.2.3", "1,234.5.6", "1.234,5,6", "NaN", "1 2 3a", "1.23,456", "12.345,6.7", ","];
  for (const input of bad) {
    it(`"${input}" is refused`, () => {
      expect(parseNumberInput(input).ok).toBe(false);
    });
  }
  it("1.234 is ambiguous and the message offers both readings", () => {
    const r = parseNumberInput("1.234");
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.reason).toContain("1234");
    if (!r.ok) expect(r.reason).toContain("1,234");
    expect(parseNumberInput("123.456").ok).toBe(false);
    expect(parseNumberInput("1234.567").ok).toBe(true);
  });
  it("shows stored numbers in the locale", () => {
    expect(showNumber("1234.5", "de-DE")).toBe("1.234,5");
    expect(showNumber(null)).toBe("");
  });
});

describe("field keys", () => {
  it("derives a valid key from a label", () => {
    expect(keyFromLabel("Fördersumme (€)")).toBe("foerdersumme");
    expect(keyFromLabel("  Due date  ")).toBe("due_date");
    expect(keyFromLabel("2nd review")).toBe("f_2nd_review");
    expect(keyFromLabel("Café Straße")).toBe("cafe_strasse");
    expect(keyFromLabel("€€€")).toBe("");
    for (const l of ["Fördersumme (€)", "Due date", "2nd review", "x".repeat(100)]) {
      expect(KEY_PATTERN.test(keyFromLabel(l))).toBe(true);
    }
    expect(keyFromLabel("x".repeat(100))).toHaveLength(64);
  });
  it("pattern follows the contract", () => {
    expect(KEY_PATTERN.test("a")).toBe(true);
    expect(KEY_PATTERN.test("A")).toBe(false);
    expect(KEY_PATTERN.test("1a")).toBe(false);
    expect(KEY_PATTERN.test("a-b")).toBe(false);
    expect(KEY_PATTERN.test("a".repeat(65))).toBe(false);
  });
});
