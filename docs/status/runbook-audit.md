# runbook-audit: operator runbook vs. the actual CLI (gate G9)

Branch `agent/runbook-audit`. Documentation and `--help` text only; no behaviour changed.

## What was done
- Listed every command and subcommand from `portal-sync --help` and `<cmd> --help` and compared them with
  `docs/operator-runbook.md`, `docs/local-files.md`, `docs/handover.md` and `sync/config.example.toml`.
- `docs/operator-runbook.md`:
  - new **Command overview** table (all commands, options, what each writes) and the order of the
    operator-role guards (handed over 36, schema 2, stale 35);
  - setup: `db upgrade` after every `git pull` with a migration (no auto-migrate for cycle/publish/fields/teams),
    `[shared] subfolder` must be exactly `EU-Data-Explorer`, optional `[shared]` keys with defaults;
  - new **min_app_version** section (default `0.0.2`, a changed value republishes even if nothing else changed);
  - run report layout (guard lines under phase 6, fetch failure = warning, dry-run, `exit code:` line);
  - weekly routine step 0; stale statements removed (phase 3 "no-op until A3", match ops "pending until A3");
  - **one exit-code table** (0, 1, 2, 3, 10, 11, 20-23, 30-38) with the commands that return each;
  - new **Troubleshooting** table (message -> action), taken from the code.
  - Teams/fields file formats, moving the operator role (Mac <-> Windows) and the release mirror fallback were
    already correct and are unchanged.
- `sync/src/portal_sync/cli.py` help text only: `cycle` (full docstring, options explained), `publish --dry-run`,
  `ui --port`, `release mirror --repo/--public-key`, `handover export/import <file>`, `backup <dest>`, `recover`,
  `status`. Fixed two Rich-markup swallows: `--port` showed "Override .port" and `--repo` showed "default .releases_repo"
  because `[ui]` / `[shared]` were read as markup; the `cycle` summary also lost its "[fetch]".

## Tests
`../.venv/bin/ruff check .` (from `sync/`): all checks passed. `pytest -q -rfE -p no:cacheprovider`: exit 0, no failures
(run with `PYTHONPATH=<worktree>/sync/src` because the root venv's editable install points at the main checkout).

## Possible bugs / inconsistencies (not fixed)
1. **Silent auto-migration remains in other commands.** `import-json`, `fetch`, `ui`, `export excel`, `db rebuild-partners`,
   all `matches ...` commands, `handover import` and `recover` call `database.upgrade_db()`; only `cycle`, `publish`,
   `fields apply`, `teams apply` use `ensure_schema_current`. `fetch` and `import-json` also write the master without the
   stale-master check (35). Decide whether they should refuse like `cycle`.
2. `db restore <file>` has no handed-over check and no integrity check; it can overwrite a handed-over master (36 bypassed).
3. `cycle --fetch` has no `--auto` (it always uses manual login); only the standalone `fetch` has it.
4. `ui` exits with 22 (portal export unavailable) when the optional extra is missing: wrong code family.
5. `doctor` exits 0 even when the database cannot be opened (prints `database: error`).
6. `fields apply`/`teams apply` skip the stale-master check with only a stderr note when `[shared]` or the key is missing;
   `cycle` still refuses later (documented, but easy to miss).
7. `ops/matching_hooks.py` docstring still describes A3 as "parallel/future"; the matching module is present.
8. `docs/handover.md` open question "is `sync/runtime/cycle.lock` stale?" is moot: the lock is an OS lock released with
   the process; an empty file is harmless (noted in the runbook).

## Decisions for the owner
- Item 1 and 2 above (should every master-writing command share the cycle guards?).
- Whether `fetch` should stay as a separate command (it imports without publishing) or be folded into the cycle docs only.
