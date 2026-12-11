// Teams (B9, plan D18): pure helpers that group fields and columns. Teams organise fields; there are
// no logins, so the app can only help (the core refuses an edit of a non-member, the operator's
// ingest repeats the check). Kept free of state so Vitest can test the grouping on its own.
import type { Column, EditField, Team, TeamView } from "./types";

export interface TeamGroup<T> {
  team_key: string;
  label: string;
  items: T[];
}

export interface FieldGroups {
  /** One section per team the user is in (own teams first, in the order of `mine`). */
  mine: TeamGroup<EditField>[];
  /** Global fields (PI first, then in the given order). */
  shared: EditField[];
  /** One section per other team. */
  others: TeamGroup<EditField>[];
}

/** The team field is the user's own: a member (teams list) or the core says "editable". */
function isMine(field: EditField, mineKeys: string[]): boolean {
  const key = field.field.team_key;
  return !!key && (mineKeys.includes(key) || field.editable_by_me === true);
}

/** The inspector's order: my team(s), shared fields, other teams. */
export function groupFields(fields: EditField[], mineKeys: string[], teams: Team[] = []): FieldGroups {
  const labelOf = (f: EditField) =>
    f.team_label ?? teams.find((t) => t.key === f.field.team_key)?.label ?? f.field.team_key ?? "";
  const mine = new Map<string, TeamGroup<EditField>>();
  const others = new Map<string, TeamGroup<EditField>>();
  const shared: EditField[] = [];
  for (const f of fields) {
    const key = f.field.team_key;
    if (!key) {
      shared.push(f);
      continue;
    }
    const into = isMine(f, mineKeys) ? mine : others;
    const group = into.get(key) ?? { team_key: key, label: labelOf(f), items: [] };
    group.items.push(f);
    into.set(key, group);
  }
  const byOrder = (a: TeamGroup<unknown>, b: TeamGroup<unknown>) =>
    mineKeys.indexOf(a.team_key) - mineKeys.indexOf(b.team_key) || a.label.localeCompare(b.label);
  return {
    mine: [...mine.values()].sort(byOrder),
    shared,
    others: [...others.values()].sort((a, b) => a.label.localeCompare(b.label)),
  };
}

/** The user-field columns of a team that is not the user's. */
export function isOtherTeamColumn(column: Column, mineKeys: string[]): boolean {
  return !!column.team_key && !mineKeys.includes(column.team_key);
}

/** Columns the chooser and the table may show: other teams' columns only while "show other teams" is on. */
export function listedColumns(columns: Column[], mineKeys: string[], showOthers: boolean): Column[] {
  return columns.filter((c) => showOthers || !isOtherTeamColumn(c, mineKeys));
}

export interface ColumnGroups {
  general: Column[];
  mine: TeamGroup<Column>[];
  others: TeamGroup<Column>[];
}

/** The column chooser: columns without a team, then my teams', then (if listed) other teams'. */
export function groupColumns(columns: Column[], mineKeys: string[], teams: Team[]): ColumnGroups {
  const label = (key: string) => teams.find((t) => t.key === key)?.label ?? key;
  const general: Column[] = [];
  const groups = new Map<string, TeamGroup<Column>>();
  for (const c of columns) {
    if (!c.team_key) {
      general.push(c);
      continue;
    }
    const group = groups.get(c.team_key) ?? { team_key: c.team_key, label: label(c.team_key), items: [] };
    group.items.push(c);
    groups.set(c.team_key, group);
  }
  const all = [...groups.values()];
  return {
    general,
    mine: all.filter((g) => mineKeys.includes(g.team_key)).sort((a, b) => mineKeys.indexOf(a.team_key) - mineKeys.indexOf(b.team_key)),
    others: all.filter((g) => !mineKeys.includes(g.team_key)).sort((a, b) => a.label.localeCompare(b.label)),
  };
}

/** The add-field sheet's default: the user's team if there is exactly one, else shared (`null`). */
export function defaultFieldTeam(mine: Team[]): string | null {
  return mine.length === 1 ? mine[0].key : null;
}

/** Teams a user's name belongs to, for the Settings identity picker (all teams of a member name). */
export function teamsOfName(teams: TeamView[], name: string): TeamView[] {
  const wanted = nameKey(name);
  return teams.filter((t) => t.members.some((m) => nameKey(m) === wanted));
}

/** Twin of `explorer_core::teams::user_key` (sanitised, ASCII lower case) so the picker agrees with the core. */
export function nameKey(name: string): string {
  const cleaned = name.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 40).replace(/^_+|_+$/g, "");
  return (cleaned || "user").toLowerCase();
}

/** Every distinct member name over all teams, with the teams it belongs to (names that reduce to one key are one member). */
export function memberChoices(teams: TeamView[]): { name: string; teams: TeamView[] }[] {
  const seen = new Map<string, { name: string; teams: TeamView[] }>();
  for (const team of teams) {
    for (const member of team.members) {
      const key = nameKey(member);
      const entry = seen.get(key) ?? { name: member, teams: [] };
      if (!entry.teams.includes(team)) entry.teams.push(team);
      seen.set(key, entry);
    }
  }
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}
