// Teams of the loaded snapshot and the per-user "show other teams' fields" preference (B9, D18).
// Teams organise fields; there are no logins, so the identity is the name in Settings.
import { api } from "./api";
import { isOtherTeamColumn } from "./teams";
import type { Column, Team, TeamView } from "./types";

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
  /** Other teams' columns in the chooser and the table; per user and non-destructive (default off). */
  showOthers = $state(storedPref());

  mine = $derived<Team[]>(this.all.filter((t) => t.mine).map(({ key, label }) => ({ key, label })));
  mineKeys = $derived(this.mine.map((t) => t.key));

  async load() {
    try {
      this.all = await api.listTeams();
    } catch {
      this.all = []; // no snapshot yet, or an older snapshot: every field is shared
    }
  }

  reset() {
    this.all = [];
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

  isHidden(column: Column): boolean {
    return !this.showOthers && isOtherTeamColumn(column, this.mineKeys);
  }

  label(key: string): string {
    return this.all.find((t) => t.key === key)?.label ?? key;
  }
}

export const teams = new Teams();
