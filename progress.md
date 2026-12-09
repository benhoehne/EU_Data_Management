# Progress: EU Funding & Tenders Portal → SQLite → Excel / Microsoft Lists

Work log for the implementation of
`entwicklungsleitfaden_portal_sqlite_sync_v1_1.md`.

## Status overview

| # | Step (from guide §14) | Status |
|---|---|---|
| 1 | Configuration + URL templates | ✅ done |
| 2 | Data model, migrations, backup/restore | ✅ done (create_all-based `db upgrade`; Alembic follow-up) |
| 3 | Synthetic JSON fixtures (envelope structures) | ✅ done |
| 4 | Offline importer + delta engine | ✅ done |
| 5 | Safe mapping of existing records | ⏳ scaffolded (annotations, links, bootstrap importer follow-up) |
| 6 | Excel snapshot + change report | ✅ done (snapshot export; change report follow-up) |
| 7 | Browser retrieval (Playwright, exact endpoint match) | ⏳ scaffolded (lazy import; needs `playwright` install + UI nav) |
| 8 | Restart, scheduling, error notification | ⏳ not started |
| 9 | Microsoft Lists (read → dry-run → write) | ⏳ schema scaffolded; worker not started |
| 10 | Bidirectional fields / direct HTTP adapter | ⏳ not started |

Legend: ✅ done, ⏳ in progress / scaffolded, ⬜ not started.

## Decisions taken

- Language / stack per guide §4: Python 3.11, pydantic (config), SQLAlchemy 2.0
  (ORM), typer (CLI), openpyxl (Excel). `httpx`/`msal` reserved for later HTTP/MS
  Graph adapters. `playwright` imported lazily so the offline pipeline works
  without it installed.
- Identities: `internalId` → `number` → `businessIdentifier` priority used to
  derive `source_key` (validated non-empty, unique in batch). Documented as a
  candidate rule to be confirmed before production (§5 / §15).
- Canonical normalizer `canonical-v1`: recursively sorts object keys, sorts
  semantically unordered partner lists (`proposalPartnerList`, `partners`) by
  stable key, normalizes ISO date/datetime and known decimal fields, then
  SHA-256 over the canonical JSON. Normalizer version stored per record.
- IDs stored as TEXT (UUID). Timestamps stored as ISO-8601 UTC strings.
  Monetary values stored as decimal TEXT (nullable) + currency left for §15
  clarification.
- Foreign keys enabled per SQLite connection (`PRAGMA foreign_keys=ON`).
- `allow_physical_deletes=false`: missing records are recorded as absent in
  `record_presence`, never deleted. Empty/heavily shortened exports are
  quarantined (`SOURCE_INCOMPLETE`) instead of mass-deletion.

## Execution log

- Set up `pyproject.toml`, `.gitignore`, `config.example.toml`.
- Implemented `src/portal_sync/config.py` (Pydantic + TOML, URL templates).
- Implemented `src/portal_sync/errors.py` with the §8 error classes.
- Implemented `domain/` (entities, identity, normalizer, fields).
- Implemented `persistence/` (models, database, repositories, backup/restore).
- Implemented `services/` (parser, delta, importer, report).
- Implemented `acquisition/` (base, json_file, browser scaffold).
- Implemented `adapters/excel.py` (snapshot export).
- Implemented `cli.py` (doctor, db upgrade/backup/restore, import-json,
  changes, export excel; stubs for auth/fetch/sync).
- Added synthetic fixtures and pytest coverage.

_(updated as work proceeds)_