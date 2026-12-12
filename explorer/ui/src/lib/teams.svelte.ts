// Teams of the loaded snapshot and the per-user "show other teams' fields" preference (B9, D18).
// Teams organise fields; there are no logins, so the identity is the name in Settings.
import { api } from "./api";
import { isOtherTeamColumn, personalKind, type PersonalKind } from "./teams";
import type { Column, FieldDef, Team, TeamState, TeamView } from "./types";

const PREF = "teams:showOthers";

function storedPref(): boolean {
  try {
    return localStorage.getItem(PREF) === "1";
  } catch {
    return false;
  }
}

class Teams {
  all = $state<TeamView[]>([]);
  /** The field catalogue (`list_fields`): its `scope` says whose a personal field is (a column only has `owner_user`). */
  fields = $state<FieldDef[]>([]);
  /** The name in Settings: only the fallback when a personal column is not in the catalogue. */
  user = $state("");
  /** Other teams' and other users' personal fields as columns in the chooser, the filters and the table;
   * one preference for both, per user and non-destructive (default off). */
  showOthers = $state(storedPref());

  /** B11: names for "Your name" (team members and authors of ingested changesets). */
  knownNames = $state<string[]>([]);
  /** B11: the user's team in the snapshot and a queued join/leave; `null` until loaded. */
  status = $state<TeamState | null>(null);

  /** The teams the app treats the user as a member of: with a queued `set_team` that is the queued team only (B11). */
  mine = $derived<Team[]>(
    this.all
      .filter((t) => (this.status?.pending ? t.key === this.status.pending_team : t.mine))
      .map(({ key, label }) => ({ key, label })),
  );
  mineKeys = $derived(this.mine.map((t) => t.key));

  async load() {
    try {
      this.all = await api.listTeams();
    } catch {
      this.all = []; // no snapshot yet, or an older snapshot: every field is shared
    }
    try {
      this.knownNames = await api.listKnownNames();
    } catch {
      this.knownNames = [];
    }
    await this.loadStatus();
    try {
      this.fields = await api.listFields();
    } catch {
      this.fields = [];
    }
    try {
      this.user = (await api.getSettings()).user ?? "";
    } catch {
      this.user = "";
    }
  }

  async loadStatus() {
    try {
      this.status = await api.teamStatus();
    } catch {
      this.status = null; // no snapshot yet: the teams list decides
    }
  }

  /** The team whose join is queued but not yet in the snapshot, else `null` (inspector badge, Settings). */
  pendingJoin = $derived(this.status?.pending ? this.status.pending_team : null);

  reset() {
    this.all = [];
    this.knownNames = [];
    this.status = null;
    this.fields = [];
    this.showOthers = false;
  }

  setShowOthers(on: boolean) {
    this.showOthers = on;
    try {
      localStorage.setItem(PREF, on ? "1" : "0");
    } catch {
      /* storage unavailable: the choice just does not persist */
    }
  }

  /** `mine` / `others` for a personal field's column, `null` for any other column. */
  personalOf(column: Column): PersonalKind | null {
    return personalKind(column, this.fields, this.user);
  }

  isHidden(column: Column): boolean {
    return !this.showOthers && (isOtherTeamColumn(column, this.mineKeys) || this.personalOf(column) === "others");
  }

  label(key: string): string {
    return this.all.find((t) => t.key === key)?.label ?? key;
  }
}

export const teams = new Teams();
