# EU_Data_Management

`portal-sync` — EU Funding & Tenders Portal → SQLite → Excel / Microsoft Lists
sync.

Implementation of the development guide
`entwicklungsleitfaden_portal_sqlite_sync_v1_1.md`.

## Layout

```
src/portal_sync/
├── acquisition/       # browser, json_file (direct_http later)
├── domain/            # entity types, identity, normalization, hashing, fields
├── persistence/       # models, database lifecycle, repositories
├── services/          # parser, delta, importer, reports
├── adapters/          # excel (Lists later)
├── config.py
├── errors.py
└── cli.py
tests/fixtures/        # synthetic envelopes (§2.5)
```

## Setup

```bash
python -m pip install -e .[dev]
```

## Run

```bash
# package on path + local config:
export PYTHONPATH=src
cp config.example.toml runtime/config.toml   # set organisation_id

python -m portal_sync.cli doctor
python -m portal_sync.cli db upgrade
python -m portal_sync.cli import-json --entity proposals --file tests/fixtures/proposals.json --dry-run
python -m portal_sync.cli import-json --entity proposals --file tests/fixtures/proposals.json
python -m portal_sync.cli changes <run-id>
python -m portal_sync.cli export excel runtime/export/snapshot.xlsx --mode snapshot
python -m portal_sync.cli export excel runtime/export/delta.xlsx --mode delta
python -m portal_sync.cli backup runtime/backup/portal.sqlite3
```

## Test

```bash
python -m pytest
python -m ruff check src tests
```

The offline import pipeline (JSON → validate → normalize/hash → delta → SQLite) and
versioned Alembic upgrades are implemented and tested. Identity errors reject the
whole entity batch. Partner rows, presence, staging, and change events share the
same transaction.

Excel supports a formula-safe full snapshot and a per-profile/organisation delta
with a `Changes` sheet. Run a successful snapshot before the first delta. Only the
built-in `standard` profile is currently available; configurable column profiles
remain follow-up work. Browser UI navigation/fetch (§8), legacy bootstrap import
(§9), and Microsoft Lists sync (§11) are not yet implemented.