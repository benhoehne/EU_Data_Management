# e2e - Python side of the G7 loop

Branch `agent/e2e`. Test: `sync/tests/test_e2e_loop.py` (synthetic data, tmp dirs, long umlaut
shared root, real hooks from `load_hooks()`, no fakes).

## What the tests cover
`test_g7_loop_merge_import_undo`:
1. Two proposal exports imported (A, then B with renamed acronym, same call/title; A absent in the
   second export). Master created by the real migrations (empty DB, not the contract fixture).
2. Changeset by alice (define_field x3, PI set on both records, one colliding field, two fields
   on only one record each) -> `cycle`: ingest, phase 3 generates candidates, publish. Snapshot
   read from a LOCAL copy: exactly one `same_proposal` candidate, status `open`.
3. `decide_match(accept, base_status=open)` by bob -> next cycle: merged, candidate accepted with
   `decided_by`, `merge_log` row, both records' user fields preserved (non-colliding values moved
   to the survivor; collision keeps survivor value, discarded value stays on the absorbed record
   and is logged as `merge_field_conflict` in `edit_log`).
4. Second `decide_match` on the decided candidate (carol) -> `applied_changesets.status =
   conflict`, `results_json` reason "already accepted"; no second merge.
5. Portal import with changed data (title, status): user values/versions identical, `merged_into`
   unchanged; `cycle` keeps the candidate `accepted`.
6. `undo_merge` by dave -> next cycle: user values identical to the pre-merge state, aliases
   identical, no record hidden, `merge_log.undone_by` set; candidate becomes `rejected` (so the
   pair is not re-suggested) and no new candidate appears.

`test_recover_from_snapshot_rebuilds_user_data`: `recover_from_snapshot` from the published
(manifest-verified) snapshot into a fresh master; `field_definitions`, `entity_field_values`,
`match_candidates`, `merge_log` equal to the original master.

## Integration bug found and fixed
**A2/A3 alias conflict after a merge.** `merge._move_aliases` re-points the absorbed record's
aliases to the survivor, but `aliases.resolve_records` also looked the absorbed record up by its
`source_key` -> two different hits -> `conflicting_aliases`, **the whole import batch was
rejected** as soon as the portal export still contained a merged-away record (the normal case).
Fix (`sync/src/portal_sync/services/aliases.py`, `resolve_records`): hits are compared by the
visible record (follow `merged_into`), and a record whose `source_key` is known resolves to its
own row. A hidden record therefore keeps receiving its own portal data; the survivor's portal
fields are never overwritten by it and the undo restores both exactly.
Existing A3 test (`aliases follow the survivor`) is unchanged and green.

## Open points / decisions for the owner
- Design question: should an absorbed (hidden) record keep receiving portal updates? The fix says
  yes (portal data stays per portal record). The plan does not say otherwise.
- `choose_survivor` tie-break for proposals without number and equal timestamps ends on the random
  UUID, so the survivor is not stable between runs (the test is written to be independent of it).
  Consider a deterministic tie-break (e.g. `source_key`).
- After an undo the candidate is `rejected` (A3 design). Worth showing in the app so the user is
  not surprised that the pair does not come back.
- On a merge the identical-valued PI row stays on the absorbed record next to the survivor's.

## Test results
See the final run in the report (full `pytest` and `ruff check .` from `sync/`).
