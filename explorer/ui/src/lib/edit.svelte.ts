// Editing state of the main window (B6 / B6a): the pending queue, the record in the inspector as
// an editing form, conflicts, candidates, merges and fields. Every change goes through the backend
// (the queue lives there, per user); this store only mirrors it and refreshes what depends on it.
import { api, errorText } from "./api";
import { app } from "./app-state.svelte";
import { browse } from "./browse.svelte";
import { msg, t } from "./i18n/index.svelte";
import type { AssignOutcome } from "./record-team";
import { teams } from "./teams.svelte";
import type {
  CandidateGroupEntry,
  ConflictAction,
  ConflictView,
  EditState,
  Entity,
  FieldDef,
  MergeView,
  PendingSummary,
  StatusMessage,
} from "./types";

class Edits {
  summary = $state<PendingSummary | null>(null);
  /** The inspector record as a form (user fields with pending values). */
  state = $state<EditState | null>(null);
  stateFor = $state<string | null>(null);
  /** Last problem of an edit (shown next to the field / in the status line). */
  error = $state<string | null>(null);
  /** Result of the last "Send changes" (also: the shared folder is not reachable). */
  notice = $state<StatusMessage | null>(null);
  sending = $state(false);
  conflicts = $state<ConflictView[]>([]);
  candidates = $state<CandidateGroupEntry[] | null>(null);
  merges = $state<MergeView[]>([]);
  fields = $state<FieldDef[]>([]);
  /**
   * C6: unsent changes the user discarded and may still undo. They stay in the queue until the time is up,
   * the sheet closes or the changes are sent (`send` flushes them first, whatever started the send).
   */
  discarding = $state<Record<string, boolean>>({});
  private discardTimers = new Map<string, ReturnType<typeof setTimeout>>();
  /** C6: a conflict was just discarded and the core still holds it for `undoConflictDiscard` (UNDO_MS). */
  conflictUndo = $state(false);
  private conflictUndoTimer: ReturnType<typeof setTimeout> | undefined;
  /** Candidates the user skipped in this session (not a decision; nothing is sent). */
  skipped = $state<string[]>([]);
  private stateToken = 0;
  /** Edits on their way to the backend; "Send changes" waits for them (a field still being typed is committed first). */
  private inflight = new Set<Promise<unknown>>();

  private track<T>(promise: Promise<T>): Promise<T> {
    this.inflight.add(promise);
    const done = () => this.inflight.delete(promise);
    promise.then(done, done);
    return promise;
  }

  unsent = $derived(this.summary?.unsent ?? 0);
  sent = $derived(this.summary?.sent ?? 0);
  conflictCount = $derived(this.summary?.conflicts ?? 0);
  /** B10: sent changes the operator holds after a clash. Not conflicts: they are not in `conflictCount`. */
  held = $derived(this.summary?.held ?? 0);
  /** B10: the operator's decisions on held changes, shown once until dismissed. */
  outcomes = $derived(this.summary?.outcomes ?? []);

  /** The user has seen the decisions (closing the sheet or "Got it"): the backend forgets them. */
  async dismissOutcomes() {
    if (this.outcomes.length === 0) return;
    try {
      await api.dismissHeldOutcomes();
    } catch {
      // the notice stays and shows again next time; nothing is lost
    }
    await this.refreshSummary();
  }

  reset() {
    this.summary = null;
    this.state = null;
    this.stateFor = null;
    this.error = null;
    this.notice = null;
    this.sending = false;
    this.conflicts = [];
    this.candidates = null;
    this.merges = [];
    this.fields = [];
    this.skipped = [];
    for (const timer of this.discardTimers.values()) clearTimeout(timer);
    this.discardTimers.clear();
    this.discarding = {};
    this.endConflictUndo();
  }

  async refreshSummary() {
    try {
      this.summary = await api.pendingSummary();
    } catch (e) {
      this.notice = { kind: "error", text: errorText(e) };
    }
  }

  /** The inspector record as a form. Not called while a field has focus (see Inspector). */
  async loadState(id: string | null) {
    if (!id) {
      this.state = null;
      this.stateFor = null;
      return;
    }
    const token = ++this.stateToken;
    try {
      const state = await api.editState(browse.entity, id);
      if (token !== this.stateToken) return;
      this.state = state;
      this.stateFor = id;
    } catch (e) {
      if (token !== this.stateToken) return;
      this.state = null;
      this.error = errorText(e);
    }
  }

  /** After anything changed the queue: everything that shows pending values catches up. */
  async afterChange() {
    await Promise.all([
      this.refreshSummary(),
      teams.loadStatus(), // a queued join may have gone (discarded) or been sent
      this.loadState(browse.selectedId),
      browse.refresh(false, false),
      this.reloadView(),
    ]);
  }

  /** Reload the lists of the view that is open (conflicts, matches). */
  async reloadView() {
    if (app.view === "conflicts") await this.loadConflicts();
    else if (app.view === "matches") await this.loadCandidates();
  }

  // ---- values ----
  /** Returns the problem text, or null when the edit was accepted. */
  setValue(fieldId: string, input: string): Promise<string | null> {
    return this.track(this.doSetValue(fieldId, input));
  }

  private async doSetValue(fieldId: string, input: string): Promise<string | null> {
    const id = browse.selectedId;
    if (!id) return t("field.selectRowFirst");
    try {
      await api.setFieldValue(browse.entity, id, fieldId, input);
      this.error = null;
      await this.afterChange();
      return null;
    } catch (e) {
      return errorText(e);
    }
  }

  async setPi(ids: string[], text: string): Promise<string | null> {
    try {
      await api.setPi(browse.entity, ids, text);
      this.error = null;
      await this.afterChange();
      return null;
    } catch (e) {
      return errorText(e);
    }
  }

  /**
   * B14: assign records to a team (`null` = release). Partial: the core queues what the user may change and
   * returns the rest in `refused`. Returns the outcome, or the error text when the call itself failed.
   */
  assignTeam(ids: string[], teamKey: string | null, entity: Entity = browse.entity): Promise<AssignOutcome | string> {
    return this.track(this.doAssignTeam(ids, teamKey, entity));
  }

  private async doAssignTeam(ids: string[], teamKey: string | null, entity: Entity): Promise<AssignOutcome | string> {
    try {
      const outcome = await api.assignTeam(entity, ids, teamKey);
      this.error = null;
      await this.afterChange();
      return outcome;
    } catch (e) {
      return errorText(e);
    }
  }

  static readonly UNDO_MS = 8000;

  /** Discard with a way back: nothing leaves the queue for `UNDO_MS`. */
  discardSoon(id: string) {
    this.discarding[id] = true;
    this.discardTimers.set(id, setTimeout(() => void this.flushDiscards([id]), Edits.UNDO_MS));
  }

  undoDiscard(id: string) {
    clearTimeout(this.discardTimers.get(id));
    this.discardTimers.delete(id);
    delete this.discarding[id];
  }

  /** Really discard what waits for its time (all of it, or the given ids). */
  async flushDiscards(only?: string[]) {
    const ids = (only ?? Object.keys(this.discarding)).filter((id) => this.discarding[id]);
    if (!ids.length) return;
    for (const id of ids) {
      clearTimeout(this.discardTimers.get(id));
      this.discardTimers.delete(id);
    }
    await this.discard(ids);
    for (const id of ids) delete this.discarding[id];
  }

  async discard(ids: string[]) {
    try {
      await api.discardPending(ids);
      await this.afterChange();
    } catch (e) {
      this.notice = { kind: "error", text: errorText(e) };
    }
  }

  /** "Send changes": writes to `inbox/<user>/`. An unreachable folder keeps the queue and says so. */
  async send() {
    if (this.sending) return;
    this.sending = true;
    try {
      await this.flushDiscards(); // a change that is waiting to be discarded must not be sent
      await Promise.allSettled([...this.inflight]);
      const out = await api.sendChanges();
      if (out.offline) {
        this.notice = msg("warning", "send.offline", { n: out.remaining });
      } else if (out.files === 0) {
        this.notice = msg("info", "send.nothing");
      } else {
        this.notice = msg("ok", "send.done", { n: out.operations });
      }
      await this.afterChange();
    } catch (e) {
      this.notice = { kind: "error", text: errorText(e) };
    } finally {
      this.sending = false;
    }
  }

  // ---- conflicts ----
  async loadConflicts() {
    try {
      this.conflicts = await api.listConflicts();
    } catch (e) {
      this.error = errorText(e);
    }
  }

  private endConflictUndo() {
    clearTimeout(this.conflictUndoTimer);
    this.conflictUndo = false;
  }

  /** C6: bring back the conflict that was just discarded (same entry; the core restores it). */
  async undoConflictDiscard(): Promise<string | null> {
    this.endConflictUndo();
    try {
      await api.undoConflictDiscard();
      await this.afterChange();
      return null;
    } catch (e) {
      return errorText(e);
    }
  }

  async resolve(entryId: string, action: ConflictAction): Promise<string | null> {
    try {
      const outcome = await api.resolveConflict(entryId, action);
      this.endConflictUndo();
      if (outcome === "discarded") {
        // not the dismissable notice: a short "Change discarded - Undo" with its own live region (StatusLine)
        this.notice = null;
        this.conflictUndo = true;
        this.conflictUndoTimer = setTimeout(() => (this.conflictUndo = false), Edits.UNDO_MS);
      } else {
        this.notice = msg("info", outcome === "requeued" ? "resolve.requeued" : "resolve.alreadyCurrent");
      }
      await this.afterChange();
      return null;
    } catch (e) {
      return errorText(e);
    }
  }

  // ---- fields ----
  async loadFields() {
    try {
      this.fields = await api.listFields();
    } catch (e) {
      this.error = errorText(e);
    }
  }

  // ---- matches ----
  async loadCandidates() {
    try {
      this.candidates = await api.listCandidates();
      this.merges = await api.mergeHistory(true);
    } catch (e) {
      this.error = errorText(e);
    }
  }
}

export const edits = new Edits();
