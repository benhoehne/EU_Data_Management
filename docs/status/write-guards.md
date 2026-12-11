# write-guards: operator guards on every master-writing command

Branch `agent/write-guards`. Answers the open points 1-7 of `docs/status/runbook-audit.md`.

## What was done
- New `sync/src/portal_sync/ops/write_guards.py`: `guard_master_write` (36 handed over -> 2 schema behind -> 35 stale)
  and `guard_master_read` (36 -> 2). Used by the CLI (`_guard_write` / `_guard_read`) and `matches_cli._open`.
  No silent `upgrade_db` any more in those commands.
- Guards now applied to: `import-json`, `fetch` (incl. `--auto`; checked before the browser opens), `db rebuild-partners`,
  `matches accept|reject|undo|generate`, `export excel` (it writes `ExcelExportState`/`ExportRun` into the master),
  `handover export` (replaced its silent `upgrade_db` by the schema check).
- Read-only: `matches list|show|merges` open the master read-only (guards 36, 2); `ui` no longer migrates (guards 36, 2,
  the explorer already used a read-only engine).
- `db restore`: under the cycle lock; refuses a handed-over master (36); integrity check of the file before anything is
  touched (damaged/missing file -> exit 2, master untouched, no traceback); keeps the replaced master as
  `<name>.before-restore-<time>` (new; before it was overwritten with no copy); notes if the restored file is behind.
- Migrating on purpose, now explicit: `db upgrade` prints `upgraded schema from X to Y` / `schema already current (Y)`;
  `handover import` prints the same line; `recover` notes `upgraded schema from a new database to Y`. Helpers in `ops/schema.py`.
- Stale check without `[shared]`/key: one stderr line `note: stale-master check skipped ([shared] is not configured)`.
- `cycle --fetch --auto` (passed to the browser acquirer); `--auto` without `--fetch` -> exit 2.
- `ui` without its extra: exit 2 (was 22). `doctor`: opens the database read-only, exit 2 if missing/unreadable/behind.
- Docstring of `ops/matching_hooks.py` corrected. `docs/operator-runbook.md`: command table, guard paragraph, schema section,
  exit-code table, troubleshooting.

## Tests
- New `sync/tests/test_write_guards.py` (52 tests): every write and read command x handed over (36), schema behind (2, file
  byte-identical, revision unchanged), stale (35, via a real two-machine setup), guard order, no-`[shared]` note, missing
  master, `db upgrade` message on a genuinely old (0009) database, `db restore` (backup kept, handed over, damaged/missing
  file), `handover import` upgrade message, `doctor` (ok/behind/missing/garbage), `ui` without extra, `cycle --fetch --auto`.
  `test_ops_recover.py` asserts the recover note.
- `ruff check .` clean. `pytest -q` (from `sync/`, `PYTHONPATH=<worktree>/sync/src`): all pass.
  `cargo test -q --workspace` (with `PYTHON`, `REQUIRE_PYTHON_PUBLISHER=1`, `PYTHONPATH`): all pass.

## Behaviour changes an operator will notice
- `import-json`, `fetch`, `export excel`, `db rebuild-partners`, `matches accept|reject|undo|generate`, `handover export` now
  stop with exit 2 and "run `portal-sync db upgrade`" when the schema is behind (before: migrated silently).
- The same commands now stop with exit 35 when the shared folder is ahead (before: no check). With no `[shared]` configured
  they print one note and go on.
- A missing master database is no longer created by `import-json`/`fetch`/`matches`/...: exit 2, hint `db upgrade` (or
  `handover import`/`recover`). First use of an empty machine therefore starts with `portal-sync db upgrade`.
- `ui` and `matches list|show|merges` refuse a handed-over master (36); `ui`/`matches list` also refuse a behind schema (2).
  (`ui` did not check hand-over before: decision point below.)
- `db restore` refuses a handed-over master (36) and a damaged file (2) and now leaves a `.before-restore-*` copy.
- `ui` without the extra exits 2 (not 22). `doctor` exits 2 on a missing/unreadable/behind database (was always 0).
- `cycle --auto` (without `--fetch`) is an error (2).

## Open points / decisions for the owner
- Should `ui` (read-only) refuse a handed-over master? Done for consistency with `matches list`; revert is one line in `cli.ui`.
- The new commands do not take the cycle lock (only `db restore` does), so `import-json`/`fetch`/`matches` can still run
  while a `cycle` is running (as before). Taking the lock everywhere would be a next step.
- `export excel` is treated as a writer (it records export state in the master); on a stale machine it now refuses.
- `db restore` does not check that the file is a master (alembic_version) or migrate it; it only notes a behind schema.
