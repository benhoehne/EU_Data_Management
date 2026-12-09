# Progress: EU Funding & Tenders Portal → SQLite → Excel / Microsoft Lists

Work log for the implementation of
`entwicklungsleitfaden_portal_sqlite_sync_v1_1.md`.

## Status overview

| # | Step (from guide §14) | Status |
|---|---|---|
| 1 | Configuration + URL templates (§2) | ✅ done |
| 2 | Data model, migrations, backup/restore (§5) | ✅ done (Alembic `0001` baseline + `0002` export state) |
| 3 | Synthetic JSON fixtures with documented envelopes (§2.5) | ✅ done |
| 4 | Offline importer + delta engine (§6/§7) | ✅ done |
| 5 | Safe mapping of existing records (§9) | ⏳ scaffolded (annotation tables, links; bootstrap importer follow-up) |
| 6 | Excel snapshot + change report (§10) | ✅ snapshot, checkpointed delta and `Changes` sheet done (`standard` profile) |
| 7 | Browser retrieval, exact endpoint match (§8) | ⏳ scaffolded (`matches_export`, `capture_export`, lazy Playwright import) |
| 8 | Restart, scheduling, error notification | ⬜ not started |
| 9 | Microsoft Lists read → dry-run → write (§11) | ⏳ schema scaffolded; worker not started |
| 10 | Bidirectional fields / direct HTTP adapter | ⬜ not started |

Legend: ✅ done, ⏳ scaffolded/in progress, ⬜ not started.

## What is implemented and verified

- **Config** (`config.py`): Pydantic + TOML, URL templates render correct
  endpoints (trailing slash on project-export preserved), `[import]` mapped via
  the `import` alias.
- **Domain** (`domain/`): `EntityType`, candidate identity resolution
  (`internalId → number → businessIdentifier`), canonical normalizer
  `canonical-v1` (sorted keys, order-insensitive partner/tag lists, normalized
  decimals/dates) + SHA-256.
- **Persistence** (`persistence/`): business tables `proposals`/`projects`,
  partner tables, separate annotation tables, `proposal_project_links`,
  `import_runs`/`import_batches`/`staging_records`/`change_events`/
  `record_presence`/`record_observations`, and the §11 sync tables
  (`sync_targets`, `sync_links`, `sync_cursors`, `sync_outbox`,
  `sync_conflicts`). FK per connection (`PRAGMA foreign_keys=ON`),
  backup via SQLite online-backup API, restore via atomic copy.
- **Services** (`services/`): envelope parser (schema error instead of silent
  empty import), delta decision, offline importer with identity/duplicate
  blocking, quarantine guard for empty/heavily-shortened exports, conditional
  UPSERT semantics, presence tracking (missing ≠ delete), change events.
- **Acquisition** (`acquisition/`): `json_file` offline adapter; `browser`
  scaffold with the §8 `matches_export`/`capture_export` pattern and lazy
  `playwright` detection.
- **Excel adapter** (`adapters/excel.py`): two-sheet snapshot, IDs as text,
  temp-file + atomic replace.
- **CLI** (`cli.py`): `doctor`, `db upgrade/backup/restore`, `backup`,
  `import-json`, `changes`, `export excel`, plus `auth login`/`fetch`/`sync`
  stubs.

## Test results

- `pytest`: **34 passed** (idempotency, key/partner order invariance, decimal
  normalization, single-field change → exactly one version, schema error,
  all-or-nothing duplicate/missing identity handling, partner persistence,
  unknown-field reporting, valid staging, empty/shortened export quarantine,
  annotation preservation, not-seen ≠ delete, dry-run writes nothing, unique
  constraint, fresh and legacy Alembic upgrades, backup/restore, config,
  formula-safe/scoped Excel snapshots, snapshot-gated deltas, latest-state
  delta + change report, and empty repeat delta).
- `ruff check src tests`: **clean**.

## End-to-end CLI smoke test

- `doctor` → config + endpoints + DB + optional deps reported.
- `import-json --entity proposals --file tests/fixtures/proposals.json` → 2 new.
- second identical run → 0 new / 2 unchanged (idempotent).
- `import-json --entity projects --file tests/fixtures/projects.json` → 1 new.
- `changes <run-id>` → lists created/updated events.
- `export excel runtime/export/snapshot.xlsx` → two sheets, IDs as text.
- `backup runtime/backup/portal.sqlite3` → online backup written.

## Key decisions

- Language/stack per guide §4 (Python 3.11, pydantic, SQLAlchemy 2.0, typer,
  openpyxl). `playwright` imported lazily; `httpx`/`msal` reserved for later
  adapters.
- IDs stored as TEXT (UUID); timestamps as ISO-8601 UTC; monetary values as
  decimal TEXT (currency deferred to §15 clarification).
- `source_key` derived from a candidate priority and validated non-empty +
  unique per batch; documented as needing confirmation before production.
- `allow_physical_deletes=false`: absent records recorded in
  `record_presence`, never physically deleted; empty/shortened exports abort.
- `db upgrade` currently uses idempotent `create_all` (Alembic migrations are a
  planned follow-up).

## Open decisions for production (§15)

- Stable source identity per entity type.
- "Laufend" status/date rules.
- Business financial/partner mapping.
- Provenance/field ownership of legacy data.
- Concrete Lists/Excel mappings.
- Runtime location, login responsibility, access rights.
- Retention/deletion/conflict rules.

## Next steps

1. Alembic-based versioned migrations (replace create_all `db upgrade`).
2. Browser UI navigation + `fetch` implementation (§8), then live-verification.
3. Excel delta export + change report per §10.
4. Microsoft Lists worker (read → dry-run → one-way write, outbox, cursors).
5. Bootstrap importer for legacy Excel/Lists data and safe linking (§9).
6. Restart/scheduling + failure notification (§8/§12).