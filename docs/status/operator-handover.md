# Status operator-handover (branch `agent/operator-handover`, not pushed)

Owner decision 2026-12-11: the operator role may run on the Mac or the Windows machine, never in
parallel; the writer can move.

## Done
- **Stale-master guard** (`ops/handover.py: guard_not_stale`, called first in `run_cycle`, so for
  `cycle`, `publish`, `--dry-run`): last published seq (`publish_log`, a pending row counts) vs the
  manifest seq in the shared folder. Shared ahead -> `StaleMasterError`, exit **35**, before inbox,
  migrations or master are touched. Equal and first run (empty log, no manifest) -> continue.
  Conservative choices (left to the existing preflight, exit 30): master ahead of shared folder,
  manifest missing after a publication, manifest present but master never published (points to
  `recover`), unverifiable manifest.
- **`portal-sync handover export <file>`**: refuses if the lock is held, the file exists, the file
  is inside the shared folder, the master is already handed over, a publish is pending, or the
  master is stale. Appends an `export` row to `handover_log`, then online backup + integrity check;
  on backup failure an `export_aborted` row is appended (append-only, nothing deleted). Handed over =
  last row is `export`.
- **Handed-over refusal** (exit **36**): `cycle`, `publish`, `import-json`, `fetch`, `matches ...`.
- **`portal-sync handover import <file>`**: integrity, `alembic_version` must be known (newer ->
  refuse), `upgrade_db`, `user_version` check, appends `import` row (clears the mark), atomic
  replace; refuses over a master that is not handed over unless `--replace-local`; an existing
  master is always kept as `portal.sqlite3.before-import-<ts>`. Compares seq with the shared folder;
  no/unreachable shared config -> imported with a warning. Exit 35 when the imported file is behind
  the shared folder (import itself succeeded). Exit 37 for refusals.
- **Migration 0008** `handover_log` (additive, not published, `user_version` unchanged); tested on
  the populated fixture DB (import of a 0007 database upgrades it).
- Docs: runbook section "Moving the operator role to the other machine" + exit codes 35-37,
  `docs/local-files.md`, plan D9 and "One writer" principle.
- Existing test `test_manifest_published_by_someone_else_stops` (foreign manifest with a higher seq)
  now expects the stale guard; the same-seq variant keeps the old message. `test_database`/
  `test_aliases` expect revision 0008.

## Tests
`tests/test_ops_handover.py` (stale refused with inbox/master/shared digests unchanged, equal, first
run, export marks + later refusals incl. CLI exit 36, lock/existing file/shared-folder refusals,
import into empty machine, over active master with/without `--replace-local`, garbage/newer schema,
old schema upgraded, no/unreachable shared config, round trip A -> B -> A with two tmp machines).
Full `pytest` exit 0, `ruff check .` clean.

## Open points / for the owner
- `db restore` and `recover` do not check the handed-over mark (deliberate: they are the manual
  escape hatches). A raw `db restore` of an exported file leaves the "handed over" mark in place;
  use `handover import`.
- After `handover import` reports "behind" (exit 35) the new master is installed but cannot publish;
  get a fresh export from the machine that published last.
- Hand-over file holds all business data: USB/private folder only (runbook says so; not enforceable
  beyond the shared-folder path check).
- `portal-sync status` does not yet show the hand-over state (cheap follow-up).
