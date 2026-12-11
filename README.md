# EU_Data_Management

Monorepo for two products that work on the organisation's proposals and projects from the
EU Funding & Tenders Portal:

| Folder | Product | Status |
|---|---|---|
| [`sync/`](sync/README.md) | **EU Data Sync** (`portal-sync`, Python): portal download → master SQLite → safe publishing to the shared folder | in use; extended step by step |
| `explorer/` | **EU Data Explorer** (Rust / Tauri 2, Windows + macOS): read, filter, edit, match, export | planned (prototype P0) |
| `contracts/` | Shared schema, changeset and manifest formats, fixture database | planned (step A5) |
| [`docs/`](docs/) | Development plan, technical guide v1.1, [user guide](docs/user-guide.md) (end users of the app), [operator runbook](docs/operator-runbook.md) | |
| [`progress.md`](progress.md) | Work log and plan status | |

Start with [`docs/entwicklungsplan_v2.md`](docs/entwicklungsplan_v2.md) (plan, decisions,
gateways) and [`progress.md`](progress.md) (current status). Setup and usage of the Python tool
are in [`sync/README.md`](sync/README.md); all `portal-sync` commands run from `sync/`.

Local data (config, database, browser profile) lives in the git-ignored `sync/runtime/` and
must never be committed.
