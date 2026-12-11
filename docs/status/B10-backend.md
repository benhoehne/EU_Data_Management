# B10-backend: held value clashes (plan D19 points 2-5; Python, contract, compat)

Branch `agent/B10-backend`. Not pushed, `progress.md` untouched.

## What was done
- **Ingest** (`sync/src/portal_sync/ops/changesets.py`): a `set_value` with a stale `base_value_version`
  and a value that differs from the current one is now result status `held` (row in `held_operations`,
  no value change); identical value stays `noop`; every other refusal stays `conflict`.
  Changeset-level status: **no new value**. `applied_changesets.status` has a CHECK constraint
  (`applied|partial|conflict|rejected`) that installed readers rely on, so a changeset with a held op
  is `partial` (`conflict` only if all ops conflicted). Reason e.g. `1 held for the operator`.
- **Migration `0011`** (`0011_held_operations.py`, model `HeldOperation`): table `held_operations`
  (id, changeset_id, op_index [unique together], author, entity_type, entity_id, field_id, held_value,
  base_value_version, current_value, current_version, created_at, status open/resolved, decision,
  resolved_value, decided_by, decided_at). Published in the snapshot (optional table, contract v1.5);
  **all rows are published, not only open ones**, so the author's app can show the outcome.
- **Operator commands** (`conflicts_cli.py`, `ops/held.py`): `portal-sync conflicts list [--all]`
  (guards 36, 2, read-only) and `conflicts resolve <id> --keep current|held | --value <v> | --clear
  [--dry-run]` (guards 36 -> 2 -> 35 via `run_on_master`, cycle lock, one transaction; value typed and
  validated like `set_value`). Decision: `updated_by` = the held author for `--keep held`, `operator` for
  `--value`/`--clear`; `keep current` writes no value; always an `edit_log` row (`resolve_held`, author
  `operator`, changeset_id NULL). The hold is never deleted. `applied_changesets` is **not** rewritten:
  per-op `held` stays, the outcome is in `held_operations`. `cycle` prints
  `held: N open (run \`portal-sync conflicts list\`)` under phase 1; `status` shows the count.
- **Contract v1.5** in `contracts/schema.md` (new section incl. the **prediction rule**) and the
  `set_value` text of `contracts/changeset.schema.json` (no enum for result statuses exists there).
  Parity fixtures: `contracts/fixtures/set_value_cases.json` (27 synthetic cases); Python runs them
  through the real ingest (`sync/tests/test_held_conflicts.py`).
- **Rust compat** (`explorer/crates/explorer-core`): files touched
  `src/reconcile.rs` (new `Verdict::Held`, `Reconciled::held`, `pub fn held_status`, `pub struct
  HeldStatus`), `tests/editing.rs` (2 new tests), `tests/editing_python.rs` and `tests/g7_rehearsal.rs`
  (the two end-to-end tests had a real value clash that is now held: adapted to held -> operator resolves
  -> cleared), `tests/support/editing_helper.py` + `tests/support/g7_helper.py` (new `resolve_held`
  command). No `explorer/ui`, no other crate. A held entry stays `Sent` (no new `EntryState`, so a
  queue file stays readable by older apps), is counted in `held`, and is cleared when
  `held_operations` says `resolved`; missing table/row = keep waiting.
- Docs: `docs/operator-runbook.md` (command table, guards list, "Held value clashes", exit codes,
  troubleshooting, `min_app_version` note), `docs/user-guide.md` (one paragraph in section 7).

## Prediction rule: a finding for the app agent
The plan says "files sorted by path". Ingest actually sorts parsed changesets by
**(created_at, changeset_id)** (string comparison), not by path. The contract documents the real rule;
the app's overlay must use it (fixture cases `changesets_in_created_at_order`,
`same_created_at_ties_by_changeset_id`). Also pinned: number values are compared as stored decimal text.

## Tests
- `sync/`: `ruff check .` clean; `pytest`: all green (full suite, incl. 27 parity cases, migration test
  `0010 -> 0011` on a copy of the fixture database, CLI list/resolve/dry-run/validation, guards 36/2
  for both new commands, snapshot publishes the table, cycle report line + resolution published).
  Existing tests changed: head revision `0010` -> `0011`; `test_database` legacy table list;
  `test_ops_changesets` stale-base test now expects held / partial.
- `explorer/`: `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings` clean;
  `cargo test --workspace` (with `REQUIRE_PYTHON_PUBLISHER=1`) all green.

## Compatibility: what 0.0.6 shows for a held op, and `min_app_version`
0.0.6 `verdict_from_row` handles only `conflict`; any other per-op status (including `held`) is
**cleared**. The author's pending entry disappears, no conflict, no notice, and the table then shows the
other user's current value. Nothing is lost (the operator may later apply the held value, which then
appears), but it looks like a silently dropped edit and the author does not know the operator decides.
**Recommendation:** raise `min_app_version` to the release that ships the B10 app side, after the pilot
users have updated (policy, not a technical need: `schema_version` stays 1 and old apps still read the
snapshot; the new table is ignored). Not done here (config, owner's call).

## Open points / decisions for the owner
1. Publishing resolved rows too (deviation from "publish the open ones"): needed for the outcome in the
   author's app; table stays small. Say if only open rows should be published.
2. `applied_changesets` keeps `partial` + per-op `held` forever (not rewritten on resolution); the app
   needs the `held_operations` lookup. Alternative (rewrite the row on resolution) is possible but would
   alter a published history.
3. `status` still lists held changesets under `changeset_problems` (as `partial`); the separate
   `held_open` count is shown too.
4. Nothing notifies users of a decision except the app (a v1.5 app); the runbook says to tell them.
5. A hold whose cell moved on since is still resolvable (`list` shows now vs hold-time version);
   resolving with `--keep held` on a field archived since is refused (use `--keep current`).
6. App side to build by the app agent: the predictor per the contract rule + fixtures, the
   "waiting for the operator" UI and the outcome message from `held_status`.
