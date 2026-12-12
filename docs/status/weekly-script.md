# Status: weekly-script

## Done
- `sync/scripts/weekly.sh` (bash, `set -euo pipefail`, flags `--pull --yes --no-fetch --config`) and
  `sync/scripts/weekly.ps1` (PowerShell 5.1, `-Pull -Yes -NoFetch -Config`, run with
  `powershell -ExecutionPolicy Bypass -File ...`, no admin).
- `docs/weekly-operator.md` (one-page guide). `docs/operator-runbook.md` untouched (link to be added by the coordinator).
- `sync/tests/test_weekly_script.py` (8 tests, temp copy of the tool + temp config/DB/shared folder, `--no-fetch`).

## Flow and verified commands
doctor -> (schema behind: show X -> Y, ask, backup, `db upgrade`, doctor) -> status -> `cycle --fetch --auto`
(or `cycle`) -> `conflicts list` (count + resolve commands, never resolves) -> `identity-report` (appended to
`runtime/reports/identity-report-<date>.txt`) -> summary. Full output tee'd to `runtime/reports/weekly-<UTC>.log`.
All commands and `--config` placements exist as listed; no adaptation of names was needed.

## Findings and decisions
- `db upgrade` takes **no backup**; the script runs `db backup runtime/backup/pre-upgrade-<UTC>.sqlite3` first and
  refuses to upgrade if that fails. (`cycle` makes its own `cycle-*.sqlite3` backup.)
- `doctor` has no handed-over check and `db upgrade` has no guard 36: on a handed-over master with a behind schema
  the script would offer an upgrade. It therefore probes `conflicts list` first (guard 36 runs before 2) and stops
  with 36. A guard 36 in `db upgrade` itself would be cleaner (open point for the owner/ops agent, not changed here).
- Script exit codes: portal-sync's code of the failed step; 64 usage, 65 local problem, 66 upgrade declined.
- `identity-report` exit 3 (no retained raw exports) is treated as a note, not a failure. A failed fetch
  (10/11/20-23) stops the script at step d after the run already published; the message says so.
- Config precedence = portal-sync's (`sync/runtime/config.toml`, then `sync/config.toml`); never the example config.
- Env overrides for tests: `PORTAL_SYNC_BIN`, `WEEKLY_RUNTIME_DIR`. The main block is wrapped in `main()` so
  `git pull` replacing the script mid-run is safe. `PYTHONUNBUFFERED=1` keeps the "press Enter" prompt visible
  although output is piped through tee.
- No change to `sync/src/portal_sync/`.

## Tests
- `ruff check .` clean; full `pytest -q -rfE -p no:cacheprovider` from `sync/`: all green (exit 0).
- shellcheck 0.x available: clean (also run as a test, skipped if missing).
- Not testable here: the interactive `--fetch --auto` browser step (no network/EU Login); the `--pull` success path
  (only the refusal on local changes is tested).
- **`weekly.ps1` is not run**: `pwsh` is not installed in this environment, so not even a parse check was done.
  It needs one real Windows run (`-NoFetch` first, with a temp config via `-Config`).

## Open points for the owner
- Run `weekly.sh` once for real on the Mac (`--no-fetch` first) and `weekly.ps1` on Windows.
- Add the link to `docs/weekly-operator.md` in the runbook.
