import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App.svelte";
import { brussels, cellText, count } from "./lib/format";
import { applyLanguagePref } from "./lib/i18n/index.svelte";
import { editableNumber, parseNumberInput } from "./lib/number";
import { resetState, useMock } from "./test/util";

beforeEach(() => {
  resetState();
  history.replaceState(null, "", "/");
});

const rowsOf = () => screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"));

describe("language setting", () => {
  it("Settings: choosing Deutsch stores it, tells the shell and relabels the window at once", async () => {
    history.replaceState(null, "", "/?window=settings");
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    const language = await screen.findByRole("combobox", { name: "Language" });
    // System, English, Deutsch, Français, Español
    expect(within(language).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "System default",
      "English",
      "Deutsch",
      "Français",
      "Español",
    ]);
    await user.selectOptions(language, "de");
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "save_language")).toBe(true));
    expect(backend.calls.filter((c) => c.cmd === "save_language").at(-1)!.args).toEqual({ language: "de" });
    expect(await screen.findByRole("heading", { level: 1, name: "Einstellungen von EU Data Explorer" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Sprache" })).toHaveValue("de");
    expect(backend.calls.filter((c) => c.cmd === "set_ui_language").at(-1)!.args).toEqual({ language: "de" });
    // the own-language names do not change
    expect(screen.getByRole("option", { name: "Français" })).toBeInTheDocument();
  });

  it("the stored language applies when a window opens, and follows settings-changed from another window", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { language: "de" } });
    render(App);
    expect(await screen.findByRole("navigation", { name: "Hauptnavigation" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /^Anträge\s*, 30/ })).toBeInTheDocument();
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "set_ui_language")).toBe(true));
    expect(backend.calls.find((c) => c.cmd === "set_ui_language")!.args).toEqual({ language: "de" });
    await screen.findByRole("grid");
    await new Promise((r) => setTimeout(r, 20)); // listener registration
    backend.handler("save_language", { language: "fr" }); // the Settings window saved: event to all windows
    expect(await screen.findByRole("navigation", { name: "Navigation principale" })).toBeInTheDocument();
    expect(screen.getByRole("grid", { name: "Tableau des propositions" })).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("fr");
  });

  it("About follows the language too", async () => {
    history.replaceState(null, "", "/?window=about");
    useMock({ settings: { language: "es" } });
    render(App);
    expect(await screen.findByText("Versión 0.0.1")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Universität Heidelberg" })).toBeInTheDocument();
  });

  it("the table headers, the filter chips and the status line are in German; user-field labels are not", async () => {
    useMock({ proposals: 30, projects: 5, settings: { language: "de" } });
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    expect(screen.getByRole("columnheader", { name: /Akronym/ })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Filterübersicht" })).toBeInTheDocument();
    expect(screen.getAllByText("30 von 30 Zeilen").length).toBeGreaterThan(0);
    expect(screen.getByText(/OK: Snapshot 8/)).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Akronym, Titel, PI, ID suchen")).toBeInTheDocument();
  });

  it("exports carry the column headers of the app language, keyed by column; English stays the default", async () => {
    const backend = useMock({ proposals: 30, projects: 5, settings: { language: "de" } });
    const user = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    await user.click(screen.getByRole("button", { name: "Exportieren" }));
    const sheet = await screen.findByRole("dialog", { name: "Zeilen exportieren" });
    await user.click(within(sheet).getByRole("button", { name: "Exportieren …" }));
    await within(sheet).findByText(/gespeichert in/);
    const headers = backend.calls.filter((c) => c.cmd === "export_rows").at(-1)!.args.headers;
    expect(headers.acronym).toBe("Akronym");
    expect(headers.local_id).toBe("Lokale ID");
    expect(Object.keys(headers).some((k) => k.startsWith("field:"))).toBe(false);
  });
});

describe("locale formatting", () => {
  it("numbers, money and dates follow the app language", () => {
    applyLanguagePref("de");
    expect(count(1234567)).toBe("1.234.567");
    expect(cellText({ kind: "money" }, 1234.5)).toBe("1.234,50");
    expect(cellText({ kind: "day" }, "2026-03-09")).toBe("09.03.2026");
    expect(cellText({ kind: "date_ms" }, "2026-03-09 14:05")).toBe("09.03.2026, 14:05");
    expect(brussels("2026-03-15T10:00:00Z")).toBe("15. März 2026, 11:00");
    applyLanguagePref("fr");
    expect(cellText({ kind: "money" }, 1234.5)).toMatch(/^1 234,50$/);
    applyLanguagePref("en");
    expect(cellText({ kind: "money" }, 1234.5)).toBe("1,234.50");
    expect(cellText({ kind: "text" }, "Coordinator")).toBe("Coordinator"); // portal values are data
  });

  it("number input keeps its rule in every language: 1.234,56 and 1,234.56 are accepted, 1.234 is ambiguous", () => {
    for (const language of ["en", "de", "fr", "es"] as const) {
      applyLanguagePref(language);
      expect(parseNumberInput("1.234,56")).toEqual({ ok: true, text: "1234.56" });
      expect(parseNumberInput("1,234.56")).toEqual({ ok: true, text: "1234.56" });
      const ambiguous = parseNumberInput("1.234");
      expect(ambiguous.ok).toBe(false);
      if (!ambiguous.ok) expect(ambiguous.reason).toContain("1.234");
    }
    applyLanguagePref("de");
    const reason = (parseNumberInput("1.234") as { reason: string }).reason;
    expect(reason).toContain("kann 1234 oder 1.234 bedeuten");
  });

  it("what a number field shows parses back to the same number in every language (never to another one)", () => {
    for (const language of ["en", "de", "fr", "es"] as const) {
      applyLanguagePref(language);
      for (const stored of ["1234", "12345", "1234.5", "1234567.25", "0.5", "999", "0.123", "100000", "-7.5"]) {
        const shown = editableNumber(stored);
        const parsed = parseNumberInput(shown);
        // the shown text is either read as the same number or refused; "0.123" is refused by the B6 rule
        if (parsed.ok) expect(Number(parsed.text), `${language}: ${stored} shown as ${shown}`).toBe(Number(stored));
        else expect(shown, `${language}: ${stored}`).toMatch(/^0[.]123$/);
      }
      // the decimal mark is the language's own, and there is no grouping to be mistaken for a decimal comma
      expect(editableNumber("1234.5")).toBe(language === "en" ? "1234.5" : "1234,5");
    }
  });
});
