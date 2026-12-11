# sync-backlog-2 - report

Branch `agent/sync-backlog-2` (Python `sync/` and docs only; no contract change, no new Alembic revision).

## Done
1. **No-op publish after recover.** `ops/build.py::content_hash` hashes user_version plus, per published table
   (sorted), the columns and all rows in a total order. `build_snapshot` returns it; phase 7 in `ops/cycle.py`
   skips when the bytes OR the content equal the published snapshot (previous snapshot is fetched locally) and
   `min_app_version` is unchanged (that still republishes). The manifest is not extended (no contract change).
2. **System fields.** `fields apply`: a field with `created_by = 'system'` (e.g. `pi`) is reported as
   `proposal/pi: system field, unchanged` and untouched (checked before type/archived checks). `teams apply`
   could touch them via `team_key`; it now refuses with "is a system field and cannot be assigned" (match keys
   such as `pi` keep their existing "stays global" message first).
3. **Stale master for `fields apply` / `teams apply`.** Possible without the secret key: `run_on_master` runs
   `guard_not_stale` (needs only the public key from `[shared]` to verify the manifest). Exit 35 like `cycle`,
   also in `--dry-run`. If `[shared]`/key is missing, or the folder is unreachable, the check is skipped
   with a note on stderr (same as `cycle`, which only refuses on `shared_ahead`).
4. **Schema behind.** Finding: today the commands did NOT crash, they silently ran `upgrade_db` on the master
   (a schema write without an explicit step). A master newer than the code gave an Alembic traceback. New
   `ops/schema.py::ensure_schema_current` (read-only) runs in `cycle`/`publish` and `run_on_master`
   (fields/teams apply), after the hand-over check and before anything is written:
   `error [SCHEMA_BEHIND]: database schema is behind; run `portal-sync db upgrade` (at 0008, code head 0009)`,
   exit 2 (new `SchemaBehindError(ConfigurationError)`, no new exit code); newer master: "update portal-sync".
5. **Runbook** updated (fields section, recovery step 6, new "Schema behind the code" section, exit code table).

## Tests
`sync/tests/test_backlog2.py` (11 tests): recover then cycle skips (manifest bytes unchanged, seq stays);
recover plus a real change still publishes; content hash ignores file layout but sees content; min_app_version
republish is covered by the existing test; system field report and untouched label; teams refuses system
field; stale refusal (exit 35, normal and dry run, master unchanged); in-step apply works; missing `[shared]` note;
schema behind for cycle/dry-run/fields/teams with the master byte-identical, then upgrade and cycle works;
newer schema; CLI prints one line, exit 2, no traceback.
Full suite: `pytest` green (2 pre-existing skips), `ruff check .` clean.

## Open points / decisions for the owner
- Behaviour change: commands no longer migrate the master implicitly; after updating portal-sync the operator
  must run `portal-sync db upgrade` once. Other commands (`recover`, `handover import`, `ui`, `db upgrade`)
  still migrate as before. Say if `cycle` should keep auto-migrating instead.
- Content equality ignores the physical row order and file bytes only; a snapshot from an older code version
  with different columns republishes once (correct, conservative).
- Stale check on `fields/teams apply` is skipped silently-with-note when `[shared]` is not configured.
