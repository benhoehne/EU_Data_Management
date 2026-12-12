// New default columns reach users who already saved their own column choice (B13 contact, B14 Team).
import { beforeEach, describe, expect, it } from "vitest";
import { withNewDefaults } from "./lib/browse.svelte";
import type { Column } from "./lib/types";

function col(key: string, isDefault: boolean): Column {
  return { key, label: key, kind: "text", filter: "contains", default: isDefault } as Column;
}

const proposals: Column[] = [
  col("acronym", true),
  col("title", true),
  col("status", true),
  col("contact_email", true),
  col("contact_name", true),
  col("contact_role", true),
  col("assigned_team", true),
  col("topic", false),
];

describe("withNewDefaults", () => {
  beforeEach(() => localStorage.clear());

  it("adds the contact columns to a choice saved before they existed", () => {
    const next = withNewDefaults("proposals", ["acronym", "title", "topic"], proposals);
    expect(next).toEqual([
      "acronym",
      "title",
      "topic",
      "contact_email",
      "contact_name",
      "contact_role",
      "assigned_team",
    ]);
    expect(JSON.parse(localStorage.getItem("columns:proposals") ?? "[]")).toEqual(next);
  });

  it("does not bring back an old default column the user hid (status)", () => {
    const next = withNewDefaults("proposals", ["acronym", "title"], proposals);
    expect(next).not.toContain("status");
  });

  it("does not re-add Team if 0.0.8 already added it once and the user hid it", () => {
    localStorage.setItem("columns:proposals:team-added", "1");
    const next = withNewDefaults("proposals", ["acronym"], proposals);
    expect(next).toContain("contact_email");
    expect(next).not.toContain("assigned_team");
  });

  it("adds each new default only once: a later hide is kept", () => {
    withNewDefaults("proposals", ["acronym"], proposals);
    const hidden = ["acronym", "contact_name", "contact_role", "assigned_team"];
    expect(withNewDefaults("proposals", hidden, proposals)).toEqual(hidden);
  });

  it("adds a default column introduced in a later version", () => {
    withNewDefaults("proposals", ["acronym"], proposals);
    const later = [...proposals, col("future_column", true)];
    expect(withNewDefaults("proposals", ["acronym"], later)).toEqual(["acronym", "future_column"]);
  });

  it("leaves users without a saved choice alone (they get the defaults anyway)", () => {
    expect(withNewDefaults("proposals", null, proposals)).toBeNull();
    expect(localStorage.getItem("columns:proposals")).toBeNull();
  });
});
