import type { Cell, Column } from "./types";

const money = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const plain = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 });

/** Count with thousands separators in the user's locale. */
export function count(n: number | null | undefined): string {
  return n === null || n === undefined ? "–" : n.toLocaleString();
}

/** Display text of one cell (`null` = blank, shown by the caller). Numbers are right-aligned by CSS. */
export function cellText(column: Pick<Column, "kind">, cell: Cell): string | null {
  if (cell === null || cell === undefined) return null;
  if (typeof cell === "number") return column.kind === "money" ? money.format(cell) : plain.format(cell);
  return cell;
}

export function isNumeric(kind: Column["kind"]): boolean {
  return kind === "money" || kind === "int" || kind === "number";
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
    case "number":
    case "flag":
      return 6.5;
    case "enum":
      return 10;
    default:
      return 11;
  }
}

/** `2026-03-15T10:00:00Z` -> `15 Mar 2026, 11:00` in the display time zone (plan D11). */
export function brussels(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("en-GB", {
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
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "";
  const minutes = Math.max(0, Math.round((now - t) / 60000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}
