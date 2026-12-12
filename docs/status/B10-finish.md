# B10-finish: app side of held conflicts (D19 points 2-4)

Branch `agent/B10-finish`. `sync/`, `contracts/` untouched. `progress.md` untouched.

## What was done
1. **Parity.** New `explorer-core/tests/peer_parity.rs` runs all 27 cases of `contracts/fixtures/set_value_cases.json`
   through the predictor and compares the per-operation status (applied / noop / held / conflict, in ingest order), the
   resulting cell values and the number of held values. All 27 matched on the first run: the ordering
   (`created_at`, `changeset_id` as plain strings) and the rule were already right.
   **Changes in `peer.rs` (minimal, B11 may touch the guards, I did not):**
   - new `pub struct OpTrace` and `pub fn predict_traced(.., trace)`; `predict` calls it with a throwaway trace. The
     function records the status at each existing `continue` point (refusals = `conflict`, equal value = `noop`, stale
     base = `held`, else `applied`). No logic changed.
   - `applied_ids()` now also includes the `changeset_id`s of `held_operations` (if the table exists): a file whose hold
     is in the snapshot (open or resolved) is the operator's, so it is not predicted again as a clash (D19 point 3).
   - module docs rewritten to the contract rule (ALIGN note removed); unit test for the held-ids case.
2. **Author's own held entries.**
   - `pending.rs`: `EntryState::Sent` got `held: Option<HeldNote>` (`other_author`, `since`; serde default, skipped when
     none, so the queue file stays readable by 0.0.6); queue file got optional `outcomes: Vec<HeldOutcome>` (default empty,
     `QUEUE_FORMAT` unchanged); `PendingQueue::outcomes()` / `dismiss_outcomes()`.
   - `reconcile.rs`: `HeldStatus.current_by` (who wrote the cell now, from `entity_field_values.updated_by`); on `Held`
     the entry stays `Sent` and gets the note (other author only if not the user and not `operator`); on `resolved` the
     entry is removed and a `HeldOutcome` (operation, decision, resolved value, other author) is stored. Persisted in
     the same save, reconcile stays idempotent (no second outcome for the same snapshot).
   - `overlay.rs`: `MarkState::Held` (+ `held_other`); `editing_view.rs`: `ItemState::Held`, `PendingItem.held_other`,
     `PendingSummary.held` (own count, `sent` no longer includes held) and `outcomes` (`HeldOutcomeView`).
   - shell: command `dismiss_held_outcomes`; `PendingSummary` fallbacks updated.
   - UI: table cell hourglass icon + tooltip + screen-reader text; inspector "Waiting for the operator – your value clashed
     with {other}'s change" (or without name); pending sheet group "Waiting for the operator (n)" (no buttons) and a
     "Decided by the operator" group with "Got it" (closing the sheet dismisses too); status bar "n of your changes
     clashed and waits for the operator" and "The operator decided on n of your changes". **Conflicts view:** held entries
     are not conflicts (no re-apply / discard, not in the sidebar badge, "No conflicts" still shown), listed in a separate
     read-only group "Waiting for the operator". **No double count:** own held entries are counted only in `summary.held`;
     the peer overlay's "conflicts waiting for the operator" counts other users' unpublished files (own files and
     anything listed in `applied_changesets` / `held_operations` are skipped there), so the two sets are disjoint.
3. **Overlay of resolved holds:** see `applied_ids()` above. Honest note: in today's data flow a hold exists only for a
   changeset the ingest already listed in `applied_changesets`, which the scanner already skipped; the change makes this
   independent of that and covers a snapshot that lists a hold without the applied row. A real peer-vs-peer clash on a
   *later* base (cell moved on after the decision) is a true clash and stays shown.
4. **Texts** en/de/fr/es (16 keys each; no existing term changed, "Operator" kept). Hourglass + words, never colour alone.
5. **Docs:** `docs/user-guide.md` section 7 describes the waiting state, the read-only group and the outcome notice.

## Tests
- Rust: `peer_parity` (27 cases), extended `held_entries_wait_for_the_operator_until_the_hold_is_resolved` (summary
  counts, item state, inspector mark with `held_other`, survives restart, outcome once / dismiss / persisted),
  peer unit test for held ids. `cargo fmt --check`, `clippy --workspace --all-targets -D warnings`,
  `cargo test -q --workspace` (Python publisher required, `PYTHON` = repo-root venv) all green; `check_bundle_config.py`,
  `design/contrast.py` green.
- UI: `npm run check` 0 errors; Vitest 180 passed (new `src/held.test.ts`: all places, no conflict badge, outcome once;
  mock shapes updated in `ipc-shapes.json`); `npm run build`; Playwright `e2e/held.spec.ts` (4 tests incl. German and axe
  light/dark at 1280/700 px for inspector, sheet, Conflicts view, table, outcome). Full e2e (`PORT=5196`): 106 passed, 27 skipped (the existing skips).
- Mock backend: `sim.applyNext = "held"`, `sim.resolveNext`, `__mock.deliver("held")`, `__mock.deliverDecision({...})`,
  command `dismiss_held_outcomes`.
- No review screenshots were written or committed (`design/reviews` untouched).

## Open points / for the owner
1. `min_app_version`: a 0.0.6 app silently clears a held entry (see B10-backend). Raise it only after the pilot users
   have the release that contains this work (owner's call; not done here).
2. "Other author" is taken from the cell's current `updated_by`; if the operator has already changed the cell it can be
   unknown, the text then reads "another change". The hold row has no "clashed with" author column; a contract field
   would make this exact (optional, v1.6).
3. The outcome notice is stored in the user's local queue file until dismissed; if the user never opens it, it stays in
   the status bar ("The operator decided on n of your changes").
4. Shell commands (`dismiss_held_outcomes`) and the Rust/Tauri build are exercised only by the compile + mock tests; not run
   in a real Tauri window here.
