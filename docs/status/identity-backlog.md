# identity-backlog

Branch `agent/identity-backlog`. No schema change (no Alembic revision 0008).

## What was done
1. **Deterministic `choose_survivor`** (`sync/src/portal_sync/services/merge.py`). Order, first
   difference decides: portal number present; most recent import presence; older
   `first_imported_at`; lower `source_key`; lower `id` (last resort). The random local id is no
   longer part of the decision; result is independent of argument and insertion order.
2. **No identical duplicate PI row after a merge** (`merge._move_values`). A value that is equal on
   survivor and absorbed record is removed from the absorbed record; the full row is stored in
   `merge_log.detail_json["deduped_values"]` and `undo_merge` re-inserts it exactly (version,
   author, timestamp). Colliding (different) values still stay on the absorbed record and are
   logged as before.
3. **Absorbed record keeps receiving portal updates** (owner decision 2026-12-11).
   - Verified: since the e2e fix an incoming record whose `source_key` matches the absorbed row
     already went to the absorbed row. Gap found: an incoming record found only by *alias*
     (e.g. portal changes `internalId`, `businessIdentifier` unchanged) was routed to the
     survivor, because `merge._move_aliases` re-pointed the absorbed record's aliases.
   - Change: aliases now **stay with the absorbed record** at merge (`detail["aliases"] = []`),
     and `aliases.resolve_records` resolves to the record that owns the hit alias; conflict
     detection still groups records of one merge group (via `merged_into`) so no false
     `conflicting_aliases`. If aliases name several records of one group, it falls back to the
     visible record (old behaviour). Undo still restores alias rows from older merge logs.
   - Survivor is never overwritten by absorbed portal data; user fields stay where the merge put
     them; undo after an import shows the new portal values on the absorbed record.

## Test adjustments (each explained)
- `tests/test_e2e_loop.py`: after merge the absorbed record now keeps only the colliding notes
  value (PI row is deduplicated); old assertion expected `{notes, pi}`.
- `tests/test_matching.py::test_merge_moves_fields_links_sync_links_aliases`: aliases stay on
  the absorbed record (`old`) instead of moving to `new` (decision 3).
- `tests/test_matching.py::test_undo_blocked_when_survivor_merged_later`: relied on the old random
  tie-break (`z` > `new` by id); now `z` is made the more recently seen record explicitly.
- Portal-change step of the e2e loop is unchanged (still `changed == 2`, user values identical).

## New tests (`sync/tests/test_identity_backlog.py`)
Stable survivor (argument/insertion order), number/presence precedence, PI dedupe + undo
round-trip, import with changed payload for an absorbed ID (absorbed version bumps to 2, survivor
version/title/user values unchanged, still hidden), undo afterwards shows new values, alias-only
resolution (`internalId` changes) hits the absorbed row.

## Results
From `sync/`, `PYTHONPATH=$PWD/src .venv python -m pytest -q -rfE -p no:cacheprovider`: all
passed (2 skipped as before), exit 0. `ruff check .` clean.

## Open points
- Merge logs written before this change have their aliases moved to the survivor; for such an
  absorbed record an alias-only match (key changed) still resolves to the survivor. The normal
  case (same `source_key`) is unaffected. Re-pointing legacy aliases would need a data migration
  (0008) - not done; recommend skipping unless real merges exist.
- Absorbed records are now "seen" in every import and therefore refresh `record_presence`; this
  can make an absorbed record rank as recently seen if a *later* re-merge happens after undo.
