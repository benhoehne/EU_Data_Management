# B6-core - editing, new fields, PI entry, match review (core, no UI)

Branch `agent/B6-core`. Crate `explorer/crates/explorer-core` only (plus the Python test helper under
`explorer/crates/explorer-core/tests/support/`). No Tauri commands, no UI, no contract change,
no Python change under `sync/`.

## Public API for the UI step (all in `explorer_core::`)

| Module | What the UI calls |
|---|---|
| `pending` | `PendingQueue::open(app_data_dir, user)` (per-user file `pending-<user>.json`, atomic temp+rename, damaged file = error), `entries()`, `unsent()`, `conflicts()`, `remove(&[id])`, `flush(shared_root, app_version) -> FlushReport` |
| `edit` | `Editor::new(&snapshot_conn, &mut queue, snapshot_seq)`: `set_value_from_input(entity_type, id, field_id, "text")` (blank clears), `set_value(.., serde_json::Value)`, `set_values(.., ids, ..)` (bulk, all or nothing), `set_pi(entity_type, ids, text)` (bulk PI), `define_field(NewField)`, `archive_field(id)`; returns `EditOutcome` (`Queued`/`Replaced`/`Reverted`/`Unchanged`) or `BulkOutcome` |
| `fields` | `load_field_defs`, `find_field`, `pi_field`, `FieldDef` (`is_editable()`, `pending`), `parse_input`, `encode_value` (twin of Python `encode_value`), `column_kind`, `stored_value` |
| `overlay` | `overlay_page(&ctx, &page, &queue) -> OverlaidPage` (rows + `pending` marks `queued`/`sent`/`conflict`), `record_detail(conn, entity_type, id, Some(&queue))` (portal columns, user fields with stored / pending / effective value, old id resolves to survivor) |
| `reconcile` | `reconcile(&conn, &mut queue) -> Reconciled{cleared, conflicts, stale, waiting}` after every new snapshot; `conflict_views(&conn, &queue)` (base / yours / current, record, field, candidate, `actions`); `resolve_conflict(&conn, &mut queue, entry_id, ConflictAction::{ReapplyOnCurrent, Discard}, snapshot_seq)` |
| `matches` | `list_open_candidates(conn, Some(&queue))` (4 groups in plan order, score desc, `signals`, left/right `RecordBrief`, `already_merged`, `pending` decision), `open_candidate_count`, `candidate`, `list_merges(conn, include_undone)`, `resolve_record` (follows `merged_into`), `record_brief`; `Editor::decide_match(candidate_id, Decision)` (`base_status` = `open`, only open candidates), `Editor::create_match(kind, left, right, note)`, `Editor::undo_merge(merge_id)` |
| `pi` | `normalise_pi` (identical to Python), `pi_suggestions(conn, entity_type, Some(&queue), input, limit)` (original spelling, count, variants), `pi_missing_ids` / `pi_missing_count` (query definition of blank, pending PI counted) |

Behaviour worth knowing
- Entry life: `Queued` -> (flush) `Staged` -> `Sent` -> cleared by `reconcile` or turned into `Conflict`.
  `flush` assigns the changeset id and saves BEFORE writing; an unreachable folder returns the error
  (`Error::FolderMissing` for a missing root), keeps every entry and a retry writes the SAME changeset id.
  The only file ever written in the shared folder is `EU-Data-Explorer/inbox/<user>/<changeset_id>.json`.
- Editing a merged record's id edits the survivor (as the ingest does). Re-editing a cell replaces the
  unsent entry; going back to the stored value drops it; an edit behind an already sent edit of the same
  cell uses `base = sent base + 1` (prediction, not stale-checked until the sent one is resolved).
- `reconcile` also checks UNSENT entries against the new snapshot (value version changed by someone else,
  candidate no longer open, merge already undone, field archived): these become `Stale` conflicts and are
  never sent into a certain conflict; if the stored value already equals the wanted one the entry is just cleared.
- Conflicts of an ingest `partial`/`conflict` row carry the operator's `reason` verbatim; `rejected` rows turn
  all their entries into conflicts. Re-apply is offered for `set_value` only (new op with the current
  `base_value_version`, same value, back to `Queued`); everything else offers Discard.
- Overlay is display only: sorting, filters and facets still use snapshot values; `query.rs` is untouched.

## Files
New: `src/{pending,edit,fields,overlay,reconcile,matches,pi}.rs`, `tests/editing.rs` (24 tests, no Python),
`tests/editing_python.rs` (5 tests, real Python ingest), `tests/edit_support/mod.rs`,
`tests/support/editing_helper.py`. Additive edits: `lib.rs` (modules), `error.rs` (`Error::Edit`),
`changeset.rs` (`Operation::validate` is `pub(crate)`), `testkit.rs` (`mini_snapshot`, `ids`),
`tests/fixture_db/mod.rs` (`python()` public), `Cargo.toml`.
New dependencies: `caseless`, `unicode-normalization` (needed for `normalise_pi` parity: NFKC/NFKD/casefold),
dev: `jsonschema` (default features off, no network).

## Tests and commands (from `explorer/`)
- `PYTHON=<repo>/.venv/bin/python REQUIRE_PYTHON_PUBLISHER=1 PYTHONPATH=<worktree>/sync/src cargo test --workspace`
  (`import portal_sync` proved to resolve to the worktree): **all green**: 57 unit, 24 `editing`, 5 `editing_python`,
  7 export, 2 query parity, 10 github, 1+1 python publisher/release, 2 shared folder, 6 updater.
- `cargo clippy --workspace --all-targets -- -D warnings`: clean. `cargo fmt --check`: clean.
- Covered: every written changeset validates against `contracts/changeset.schema.json` (jsonschema crate) and the
  app parser; offline queue kept and flushed later (same id, only `inbox/<user>/` written); two users edit the same
  value -> real Python ingest -> loser gets conflict with base/yours/current -> re-apply -> applied (version 4);
  decide -> `base_status: open`; candidate decided first by another user -> conflict "already accepted by alice";
  manual match; merged record hidden in `run_query` and resolved via `merged_into`; undo merge; **parity**: the
  same decisions through Rust changesets + Python ingest and applied directly with `apply_decide_match` /
  `apply_create_match` end in identical state (candidates, merges, `merged_into`, links, values) and the app shows the
  operator's conflict reasons verbatim; `normalise_pi` equals Python on 34 probes (umlauts, accents, ligatures,
  final sigma, fullwidth, titles, Cyrillic, CJK); bulk PI -> one changeset, one `set_value` per row; `pi_missing_ids`
  equals the rows with an empty `field:pi` cell of `run_query` on the fixture.

## Findings / open points
1. **Accepting a merge supersedes other open candidates of the same records** (Python `apply_merge`). Decisions
   queued in the same batch on those candidates conflict at ingest ("candidate is already superseded"). The core
   reports it correctly (conflict view), but the UI should warn or order decisions (e.g. send merge decisions one by one,
   or show `already_merged`/overlap). No contract issue.
2. **"PI missing" as a paged query filter** needs a `Query` parameter (`query.rs` is not touched by this step):
   today `pi_missing_ids` returns the id list (identical to `field:pi` empty in `run_query`). Recommendation: add a
   `pi_missing=1` parameter to `Query::parse` (additive) in the B6 UI step or by rust-core; decision for the coordinator.
3. Overlay limits: sort/filter/facets use snapshot values; pending-defined fields (`FieldDef::pending`) are visible in
   `record_detail` only, not as query columns until the operator ingests them.
4. Pending numbers display like Python's stored text for integers; floats via Rust `{}` (`9.0` shows `9`), cosmetic.
5. Crash window: changeset written but `Sent` not yet saved -> next flush rewrites the same file (same id; ingest
   ignores the duplicate). Removing an entry of a staged batch in between is not offered by the API.
6. Conflict actions for `define_field` / match operations: Discard only (re-decide after discarding).
7. An undone merge turns its candidate into `rejected` (A3 design); the app shows that status, wording is a UI matter.

No decision from the owner is required; no contract change was needed.
