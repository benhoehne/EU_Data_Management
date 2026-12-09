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

The full design is in
[`entwicklungsleitfaden_portal_sqlite_sync_v1_1.md`](entwicklungsleitfaden_portal_sqlite_sync_v1_1.md)
(German). Status and decisions are tracked in [`progress.md`](progress.md).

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
- **Exports to Excel**: a full snapshot, or a delta with only what changed since the
  last export plus a `Changes` sheet. All cells are text, so IDs and formula-like values
  stay literal.
- **Backs up** the database via the SQLite online-backup API and verifies restores.

Not implemented yet: legacy-data bootstrap import, configurable Excel columns,
scheduling and Microsoft Lists sync (see `progress.md`).

## Setup

Requires Python 3.11+.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
# only for live fetching from the portal:
python -m pip install -e '.[browser]'
python -m playwright install chromium
```

### Configuration

```bash
mkdir -p runtime
cp config.example.toml runtime/config.toml   # runtime/ is git-ignored
```

Set `portal.organisation_id` in `runtime/config.toml`. Config lookup order: `-c <file>`,
`$PORTAL_SYNC_CONFIG`, `./runtime/config.toml`, `./config.toml`, `./config.example.toml`. Real organisation IDs
and all secrets stay out of Git; the database, browser profile, exports and backups all
live under the git-ignored `runtime/`.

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
portal-sync auth discover        # writes runtime/discovery/portal_flow.json (mode 0600)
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
src/portal_sync/
├── acquisition/   # browser (live fetch), json_file (offline)
├── domain/        # entity types, identity, normalisation, hashing, field mapping
├── persistence/   # SQLAlchemy models, database lifecycle, Alembic migrations
├── services/      # parser, delta, importer, ingest pipeline, reports
├── adapters/      # Excel (Microsoft Lists later)
├── config.py
├── errors.py      # error classes with distinct CLI exit codes
└── cli.py
tests/fixtures/    # synthetic JSON envelopes
```

## Development

```bash
python -m pytest
python -m ruff check src tests
```

Tests use synthetic fixtures only. Never commit HAR files, tokens or real project data.

## Known limitations

- The portal API is not a documented public interface; endpoints and fields may change.
  Unexpected structures stop the import instead of being guessed.
- Source identity (`internalId → businessIdentifier → number`) and the definition of
  "running" projects still need business confirmation (guide §15).
- Unattended login is not supported by design; fetching needs a human in the browser.
