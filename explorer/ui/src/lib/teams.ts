// Teams (B9, plan D18): pure helpers that group fields and columns. Teams organise fields; there are
// no logins, so the app can only help (the core refuses an edit of a non-member, the operator's
// ingest repeats the check). Kept free of state so Vitest can test the grouping on its own.
import type { Column, EditField, FieldDef, Team, TeamView } from "./types";

export interface TeamGroup<T> {
  team_key: string;
  label: string;
  items: T[];
}

/** One owner's personal fields (B9a): `owner` is the stored, sanitised name, `label` the readable one. */
export interface OwnerGroup<T> {
  owner: string;
  label: string;
  items: T[];
}

/** The stored creator name is sanitised ("Alice_Example"); show it with spaces. */
export function ownerName(owner: string): string {
  return owner.replace(/_+/g, " ").trim() || owner;
}

export interface FieldGroups {
  /** One section per team the user is in (own teams first, in the order of `mine`). */
  mine: TeamGroup<EditField>[];
  /** The user's own personal fields (B9a). */
  personal: EditField[];
  /** One collapsed, read-only section per other creator of personal fields. */
  othersPersonal: OwnerGroup<EditField>[];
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

/** A personal field is the user's own when the core says so (`scope`) or says "editable". */
function isMyPersonal(field: EditField): boolean {
  return field.scope === "my_personal" || (field.scope === undefined && field.editable_by_me === true);
}

/** The inspector's order: my team(s), my personal fields, shared fields, other teams, others' personal fields. */
export function groupFields(fields: EditField[], mineKeys: string[], teams: Team[] = []): FieldGroups {
  const labelOf = (f: EditField) =>
    f.team_label ?? teams.find((t) => t.key === f.field.team_key)?.label ?? f.field.team_key ?? "";
  const mine = new Map<string, TeamGroup<EditField>>();
  const others = new Map<string, TeamGroup<EditField>>();
  const shared: EditField[] = [];
  const personal: EditField[] = [];
  const owners = new Map<string, OwnerGroup<EditField>>();
  for (const f of fields) {
    const owner = f.field.owner_user;
    if (owner) {
      if (isMyPersonal(f)) personal.push(f);
      else {
        const group = owners.get(owner) ?? { owner, label: ownerName(owner), items: [] };
        group.items.push(f);
        owners.set(owner, group);
      }
      continue;
    }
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
    personal,
    othersPersonal: [...owners.values()].sort((a, b) => a.label.localeCompare(b.label)),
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

/**
 * A personal field's column: `mine` or `others` (a column carries only `owner_user`, so the scope comes
 * from the field catalogue (`list_fields`, key `field:<key>`)); `null` for every other column.
 */
export type PersonalKind = "mine" | "others";
export function personalKind(column: Column, fields: FieldDef[], userName = ""): PersonalKind | null {
  const owner = column.owner_user;
  if (!owner) return null;
  const def = fields.find((f) => f.owner_user === owner && `field:${f.key}` === column.key);
  if (def?.scope) return def.scope === "my_personal" ? "mine" : "others";
  // not in the catalogue (yet) or no scope: the name in Settings decides, compared like the core does
  return userName && nameKey(userName) === nameKey(owner) ? "mine" : "others";
}

export interface ColumnGroups {
  general: Column[];
  mine: TeamGroup<Column>[];
  /** My personal fields (B9a). */
  personal: Column[];
  others: TeamGroup<Column>[];
  /** Other creators' personal fields, one group per owner. */
  othersPersonal: OwnerGroup<Column>[];
}

/** The column chooser: my teams', my personal fields, columns without a team, other teams', others' personal fields. */
export function groupColumns(columns: Column[], mineKeys: string[], teams: Team[], kindOf: (c: Column) => PersonalKind | null = () => null): ColumnGroups {
  const label = (key: string) => teams.find((t) => t.key === key)?.label ?? key;
  const general: Column[] = [];
  const personal: Column[] = [];
  const owners = new Map<string, OwnerGroup<Column>>();
  const groups = new Map<string, TeamGroup<Column>>();
  for (const c of columns) {
    const kind = kindOf(c);
    if (kind === "mine") {
      personal.push(c);
      continue;
    }
    if (kind === "others" && c.owner_user) {
      const group = owners.get(c.owner_user) ?? { owner: c.owner_user, label: ownerName(c.owner_user), items: [] };
      group.items.push(c);
      owners.set(c.owner_user, group);
      continue;
    }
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
    personal,
    othersPersonal: [...owners.values()].sort((a, b) => a.label.localeCompare(b.label)),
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

/**
 * Every known name with the teams it belongs to (names that reduce to one key are one name): the team members
 * as the operator wrote them, then the other `known` names (authors of published changes, B11). The operator's
 * spelling wins.
 */
export function memberChoices(teams: TeamView[], known: string[] = []): { name: string; teams: TeamView[] }[] {
  const seen = new Map<string, { name: string; teams: TeamView[] }>();
  for (const team of teams) {
    for (const member of team.members) {
      const key = nameKey(member);
      const entry = seen.get(key) ?? { name: member, teams: [] };
      if (!entry.teams.includes(team)) entry.teams.push(team);
      seen.set(key, entry);
    }
  }
  for (const name of known) if (!seen.has(nameKey(name))) seen.set(nameKey(name), { name, teams: [] });
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}
