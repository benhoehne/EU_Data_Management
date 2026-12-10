# EU_Data_Management (`portal-sync`)

`portal-sync` keeps a **local SQLite copy of your organisation's proposals and projects**
from the EU Funding & Tenders Portal, detects what actually changed between runs, and
produces **Excel reports** from that copy. Syncing to Microsoft Lists is planned.

```
EU Portal ──(browser, you log in)──► JSON export ──► validate / normalise / hash
                                                            │
                        Excel snapshot / delta ◄── SQLite (versioned records,
                                                      change events, partners)
```

This folder (`sync/`) is one part of the monorepo (see the [root README](../README.md)).
The full design is in
[`entwicklungsleitfaden_portal_sqlite_sync_v1_1.md`](../docs/entwicklungsleitfaden_portal_sqlite_sync_v1_1.md)
(German). Status and decisions are tracked in [`progress.md`](../progress.md). The forward
development plan (sync workflow + shared publishing, and the Rust/Tauri *EU Data Explorer*
desktop app) is [`entwicklungsplan_v2.md`](../docs/entwicklungsplan_v2.md).
**All commands below run from the `sync/` folder** (`cd sync`); relative paths in the config
(database, browser profile) are anchored at `sync/` regardless of the working directory.

## What it does

- **Fetches** the organisation-wide `proposals/export` and `projects/export/` JSON
  through a real browser session in which *you* complete EU Login. The tool never
  extracts, stores or replays tokens, cookies or headers.
- **Imports** the JSON into separate `proposals` and `projects` tables. Only business
  changes create a new record version; re-importing an identical export changes nothing.
- **Protects your data**: an empty or heavily shortened export is quarantined, a wrong
  JSON structure is a schema error (never an "empty import"), a batch with missing or
  duplicate identities is rejected as a whole, and records that vanish from an export
  are never deleted – they are only marked "not seen".
- **Keeps history**: runs, change events (with changed fields) and record versions are
  stored. Internal annotations you add are never touched by imports.
- **Explores** the data in a local web UI: search, filter, sort, inspect partners and
  export the filtered view to Excel.
- **Exports to Excel**: a full snapshot, or a delta with only what changed since the
  last export plus a `Changes` sheet. All cells are text, so IDs and formula-like values
  stay literal.
- **Backs up** the database via the SQLite online-backup API and verifies restores.

Not implemented yet: legacy-data bootstrap import, configurable Excel columns,
scheduling and Microsoft Lists sync (see `progress.md`).

## Setup

Requires Python 3.11+. The virtual environment lives in `.venv` at the repository root
(git-ignored) and is shared by the whole monorepo.

```bash
python3.11 -m venv ../.venv
source ../.venv/bin/activate
cd sync   # if not already there
python -m pip install -e '.[dev]'
# only for live fetching from the portal:
python -m pip install -e '.[browser]'
# only for the local data explorer:
python -m pip install -e '.[ui]'
python -m playwright install chromium
```

### Windows (PowerShell)

Requires Python 3.11+. If execution of local scripts is blocked, run once:

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

```powershell
py -3.11 -m venv ..\.venv
..\.venv\Scripts\Activate.ps1
cd sync   # if not already there
python -m pip install -e '.[dev]'
# only for live fetching from the portal:
python -m pip install -e '.[browser]'
# only for the local data explorer:
python -m pip install -e '.[ui]'
python -m playwright install chromium
```

### Configuration

```bash
mkdir -p runtime
cp config.example.toml runtime/config.toml   # sync/runtime/ is git-ignored
```

```powershell
New-Item -ItemType Directory -Force -Path runtime
Copy-Item config.example.toml runtime\config.toml   # sync/runtime/ is git-ignored
```

Set `portal.organisation_id` in `sync/runtime/config.toml`. Config lookup order: `-c <file>`,
`$PORTAL_SYNC_CONFIG`, `sync/runtime/config.toml`, `sync/config.toml`,
`sync/config.example.toml`, then the same three names in the current directory. Relative
paths inside the config (`database.path`, `acquisition.browser_profile`) are anchored at
`sync/`, so the tool behaves the same from any working directory; use absolute paths to
store data elsewhere. Real organisation IDs and all secrets stay out of Git; the database,
browser profile, exports and backups all live under the git-ignored `sync/runtime/`.

| Section | Setting | Meaning |
|---|---|---|
| `[portal]` | `organisation_id`, `api_base`, `[portal.paths]` | Endpoint templates (the trailing `/` on the project export path is intentional) |
| `[response_roots]` | `proposals`, `projects` | JSON path of the record list in each export |
| `[database]` | `path` | SQLite file; keep it on a local disk, not a OneDrive/SharePoint-synced folder |
| `[acquisition]` | `browser_profile`, `browser_channel`, `timeout_seconds`, `interactive_timeout_seconds` | Persistent browser profile, optional installed browser (e.g. `chrome`), wait times |
| `[import]` | `retain_raw_exports`, `min_records`, `shrink_ratio` | Raw payload storage (off by default) and quarantine thresholds |

## Usage

All commands accept `-c <config>`. Examples assume the venv is active.

```bash
portal-sync doctor        # check config, endpoints, database, optional deps
portal-sync db upgrade    # create / migrate the database (Alembic)
```

### Fetch from the portal (live browser)

```bash
portal-sync auth login                     # optional: open the profile only to log in
portal-sync fetch --entity all --dry-run   # fetch + validate, write nothing
portal-sync fetch --entity all             # fetch + import
portal-sync fetch --entity proposals       # only one list
portal-sync fetch --entity all --auto      # you log in; the tool clicks Download > Download Json
```

**How `--auto` works.** Opening the export API URLs directly returns HTTP 401 even after
login (verified): the API also needs a header that the portal's own scripts add (guide
§3.1), and this tool deliberately never copies it. So `--auto` drives the portal's own
pages instead, the same way you do by hand (recorded with `auth discover`):

1. you log in and press Enter in the terminal;
2. it opens `…/screen/myarea/organisations/<org>/proposals`, clicks the button named
   **Download**, then the menu item **Download Json**, and does the same on the projects page;
3. the portal's page calls the export API itself; the response is captured with the same
   strict matcher and validation as in manual mode.

Controls are found by accessible role and exact name (configurable under `[portal.ui]`),
not by generated CSS classes. If a control is missing or the API rejects the call, the
failing step is named and the run falls back to the manual flow in the same window.
Because the login sets up the session per browser tab, the automation reuses the tab you
logged in with.

A visible browser window opens on the portal using the persistent profile in
`acquisition.browser_profile`. Log in with EU Login, select your organisation and click
the **export** action of the organisation-wide proposal and/or project list. The tool
waits for the exact export endpoints, checks status, content type and JSON structure,
and imports the result; it stops waiting when everything requested is captured, the
window is closed, or `interactive_timeout_seconds` has passed. A login page, access
denial or failed export changes nothing. If one list succeeds and the other fails, the
run ends as `partial_success` with a non-zero exit code. When nothing matches, a
sanitised list of the API calls seen (method, status, path with the organisation id
masked, query *keys* only) is printed to help diagnose a changed endpoint.
The browser profile holds your session and must be treated as a secret.


#### Discovery mode (to build UI automation)

```bash
portal-sync auth discover        # writes sync/runtime/discovery/portal_flow.json (mode 0600)
```

Opens the same browser profile and records, while you click through to the exports by
hand: clicks (control tag, id, role, test-id attributes, labels), page navigations,
API calls (method, status, sanitised URL, whether it was an exact export match) and the
visible controls after each step. It records **no** response bodies, headers, cookies,
tokens, form values or text inside table rows, drops URL query values and masks the
organisation id. Clicks and controls on login pages are never recorded, and URL fragments
that are not plain routes (OAuth `#id_token=…`) are dropped. Review the file before sharing
it; `python scripts/scrub_recording.py <file>` removes such data from older recordings. Clicking is only automated once
selectors have been verified against such a recording.

### Data explorer (local web UI)

```bash
python -m pip install -e '.[ui]'
portal-sync ui            # opens http://127.0.0.1:8765/ (port: [ui].port)
```

Browse **Proposals** and **Projects**, filter them and download exactly what you see:

- **Filters:** free-text search (title, acronym, numbers, call, topic, partner name or PIC);
  multi-select with live counts (status, phase, programme, funding scheme, our role, whether
  the record was in the latest import); contains filters for call, topic and their titles; ranges for dates, money,
  duration and partner count. Blank values are selectable as `(blank)`; zero is a value, not
  blank. Active filters appear as removable chips.
- **Table:** sortable columns, column picker, paging, and a detail drawer per record with
  its partners (your own organisation highlighted) and the version history. Note: the
  portal's proposal export lists only one partner entry per proposal, so for proposals the
  consortium size is available ("Partners") but not its members.
- **Export:** *Export N filtered rows (.xlsx)* downloads **all** rows matching the filters
  (not just the current page), with the visible columns and sort order, real Excel numbers
  and dates, text cells forced to literal text, and a `Filter` sheet documenting the filters,
  row count, import freshness and time zone. This is an ad-hoc export; it does not touch the
  checkpointed `export excel` snapshot/delta state.
- **State in the URL:** the address bar holds the complete filter state, so a view can be
  bookmarked or shared (it contains filter values, never records).
- **Safety:** read-only database connection, bound to `127.0.0.1` only, `Host` header
  checked (DNS-rebinding protection), no write endpoints, strict content-security policy,
  invalid filter parameters are rejected with an error instead of being ignored.
- **Call, topic, programme and funding scheme** arrive from the portal as objects (code,
  title, internal ids). The explorer and both Excel exports split them into a short code
  column (`Call`, `Topic`, `Programme`, `Funding scheme`) and a readable title column
  (`Call title`, `Topic title`, `Programme name`, `Funding scheme name`); the title columns
  are hidden by default (enable them under *Columns*). Internal ids and class markers are
  not shown. Code and title can be filtered separately, and the search box matches both.
- **Semantics worth knowing:** dates are stored by the portal as timestamps and shown/filtered
  as calendar days in `[ui].timezone` (default `Europe/Brussels`); "Our role" and "Our
  total cost/EC contribution" come from the partner row whose PIC equals
  `portal.organisation_id`; entity-level `Total cost` is the portal's figure for the whole
  record (consortium level for most projects, but not for all — see `progress.md`).

After upgrading from an older version run `portal-sync db upgrade` (done automatically by
`ui`) and, once, `portal-sync db rebuild-partners` to fill the partner details from the
retained payloads.

### Import from a JSON file (offline)

```bash
portal-sync import-json --entity proposals --file tests/fixtures/proposals.json --dry-run
portal-sync import-json --entity proposals --file tests/fixtures/proposals.json
portal-sync import-json --entity projects  --file tests/fixtures/projects.json
portal-sync changes <run-id>    # change events recorded by an import run
```

`--dry-run` never modifies business data. The fixtures are synthetic.

### Excel

```bash
portal-sync export excel runtime/export/snapshot.xlsx --mode snapshot
portal-sync export excel runtime/export/delta.xlsx    --mode delta
```

Run a snapshot once before the first delta. Only the built-in `standard` profile exists.

### Backup and restore

```bash
portal-sync backup     runtime/backup/portal.sqlite3
portal-sync db restore runtime/backup/portal.sqlite3
```

Both verify integrity and replace files atomically. Run only one writing process per
database.

## Layout

```
sync/
├── pyproject.toml
├── config.example.toml
├── scripts/                # helper scripts
├── runtime/                # local data: config, database, browser profile (git-ignored)
├── tests/                  # tests; tests/fixtures = synthetic JSON envelopes
└── src/portal_sync/
    ├── acquisition/        # browser (live fetch), json_file (offline)
    ├── domain/             # entity types, identity, normalisation, hashing, field mapping
    ├── persistence/        # SQLAlchemy models, database lifecycle, Alembic migrations
    ├── services/           # parser, delta, importer, ingest pipeline, reports
    ├── adapters/           # Excel snapshot/delta, filtered Excel export (Lists later)
    ├── web/                # local read-only explorer (FastAPI + static UI)
    ├── config.py
    ├── errors.py           # error classes with distinct CLI exit codes
    └── cli.py
```

## Development

```bash
python -m pytest          # run from sync/
python -m ruff check .
```

Tests use synthetic fixtures only. Never commit HAR files, tokens or real project data.

## Known limitations

- The portal API is not a documented public interface; endpoints and fields may change.
  Unexpected structures stop the import instead of being guessed.
- Source identity (`internalId → businessIdentifier → number`) and the definition of
  "running" projects still need business confirmation (guide §15).
- Unattended login is not supported by design; fetching needs a human in the browser.
