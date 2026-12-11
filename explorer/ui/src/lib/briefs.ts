import type { MatchKind, RecordBrief } from "./types";

export function briefName(b: RecordBrief | null | undefined): string {
  return b?.acronym || b?.source_number || b?.id || "(unknown record)";
}

export const KIND_LABEL: Record<MatchKind, string> = {
  same_proposal: "Same proposal",
  duplicate: "Duplicate",
  resubmission: "Resubmission",
  proposal_project: "Proposal and project",
};

export const KIND_EFFECT: Record<MatchKind, string> = {
  same_proposal: "Merge into one record",
  duplicate: "Merge into one record",
  resubmission: "Link as resubmission",
  proposal_project: "Link proposal and project",
};

export const MERGING: MatchKind[] = ["same_proposal", "duplicate"];

export function humanSignal(name: string, value: unknown): string {
  const words = name.replace(/_/g, " ");
  if (typeof value === "boolean") return `${words}: ${value ? "yes" : "no"}`;
  if (typeof value === "number") return `${words}: ${Number.isInteger(value) ? value : value.toFixed(2)}`;
  return `${words}: ${String(value)}`;
}
