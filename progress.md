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
| 7 | Browser retrieval, exact endpoint match (§8) | ✅ assisted live capture verified end-to-end (real import + repeat idempotent); direct URL navigation verified NOT possible (401); UI click automation (`fetch --auto`) built from the discovery recording, awaiting first live run |
| 8 | Restart, scheduling, error notification | ⬜ not started |
| 9 | Microsoft Lists read → dry-run → write (§11) | ⏳ schema scaffolded; worker not started |
| 10 | Bidirectional fields / direct HTTP adapter | ⬜ not started |

Legend: ✅ done, ⏳ scaffolded/in progress, ⬜ not started.

## What is implemented and verified

- **Config** (`config.py`): Pydantic + TOML, URL templates render correct
  endpoints (trailing slash on project-export preserved), `[import]` mapped via
  the `import` alias.
- **Domain** (`domain/`): `EntityType`, candidate identity resolution
  (`internalId → businessIdentifier → number`), canonical normalizer
  `canonical-v1` (sorted keys, order-insensitive partner/tag lists, normalized
  decimals/dates) + SHA-256.
- **Persistence** (`persistence/`): business tables `proposals`/`projects`,
  partner tables, separate annotation tables, `proposal_project_links`,
  `import_runs`/`import_batches`/`staging_records`/`change_events`/
  `record_presence`/`record_observations`, and the §11 sync tables
  (`sync_targets`, `sync_links`, `sync_cursors`, `sync_outbox`,
  `sync_conflicts`) plus `export_runs`/`excel_export_states`. FK per connection
  (`PRAGMA foreign_keys=ON`), Alembic migrations, backup via SQLite
  online-backup API with integrity check, restore via verified atomic replace.
- **Services** (`services/`): envelope parser (schema error instead of silent
  empty import), delta decision, offline importer with all-or-nothing identity
  validation, partner persistence, unknown-field reporting, quarantine guard for
  empty/heavily-shortened exports, conditional UPSERT semantics, presence
  tracking (missing ≠ delete), change events.
- **Acquisition** (`acquisition/`): `json_file` offline adapter; `browser`
  scaffold with the §8 `matches_export`/`capture_export` pattern and lazy
  `playwright` detection.
- **Excel adapter** (`adapters/excel.py`): formula-safe text-only snapshot and
  checkpointed delta with `Changes` sheet, org-scoped, temp-file + atomic
  replace.
- **CLI** (`cli.py`): `doctor`, `db upgrade/backup/restore`, `backup`,
  `import-json`, `changes`, `export excel --mode snapshot|delta`, plus
  `auth login`/`fetch`/`sync` stubs.

## Test results

- `pytest`: **59 passed** (incl. 18 browser-capture tests with a real-Chromium
  event replay and 5 normalizer/actions tests; earlier list follows: idempotency, key/partner order invariance, decimal
  normalization, single-field change → exactly one version, schema error,
  all-or-nothing duplicate/missing identity handling, partner persistence,
  unknown-field reporting, valid staging, empty/shortened export quarantine,
  annotation preservation, not-seen ≠ delete, dry-run writes nothing, unique
  constraint, fresh and legacy Alembic upgrades, backup/restore, config,
  formula-safe/scoped Excel snapshots, snapshot-gated deltas, latest-state
  delta + change report, and empty repeat delta).
- `ruff check src tests`: **clean**.

## Design changes (session 2, 2026-12-09)

An audit of the code against the guide found gaps; the guide, config example
and README were updated accordingly:

1. **Config bug**: `config.example.toml` (and guide §4) nested
   `[portal.response_roots]`, but `AppConfig` reads a top-level
   `[response_roots]`, so custom roots were silently ignored. Fixed in both;
   regression test added.
2. **Batch validation is all-or-nothing** (guide §6.2): a missing or duplicate
   identity now raises `SourceValidationError` (exit code 23) *before* any write.
   Previously valid rows of the same batch were committed and the bad ones only
   counted. Both duplicates are rejected (not "first wins").
3. **Partners are persisted**: `proposal_partners`/`project_partners` were never
   written. They are now replaced together with their parent entity, only when
   its business hash changes. Non-list or non-object partner structures raise
   `SourceSchemaChangedError`.
4. **Unknown fields are reported** in the run output; valid records are written
   to `staging_records`.
5. **Alembic migrations** replace `create_all`: baseline `0001`, `0002` adds
   `export_runs` and `excel_export_states`. Pre-Alembic databases are stamped
   at `0001` only if they contain the complete known baseline table set;
   unknown non-empty schemas are refused.
6. **Backup/restore hardened**: write to a temp file, `PRAGMA integrity_check`,
   then atomic replace; backup onto the source path is rejected.
7. **Excel delta design** (guide §10): per-profile + organisation
   `excel_export_states` store a hash over the *exported columns* and the
   confirmed version. A delta needs a prior successful snapshot, contains the
   latest state of each differing entity and a `Changes` sheet. Every non-empty
   cell is forced to text (formula-injection safe). Unknown profiles are an
   error. File replace and SQLite commit are not atomic; on a crash between
   them the next delta repeats rows rather than skipping them.

## Browser fetch (session 3)

Implemented `portal-sync fetch --entity all|proposals|projects [--dry-run]` and
`auth login`: a visible Chromium window with a persistent profile; the human logs
in, selects the organisation and clicks the export buttons. `ExportCapture`
matches only the exact export URLs (method, host, path, query, project trailing
`/`), classifies login HTML / 401 (retryable), 403 (terminal), other HTTP errors,
unreadable JSON and non-object JSON, never touches tokens/cookies/headers, and
prints a sanitised list of observed API calls (org id masked, query keys only)
when nothing matches. `fetch` and `import-json` share `services/ingest.py`.
UI clicking is intentionally not automated (DOM unverified).

### Live test 1 (dry run, real portal)

- Both exports were captured on the first attempt through the exact endpoint
  matchers (so the documented URL schemata are confirmed).
- proposals: 2038 received / 2038 valid / 0 blocked (no missing or duplicate
  identities with `internalId` priority); projects: 446 / 446 / 0 blocked.
- Dry run wrote nothing.
- Unknown source fields (not in the guide's field list):
  - proposals: `actions, draftId, iamProgramAbbreviation, iamRdg,
    odsInternalType, owningSystem, source, subFundingScheme`
  - projects: `actions, dg, iamProgramAbbreviation, iamRdg,
    minidashboardMessagesCount, odsInternalType, source, subFundingScheme`

### Design change from the live test

- `actions` looks like per-session UI state (guide §7: exclude UI actions). It
  was part of the hash and could have produced a new record version on every
  run. The normalizer (`canonical-v2`) now drops the top-level `actions` key
  before hashing; nested keys with that name are still hashed. Tests added.
- Other unknown fields (e.g. `minidashboardMessagesCount`, `source`) are still
  hashed because it is unknown whether they are volatile. Rule: do not guess —
  verify with data. With `retain_raw_exports = true`, change events now list
  `source:<key>` for each differing top-level source field, so the next real
  import shows exactly which fields cause updates.
- Normalizer version bump: records imported with `canonical-v1` would be seen as
  changed once. No data had been imported, so no migration was needed. For
  future version bumps a controlled re-hash migration is still open (§13).

### UI automation: discovery first (session 3)

Request: automate the clicks after login. The portal's DOM is unknown, so
selectors would be guesses; the guide also lists the UI navigation as untested.
Decision: build a recorder first (`portal-sync auth discover`, modules
`acquisition/discover.py`, `discover_js.py`). It writes a masked timeline of
clicks, navigations, API calls (exact export matches flagged) and visible
controls to `runtime/discovery/portal_flow.json` (0600). Privacy rules, tested
in real Chromium: no table-row text, no form values, no query values, no bodies
or headers, organisation id masked. Next: run it once, review/share the file,
then implement `fetch --auto` with verified selectors and a fallback to the
manual flow.

### URL-based automation: `fetch --auto` (session 3)

Idea from the user: after login, navigate directly to the export URLs instead of
clicking. Implemented as opt-in `portal-sync fetch --auto`: log in manually, press
Enter, a second tab opens each exact export URL; the same `ExportCapture`
validation applies; failures are reported per export immediately (no waiting for
the full timeout) and the run falls back to the manual flow in the same window.
No tokens/headers are read or replayed. Unit/Chromium-mock tests cover success,
login page, 401, tab cleanup, Enter/EOF/closed-window handling (29 browser tests).

**Live result (verified): direct URL navigation does NOT work.** After a normal
EU Login, opening either exact export URL in the logged-in browser returned
HTTP 401 for both proposals and projects, and the run fell back to the manual
flow, which then imported fine. This confirms guide §3.1: the API needs the
`Authorization-Propagation` header that the portal's own JavaScript adds; session
cookies alone are not enough. Consequences:
- `fetch --auto` stays in the code only as a documented, harmless probe (it fails
  fast with a clear message and falls back to manual); manual `fetch` remains the
  working path.
- Reading the header from the browser and replaying it is deliberately not done
  (guide §3.3: no token extraction/replay).
- Remaining automation route: let the *portal's own page* make the call. Two
  possibilities for `auth discover` to answer: (a) the export fires on loading a
  portal page URL (then navigating to that portal URL is enough), or (b) it needs
  a click on a specific control (then click automation with verified selectors).

### Click automation from the discovery recording (session 3)

`runtime/discovery/portal_flow.json` (126 events) shows the flow, which was
confirmed by the matched export responses in the same recording:

1. Organisations overview (`…/screen/myarea/organisations`) → card dropdown
   (icon-only button) → menu item **"View proposals"** → route
   `…/organisations/<org>/proposals` (the UI route uses the same path scheme as
   the API).
2. On that page: button **"Download"** → menu item **"Download Json"** → the
   portal's page itself calls `GET …/organisations/<org>/proposals/export` (200).
3. Tab **"Projects"** → route `…/organisations/<org>/projects` → button
   **"Download"** → menu item **"Download Json"** → `GET …/projects/export/` (200).
   Both pages first call the plain list endpoints (`…/proposals`, `…/projects`).

Design decisions:
- Because the UI route equals `…/organisations/{organisation_id}/<entity>`, the
  overview, dropdown and tab clicks are unnecessary: `fetch --auto` goes
  straight to the two list pages and presses **Download → Download Json**. This
  answers the earlier question (a): a portal page URL *is* enough; only the
  Download menu needs a click.
- Controls are located by accessible role + exact name (`get_by_role`), not by
  the generated `ng-tns-c…` classes, which change between builds. Names and
  routes live in `[portal.ui]` (config) so a wording change needs no code change.
- The automation reuses the tab the user logged in with (session tokens are
  per tab); every failed step is named, and the run falls back to manual mode.
- No header/token is read or replayed: the portal's own page makes the call.

**Privacy incident found while reviewing the recording (fixed):** the OAuth
redirect after login contains `#id_token=…` in the URL fragment; the recorder kept
the fragment, so a full ID token (JWT) was written into the file, and a click on
the login page recorded an account label. Both are fixed: only route-like
fragments (`#/…`) are kept, and clicks/controls on any non-portal host are never
recorded. The existing file was scrubbed in place
(`scripts/scrub_recording.py`; verified `eyJ`/`id_token` count 0) and is 0600
inside git-ignored `runtime/`. **Not fixed / your call:** the same token remains
in Chromium's disk cache inside `runtime/browser_profile/`, and the recording was
read in this session. The token is short-lived (5 min–3 h per the portal), so
risk is low, but treat the profile as a secret and consider re-logging in /
deleting the profile if you want it gone.

Verification: 4 Chromium tests against a fake portal with the real control
structure (button "Download" → menuitem "Download Json" → fetch of the export
URL) cover success on both pages, a missing control (no hang), an almost-matching
menu name (rejected: exact), and API rejection after the click. **Not verified:**
the real portal. First live run: `portal-sync fetch --entity all --auto --dry-run`.
Possible live issues: the page may need longer than 30 s to render the table
(raise `step_timeout_seconds`), or the Download button may be disabled until the
list has loaded.

### Live test 2 (real imports, repeat, Excel)

Facts read from the local database (metadata/counts only, no project content):
- Real baseline import: 2038 proposals + 446 projects, version 1, 0 blocked.
- Repeat import ~2 minutes later with `retain_raw_exports = true`: 0 new,
  0 changed, 2038 / 446 unchanged → idempotency holds on live data. Limit: the two
  runs were only minutes apart, so slowly changing volatile fields (counters,
  timestamps) are not ruled out; keep watching `source:<key>` change events.
- A third run (the `--auto` fallback dry run) was again fully unchanged.
- Excel snapshot written: 2038 proposal rows + 446 project rows, 13 columns each.
- Partners stored: 5141 project partners, 2038 proposal partners.

Observations to resolve (not guessed at):
1. **Export content is not identical between triggers.** The very first dry run did
   not list `projectPartnerRole` among the unknown project fields; every project
   stored from the baseline import (16:54) contains it, and the latest dry run lists
   it. So the projects export gained a field between triggers (different view,
   filter, or portal behaviour — cause unknown). If the field set can vary with how
   the export is triggered, hashes will flip between variants and cause spurious
   versions. Mitigation: always trigger the same organisation-wide export; any such
   flip will show as `source:projectPartnerRole` in `changes`.
2. **Exactly 2038 proposal partner rows for 2038 proposals** (one each). This is
   consistent with the organisation-wide proposal export listing only the own
   organisation's participation per proposal, not the full consortium — unverified.
   It matters for the open §15 decision on consortium vs. organisation-level data;
   check one proposal's partner list in the UI against the stored row before
   building partner-based reports.
3. Unknown fields now: proposals `actions, draftId, iamProgramAbbreviation, iamRdg,
   odsInternalType, owningSystem, source, subFundingScheme`; projects `actions, dg,
   iamProgramAbbreviation, iamRdg, minidashboardMessagesCount, odsInternalType,
   projectPartnerRole, source, subFundingScheme`.

### Next live steps

1. Run `portal-sync fetch --entity all` once for real (writes the baseline).
2. Run it again (use `retain_raw_exports = true` for this check): expect
   `changed: 0`. Any change events with `source:<key>` identify volatile fields
   that must be added to the exclusion list.
3. Export an Excel snapshot and inspect it.

Notes: fields in unknown list (`dg`, `subFundingScheme`, `draftId`, …) are
stored only inside the hash, not in columns/payload unless
`retain_raw_exports` is on — decide which should become columns (Excel/Lists
mapping, §15).

## End-to-end CLI smoke test

Run against a temporary config/database in `/tmp` (not committed):

- `db upgrade` → schema ready at revision `0002`.
- `import-json` proposals → 2 new; identical second run → 0 new / 2 unchanged.
- `import-json` projects → 1 new.
- `export excel … --mode snapshot` → 3 rows (Proposals 2, Projects 1).
- `export excel … --mode delta` → 0 rows, sheets Proposals/Projects/Changes.
- `backup` then `db restore` → `PRAGMA integrity_check` = ok, counts intact
  (proposals 2, projects 1, partners 2+2, staging 5, export_runs 2).
- Built wheel contains the migration scripts and `script.py.mako`.

## Key decisions

- Language/stack per guide §4 (Python 3.11, pydantic, SQLAlchemy 2.0, typer,
  openpyxl, alembic). `playwright` imported lazily; `httpx`/`msal` reserved for
  later adapters.
- IDs stored as TEXT (UUID); timestamps as ISO-8601 UTC; monetary values as
  decimal TEXT (currency deferred to §15 clarification).
- `source_key` candidate priority is `internalId → businessIdentifier →
  number` (the earlier note listing `number` second was wrong); validated
  non-empty + unique per batch; needs confirmation before production.
- `allow_physical_deletes=false`: absent records recorded in
  `record_presence`, never physically deleted; empty/shortened exports abort.
- `db upgrade` runs Alembic migrations; schema changes need a new revision.

## Known limitations

- Only the built-in `standard` Excel profile exists; column mapping/filter
  config is not yet configurable.
- `allow_physical_deletes` is configuration only; no deletion code exists.
- Partner identity candidates (`internalId`, `organisationId`, `partnerId`,
  `pic`, `id`) are guesses until verified against real data (§2.6, §15).
- Browser acquisition and Microsoft Lists remain unimplemented; the browser UI
  selectors cannot be derived from the documentation and need a live, approved
  session.
- Local dev venv: Python 3.11 at `.venv` (git-ignored).

## Open decisions for production (§15)

- Stable source identity per entity type.
- "Laufend" status/date rules.
- Business financial/partner mapping.
- Provenance/field ownership of legacy data.
- Concrete Lists/Excel mappings.
- Runtime location, login responsibility, access rights.
- Retention/deletion/conflict rules.

## Next steps

1. Bootstrap importer for legacy Excel/Lists data and safe linking (§9).
2. Configurable Excel profiles (columns, filters, "laufend" rule once decided).
3. Browser UI navigation + `fetch` implementation (§8), then live verification
   with a manually authorised session.
4. Restart/scheduling + failure notification (§8/§12).
5. Microsoft Lists worker (read → dry-run → one-way write, outbox, cursors).
