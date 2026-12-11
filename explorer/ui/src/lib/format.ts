import { intlTag, t } from "./i18n/index.svelte";
import type { Cell, Column } from "./types";

// Numbers, money and dates follow the app language (`intlTag`), not the OS locale. The formatters
// are cached per tag; reading `intlTag()` makes a calling `$derived`/template follow a language switch.
const cache = new Map<string, Intl.NumberFormat | Intl.DateTimeFormat>();
function numberFormat(tag: string, key: string, options: Intl.NumberFormatOptions): Intl.NumberFormat {
  const id = `n|${tag}|${key}`;
  let f = cache.get(id) as Intl.NumberFormat | undefined;
  if (!f) cache.set(id, (f = new Intl.NumberFormat(tag, options)));
  return f;
}
function dateFormat(tag: string, key: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const id = `d|${tag}|${key}`;
  let f = cache.get(id) as Intl.DateTimeFormat | undefined;
  if (!f) cache.set(id, (f = new Intl.DateTimeFormat(tag, options)));
  return f;
}

/** Count with thousands separators in the app language. */
export function count(n: number | null | undefined): string {
  return n === null || n === undefined ? "–" : numberFormat(intlTag(), "count", {}).format(n);
}

/** Money (two decimals) in the app language. */
export function money(n: number): string {
  return numberFormat(intlTag(), "money", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n);
}

/** `2026-03-15` or `2026-03-15 11:00` (the core's display form, already in Europe/Brussels) in the app language. */
function localDate(text: string, withTime: boolean): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?/.exec(text);
  if (!m) return text;
  // the fields are calendar fields, not an instant: format them as UTC so no zone shifts them
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] ?? 0), +(m[5] ?? 0)));
  if (Number.isNaN(d.getTime())) return text;
  const time = withTime && m[4] !== undefined;
  return dateFormat(intlTag(), time ? "dt" : "d", {
    timeZone: "UTC",
    dateStyle: "medium",
    ...(time ? { timeStyle: "short" } : {}),
  }).format(d);
}

/** Display text of one cell (`null` = blank, shown by the caller). Numbers are right-aligned by CSS. */
export function cellText(column: Pick<Column, "kind">, cell: Cell): string | null {
  if (cell === null || cell === undefined) return null;
  if (typeof cell === "number") {
    // a year is 2024 in every language, never 2.024 or 2,024
    if (column.kind === "year") return String(cell);
    return column.kind === "money" ? money(cell) : numberFormat(intlTag(), "plain", { maximumFractionDigits: 6 }).format(cell);
  }
  if (column.kind === "date_ms" || column.kind === "date_iso") return localDate(cell, true);
  if (column.kind === "day") return localDate(cell, false);
  return cell;
}

export function isNumeric(kind: Column["kind"]): boolean {
  return kind === "money" || kind === "int" || kind === "year" || kind === "number";
}

/** Column width in rem by kind (columns are not resizable in B5). */
export function columnWidth(column: Pick<Column, "key" | "kind">): number {
  if (column.key === "title") return 17;
  if (column.key === "acronym") return 9;
  if (column.key === "source_number") return 7.5;
  switch (column.kind) {
    case "money":
      return 9.5;
    case "date_ms":
    case "date_iso":
    case "day":
      return 8.5;
    case "int":
    case "year":
    case "number":
    case "flag":
      return 6.5;
    case "enum":
      return 10;
    default:
      return 11;
  }
}

/** `2026-03-15T10:00:00Z` -> `15 Mar 2026, 11:00` in the display time zone (plan D11), in the app language. */
export function brussels(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return dateFormat(intlTag(), "brussels", {
    timeZone: "Europe/Brussels",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(d);
}

export function ago(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "";
  const time = new Date(iso).getTime();
  if (Number.isNaN(time)) return "";
  const minutes = Math.max(0, Math.round((now - time) / 60000));
  if (minutes < 1) return t("time.justNow");
  if (minutes < 60) return t("time.minutesAgo", { n: minutes });
  const hours = Math.round(minutes / 60);
  if (hours < 48) return t("time.hoursAgo", { n: hours });
  return t("time.daysAgo", { n: Math.round(hours / 24) });
}
