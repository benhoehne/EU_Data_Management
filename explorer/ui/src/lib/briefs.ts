import { intlTag, t, tOptional } from "./i18n/index.svelte";
import type { MatchKind, RecordBrief } from "./types";

export function briefName(b: RecordBrief | null | undefined): string {
  return b?.acronym || b?.source_number || b?.id || t("common.unknownRecord");
}

export const kindLabel = (kind: MatchKind): string => t(`kind.${kind}`);
export const kindEffect = (kind: MatchKind): string => t(`effect.${kind}`);

export const MERGING: MatchKind[] = ["same_proposal", "duplicate"];

/** A matching signal as words: known names are translated, others are shown with underscores as spaces. */
export function humanSignal(name: string, value: unknown): string {
  const words = tOptional(`signal.${name}`) ?? name.replace(/_/g, " ");
  const text =
    typeof value === "boolean"
      ? t(value ? "signal.yes" : "signal.no")
      : typeof value === "number"
        ? new Intl.NumberFormat(intlTag(), { maximumFractionDigits: 2 }).format(value)
        : String(value);
  return t("signal.value", { name: words, value: text });
}
