# Progress: EU Funding & Tenders Portal → SQLite → Excel / Microsoft Lists

Work log for the implementation of
`entwicklungsleitfaden_portal_sqlite_sync_v1_1.md`.

> **Since 2026-12-10 the forward plan is [`docs/entwicklungsplan_v2.md`](docs/entwicklungsplan_v2.md)**
> (two products: *EU Data Sync* in Python and *EU Data Explorer* in Rust/Tauri, with steps,
> breakpoints, decision points and gateways). The table below covers the v1.1 guide; new work is
> tracked against the v2 step IDs (0.x, P0, A1–A8, B0–B8) in the section "Plan v2 status".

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

### Data explorer UI (session 4)

`portal-sync ui` → local read-only web UI (FastAPI + dependency-free static JS/CSS,
`pip install -e '.[ui]'`), bound to 127.0.0.1, strict Host check, read-only SQLite
(`mode=ro`), CSP `script-src 'self'`, no write endpoints, no `innerHTML`. Modules:
`services/explore.py` (whitelisted columns, bound parameters, facets, paging),
`adapters/excel_query.py` (filtered export), `web/app.py`, `web/static/*`.

Design decisions, each driven by what the real data looks like (checked on the live DB,
shapes/counts only):
- **Dates** are epoch-ms text; shown/filtered as calendar days in `[ui].timezone`
  (Europe/Brussels). Start dates sit at 22:00/23:00 UTC = local midnight, so UTC day
  logic would be off by one — covered by tests (local midnight inside its own day,
  23:30 UTC rolling into the next local day).
- **Money** is decimal text; compared as REAL, never as text; `0` is a value, NULL is
  blank (82 projects have total cost 0).
- **Status/phase** contain a literal `' '` for 304 proposals → treated as `(blank)`.
- **Programme/funding scheme** are stored as the portal's classification JSON → the
  UI uses the `abbreviation` (`HORIZON`, `HORIZON-RIA`).
- **Filters never get ignored:** unknown/malformed params → HTTP 400 and a visible error,
  so a typo cannot silently widen an export. Export refuses > 100 000 rows.
- Facet counts respect all *other* active filters; selected values with 0 hits stay visible.
- Export = all filtered rows (not the page) + `Filter` sheet (filters, row count, import
  freshness, time zone); real numbers/dates, literal text for strings (formula-safe).
  It is an ad-hoc export: no checkpoint state, independent of `export excel`.

Prerequisite fixed on the way — **partner rows were mapped wrongly**: the real structure
is `organisation.pic / legalName / address.country`, `partnerRole`,
`partnerProjectStatus`; my earlier mapping read flat keys, so `name`/`role` were NULL on
all 7 179 rows and `source_key` was the partner-internal id (NULL for proposals). Now
mapped (migration `0003` adds status/country/money columns); `db rebuild-partners`
re-derived all rows from retained payloads without touching hashes/versions (backup taken
first: `runtime/backup/before_partner_rebuild.sqlite3`). Needs `retain_raw_exports`,
which is on, so no re-fetch was needed.

New facts about the data (from the DB, to be confirmed with the business side):
- **We appear in 2033 of 2038 proposals and 444 of 446 projects** as a partner (PIC match),
  never twice per record. Our roles: proposals COORDINATOR 883 / BENEFICIARY 1056 /
  ASSOCIATED 94; projects COORDINATOR 152 / BENEFICIARY 292. 5 proposals and 2 projects
  have no row for us → `Our role = (blank)`.
- **The proposal export lists only ONE partner row per proposal** (2038 rows for 2038
  proposals, max 1 per proposal) although 1327 proposals report `numberOfPartners > 1`
  (the portal's own count; mapped to the "Partners" column). For 2033 proposals that one row
  is our own organisation; for 5 it is another PIC. So for proposals the drawer shows our
  participation only, never the consortium. Projects, in contrast, list the whole
  consortium (up to 155 partners per project, 5141 rows for 446 projects).
  (An intermediate note in this log claiming the proposal export holds full consortium
  lists was wrong and has been corrected here.)
- **Entity `totalCost` is not uniformly the consortium sum.** For projects: 262 equal the
  sum of all partner shares, 91 are single-partner records, **93 match neither**; for
  proposals 1009 are ambiguous and 547 have no cost at all. Hence the UI shows entity
  cost *and* "Our total cost / Our EC contribution" (from our partner row) as separate
  columns instead of pretending one number is authoritative. Open §15 decision.
- Not in the export (so not available as columns): project `end_date`,
  `effective_closure_date`, `summary`, keywords are all NULL/empty for all 446 projects
  (columns exist but are hidden by default); `number_of_partners` is NULL on projects →
  the UI offers "Partners (listed)" counted from partner rows instead.

Verification: 73 new tests (query layer incl. org isolation, local-day boundaries, blank
vs 0, wildcard escaping, SQL-injection attempt, facets, stable paging, invalid params,
FastAPI endpoints, host-header/CSP/read-only checks, path traversal, export content +
formula safety, partner rebuild) — whole suite green, ruff clean. End-to-end in real
Chromium against a copy of the real database: load 2 038 rows, tick a status facet →
958 rows + chip + URL state, export download = 958 data rows with Filter sheet, sort,
detail drawer with partners, tab switch, reload restores state, bad URL state shows an
error box. **Not verified:** usability with a human (layout on small screens, column
widths); first-time experience of `portal-sync ui` outside the test harness.

### Call/topic sub-fields (session 4, from the user's screenshots)

The screenshots showed raw JSON in the **Call** and **Topic** columns. Cause: the portal
sends `call` and `topic` as classification objects exactly like `program` and
`fundingScheme` (`abbreviation, description, id, classId, context`), but only the latter
two had been unwrapped. Checked on the live DB: in all 2038 proposals / 446 projects the
values are objects of that one shape (NULL: topic on 3 proposals / 141 projects, funding
scheme on 9 projects); `abbreviation` and `description` are never empty; one abbreviation
never maps to two descriptions (so the code is a safe filter key); `context` equals the
programme in all but 3 projects (not exposed).

What changed:
- New columns `Call title`, `Topic title`, `Programme name`, `Funding scheme name`
  (hidden by default); `Call`/`Topic` show the code only. `id`/`classId`/`context` are
  deliberately not exposed (internal markers).
- Filters: code and title are separate `contains` filters; free-text search covers both.
  Before this fix, the call/topic filters and the search matched against the JSON text, so
  e.g. searching for "classId" or "description" returned every record - now covered by tests.
- One extraction rule, two implementations: `domain/classification.py` (Python, used by the
  checkpointed Excel export) and `services/explore.classification_expr` (SQL, used by the
  explorer). A test feeds 16 odd values (blank, plain text, numbers, arrays, invalid JSON,
  booleans, nested objects) through both and requires identical results; on the real
  database they agree on all 2 484 records x 8 columns (0 mismatches).
- Plain-text (non-JSON) values are treated as the code itself, never guessed otherwise.
- The checkpointed `export excel` snapshot/delta had the same raw-JSON flaw (programme and
  call as JSON text) and also wrote project start dates as raw epoch milliseconds. It now
  writes code + title columns and `YYYY-MM-DD` (UTC day) dates. **Side effect:** the Excel
  delta hash covers these exported values, so the first delta after this upgrade lists
  every entity once (their exported representation changed). Run a fresh `--mode snapshot`
  first to avoid that.
- Layout: text columns no longer break mid-word, the title columns get a minimum width.

Verification: 114 tests green (7 new), ruff clean; real-Chromium run on a copy of the real
database: no JSON-looking cell in the table, "Call title contains synergy" -> 9 of 446
projects, drawer shows Call/Call title/Topic/Topic title, Excel download has the same
split columns and a Filter sheet entry; no JS errors.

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
2. **Exactly 2038 proposal partner rows for 2038 proposals** (one each) — confirmed after
   fixing the partner mapping: the proposal export carries only one partner entry per
   proposal (ours in 2033 cases) while `numberOfPartners` gives the consortium size. The
   consortium composition of proposals is therefore not in this export. Open question for
   §15: whether another endpoint/field provides it.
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

## Plan v2 status

Handover / next session: `docs/handover.md`.


| Step | Status | Note |
|---|---|---|
| Plan v2.1 written | ✅ 2026-12-10 | `entwicklungsplan_v2.md` |
| 0.1 Clean baseline | ✅ 2026-12-10 | See "Step 0.1 result" below. Guide v1.1 restored (`git restore`); it moves to `docs/` in step 0.2 |
| D0 Repository layout | ✅ 2026-12-10 | Monorepo; `runtime/` + config moved into `sync/` (owner decision) |
| 0.2 Repo split + CI | ✅ 2026-12-10 (CI not yet run on GitHub) | See "Step 0.2 result" below; G0 needs the first green CI run |
| P0.1 Prototype app + Python publisher | ✅ 2026-12-10 (built and tested locally; CI not yet run) | See "Step P0.1 result" below |
| P0.2 Automated checks | ✅ written, CI not yet run | static gate + installer check; unit tests green locally |
| P0.3 Pilot device matrix | 🛑 **open – owner** (Win 11 partly done; macOS checks **deferred by owner 2026-12-11**: the Mac app is used only by the owner for now) | `docs/windows-deployment.md` §4; then gateway G-P0. **Win 10 out of scope** (no device left, out of support) – decided 2026-12-10 |
| A1 Identity measurement | ⏳ code done 2026-12-11 (`identity-report`, `docs/status/A1.md`) | 🛑 needs `retain_raw_exports = true` + weekly fetches across a submission deadline; then D1 / G1 |
| A2 Alias identity (`0004`) | ✅ 2026-12-11 (`docs/status/A2.md`) | `draftId` linking is a switch `[identity] link_by_draft_id`, **off** until D1 |
| A3 PI matching, merges, CLI (`0007`) | ✅ 2026-12-11 (`docs/status/A3.md`) | thresholds provisional until G2 |
| Identity backlog | ✅ 2026-12-11 (`docs/status/identity-backlog.md`) | deterministic `choose_survivor`; identical PI row removed from the absorbed record (kept in `merge_log` for undo); **owner decision: absorbed records keep receiving their own portal updates** (aliases stay with the absorbed record) |
| A4 proposal→project links | ✅ 2026-12-11 | exact `number` |
| A5 Contract (`0005`, `contracts/`) | ✅ 2026-12-11 (`docs/status/A5.md`) | **⛩ G3 passed 2026-12-11: contract v1 frozen** (owner accepted the drafted answers; `docs/status/G3.md`). Snapshot keeps `source_key`, PIC, `source_hash`; `decide_match.base_status` = `open`; manifest schema strict, Rust reader lenient |
| A6 / A8 cycle, publish, recover, status | ✅ 2026-12-11 (`0006`, `docs/status/A6.md`, `docs/operator-runbook.md`) | not tried against a real OneDrive; `recover` no longer bumps versions (G3); no `portal-sync release` command yet (still needed: mirrors a release into shared `releases/`, D7 fallback) |
| B0 Design | ✅ 2026-12-11 (`docs/status/B0.md`, `G-D1.md`) | **⛩ G-D1 passed 2026-12-11**: colours confirmed against the CD manual p. 10; owner: logo bundled, seal as app icon (`explorer/design/brand/`) |
| B2–B4 Rust alignment, query, export | ✅ 2026-12-11 (`docs/status/B3-B4.md`) | parity tests vs Python (96 query cases); acronym-history search not in Rust yet |
| Query backlog | ✅ 2026-12-11 (`docs/status/query-backlog.md`) | Python + Rust: umlaut-insensitive search (lower case, `ß`≠`ss`), acronym-history search (table now published, contract v1.1), number/date user fields sort and range-filter by value, CSV decimal comma by default, merged records 404 in the web UI; 132 parity cases. UI still needs range filters and a CSV-decimal setting |
| End-to-end Python loop (QA) | ✅ 2026-12-11 (`docs/status/e2e.md`) | Python side of G7; fixed alias resolution after merges |
| B1 Svelte shell | ✅ 2026-12-11 (`docs/status/B1.md`) | Svelte 5 + TS + Vite, Vitest; Node in CI; UI never opened in a real window yet; logo integration per brief §10.2 still to do |
| Release automation | ✅ 2026-12-11 | environment `release` + secret; **v0.0.2 released 2026-12-11** (tag on `a438ee6`, owner approved); published assets verified independently (minisign signature, version, sha256/size); first real release with the production key |
| Operator handover (`0008`) | ✅ 2026-12-11 (`docs/status/operator-handover.md`) | **owner decision: operator role on Mac or Windows, never in parallel** (D9); `portal-sync handover export/import`, stale-master guard (exit 35), handed-over machine refuses writes (36) |
| Operator on the Mac | ⏳ 2026-12-11 | fresh master on the Mac: first live `fetch --auto` worked (2040 proposals, 446 projects), `retain_raw_exports = true`; `cycle` published seq 1; candidate generation fixed from ~5 min to 1.8 s (blocking by call). Plan: test the Explorer, later move to Windows via `handover` |
| Brand follow-up | ✅ 2026-12-11 (`docs/status/brand-followup.md`) | app icon = seal on sand squircle; negative logo derived per CD manual p. 6 |
| Ops backlog | ✅ 2026-12-11 (`docs/status/ops-backlog.md`) | `portal-sync release mirror <version>` (D7 fallback; verifies signature, sha256, size before copying to `releases/`; exit 38); `status` shows the hand-over state; run report details under their phase |
| B6 / B6a core | ✅ 2026-12-11 (`docs/status/B6-core.md`) | `explorer-core`: pending queue (offline, retry with same changeset id), typed edits, define/archive field, bulk PI, overlay, reconcile + conflict views, match review (decide/create/undo), PI autocomplete; changesets validated against the JSON schema; parity with the Python ingest. UI part comes with B5/B6 screens |
| v0.0.3 | ✅ 2026-12-11 | tag `v0.0.3` on `6a19b24` (owner approved the release); fixes the macOS folder-dialog freeze (async Tauri commands + CI guard); **released 2026-12-11**, published assets verified (signature, sha256, size); in-app update 0.0.2 → 0.0.3 found and verified, manual replace needed |
| v0.0.4 | ✅ 2026-12-11 | tag `v0.0.4` on `468c5ba`; localisation, B7 packaging, B9 teams backend, macOS in-place update. Two re-runs of failed jobs on the same tag (macOS runner not assigned; Windows installer self-test timing flake, fixed on `main` in `488e53b`). **Released**, published assets verified (signature key id `8F30257548BD49F1`, version, sha256 + size for macOS and Windows; `releases/latest/download/latest.json` serves 0.0.4). 0.0.3 → 0.0.4 is the owner's last manual update |
| v0.0.5 | ✅ 2026-12-11 | tag `v0.0.5` on `b7373c8`; personal fields (B9a), G-D2 polish, resizable columns, copy value/row and Filter by this value. One re-run of the failed Windows check on the same tag (axe scan during a CSS transition; test fixed on `main` in `3b4e1da`). **Released**, assets verified (signature key id `8F30257548BD49F1`, version, sha256 + size for macOS and Windows, tampered copy rejected; `releases/latest/download/latest.json` serves 0.0.5). **First automatic in-place update 0.0.4 → 0.0.5 on the Mac: works, app replaced and restarted, no *Open Anyway*** (owner). Windows in-place update and copy in the packaged app still to test |
| v0.0.6 | ✅ 2026-12-12 | tag `v0.0.6` on `2033835`; column reorder, resizable inspector, call year without grouping, PI-missing export, F6, write guards in `portal-sync`. **Released**, assets verified (signature key id `8F30257548BD49F1`, version, sha256 + size for macOS and Windows, tampered copy rejected; `latest/download/latest.json` serves 0.0.6). Version for the tester pilot (B8) next week; tester sheet `docs/tester-sheet.md` |
| Runbook audit + write guards | ✅ 2026-12-11 (`docs/status/runbook-audit.md`, `docs/status/write-guards.md`) | `docs/operator-runbook.md` matches the CLI (command table, exit codes, troubleshooting); clearer `--help` (Rich ate `[...]`). Every master-writing command now runs the cycle guards 36 → 2 → 35 and never migrates silently (`import-json`, `fetch`, `matches`, `export excel`, `db rebuild-partners`, `handover export`); read-only commands 36 → 2; `db restore` takes the lock, refuses a handed-over master, checks integrity, keeps `.before-restore-*`; `db upgrade`/`handover import`/`recover` print the schema step; `cycle --fetch --auto`; `doctor` exits 2 on missing/unreadable/behind DB; `ui` without its extra exits 2. 52 new tests. Open (owner, low priority): `ui` refusing a handed-over master; locking for `fetch`/`import-json` during a cycle |
| UI polish 2 (owner requests) | ✅ 2026-12-11 (`docs/status/ui-polish-2.md`) | export in PI-missing mode; F6/Shift+F6 pane cycle; sidebar labels one line (K5); `--text-body` removed (K7); compact brand block below 40 rem height (P4); team screenshots regenerated; **column reorder** (drag header, Alt+←/→, saved per view, "Reset columns", exports follow order); **resizable inspector** (separator, 16–40 rem, saved, double-click reset); **call year without thousands separator** (column kind `year`, XLSX format `0`). Vitest 175, e2e 98. On-device: drag feel, Alt+← on WebView2, F6 with VoiceOver/Narrator |
| D19 / B10 edits before the cycle | ⏳ 2026-12-12 (`docs/status/B10-overlay.md`, `docs/status/B10-backend.md`) | **Overlay merged:** apps read other users' sent changesets from `inbox/*/` (read-only, off main thread, cached, caps 1 MiB / 2000 files), show `set_value` on existing fields as "not yet published", peer clashes as "waiting for the operator"; sort/filter/export on published values. **Backend merged:** contract v1.5, value clashes → per-op `held` (changeset `partial`), migration `0011` `held_operations` (published), `portal-sync conflicts list / resolve --keep current|held|--value|--clear`, cycle report line, `reconcile.rs` Verdict::Held; 27 parity fixtures. **B10-finish merged** (`docs/status/B10-finish.md`): app predictor passes all 27 contract cases; own held entries shown as "Waiting for the operator", operator outcome shown once ("Got it"), separate read-only group in Conflicts, no double counting; Vitest 180, e2e 106. Installed 0.0.6 shows a held own edit as cleared: owner to decide `min_app_version` after the pilot updates |
| B11 self-service teams | ✅ merged 2026-12-12 (`docs/status/B11.md`) | D18 changed by the owner: operator creates teams (local `teams.toml`: three teams, the owner's 9 fields → the owner's team), people pick a known name or "New name…" and join one team at a time in Settings. Contract v1.6 `set_team` (no migration, head stays `0011`), ingest in order (join then edit works), `edit_log` `set_member_team`, known names from members + authors, pending join counts for own edits and peer overlay; 19 Python + Rust parity tests (real ingest vs app), Vitest 187, e2e 110. Installed 0.0.6 unaffected. Open (owner): `teams apply` vs self-service (built: file does not re-add people who left; `--remove-missing` = file wins) |
| Release v0.0.7 | ✅ published + verified 2026-12-12 | tag on `00f27e9` (B10 peer overlay + held conflicts, B11 self-service teams); signature (key `8F30257548BD49F1`), version, size + sha256 for macOS and Windows OK, tampered copy rejected, `latest/download` serves 0.0.7. `min_app_version` raised to 0.0.7 in the operator config (owner decision; takes effect with the next `cycle`). |
| Release v0.0.8 | ✅ published + verified 2026-12-12 | tag on `05dc61b` (B12 saved filters, B13 contact columns, B14 team assignment, G-D2 polish); signature, version, size + sha256 for macOS and Windows OK, tampered copy rejected, `latest/download` serves 0.0.8. Found after release: contact columns hidden for users with a saved column choice → fixed on main (add-once for every new default column), next release. Master at `0013`, seq 8 published. |
| G-D2 polish (N1, N3, C5, C6, K4, P3, P5) | ✅ merged 2026-12-12 | conflict-discard undo (8 s, in memory only), inspector hint spacing, macOS Full Screen / Bring All to Front, Windows Alt mnemonics, dark selected-row fill 0.44 + dark accent `#f07983` (owner OK 2026-12-12), lighter dark shadows; device checks: menus. `docs/status/G-D2-polish.md` |
| Weekly operator script | ✅ merged 2026-12-12 | `sync/scripts/weekly.sh` / `weekly.ps1` + `docs/weekly-operator.md`: doctor → confirmed `db upgrade` (with backup) → status → `cycle --fetch --auto` → held conflicts → identity report; log in `sync/runtime/reports/`. 8 tests + shellcheck. Open: one real Windows run of `weekly.ps1` (not parse-checked, no `pwsh` on the Mac); optional guard 36 inside `db upgrade`. `docs/status/weekly-script.md` |
| B12 saved filters | ✅ merged 2026-12-12 | personal, localStorage `savedFilters:v1`; filters + search + sort; one list for all views with a skip notice; rename/overwrite/delete with undo; JSON export/import (async dialogs, 1 MB, strict validation). Device checks: real Save/Open dialogs Mac + Windows, export into the shared folder refused, round trip Mac↔Windows. `docs/status/B12.md` |
| B13 contact person (backend + core + labels) | ✅ merged 2026-12-12 | migration `0012` (`proposal_partners.contact_email/_name/_role`), contract v1.7, derived columns in Python + Rust (projects via linked proposal), parity cases; tested on a copy of the master: 2032 e-mails/names, 2034 roles after `db rebuild-partners`, counts unchanged. 0.0.7 ignores the new columns (checked). Publish approved by the owner 2026-12-12 (`sendContactAuthorized` is an account permission flag, not consent). Master upgraded to `0012`, rebuild + `cycle` done 2026-12-12: seq 7 published with 2032 contact e-mails. Operator: `db upgrade` → `db rebuild-partners` → `cycle`. `docs/status/B13-backend.md` |
| B14 team assignment – backend + core | ✅ merged 2026-12-12 | migration `0013` `record_teams` (tested on a copy of the master: integrity ok, counts unchanged), contract v1.8 op `assign_team` (own changeset files so 0.0.7 peers keep seeing value edits), held via `held_operations`, `portal-sync teams assign`, publish guard 1b, derived columns `assigned_team(_label/_inherited)` in Python + Rust, 31 + 10 parity cases. UI (B14-ui) running. `docs/status/B14-backend.md` |
| B14 team assignment – UI | ✅ merged 2026-12-12 | Team column with badges (6 palette tokens, inherited = outlined), inspector header picker with reasons, bulk "Assign to team…" (context menu, palette, Edit menu), sidebar views My team / Unassigned, 4 languages, user guide section. Checks: Vitest 257, e2e 130. Open for owner: views filter on the published team; export/copy use the team key; no counts in the sidebar views. `docs/status/B14-ui.md` |
| B14a open team assignment rule | ✅ merged 2026-12-12 | owner: any member of any team may assign/reassign/release any record to/from any team; stale base → held for the operator; no-team users refused ("join a team first"). Python + Rust identical, 37 shared cases; op shape unchanged (no contract bump, no migration). 0.0.8 shows a wrong local prediction until updated; `min_app_version` not raised. Guide screenshots regenerated. `docs/status/B14a.md` |
| Lists fields (owner's existing EU list) | ⏳ 2026-12-11 | owner decided (D13 decided; fields on proposals + projects; no import of old rows). **fields-v1.2 merged** (`docs/status/fields-v1.2.md`): `add_choices` (contract v1.2, no min_app_version bump needed), `portal-sync fields apply <file> [--dry-run]`; real definitions in git-ignored `sync/runtime/fields.toml` (dry run on the master: 18 definitions). Owner runs the apply. **derived-columns merged** (`docs/status/derived-columns.md`): Rolle (own role), own requested EU contribution, call year, granted EU contribution (own), proposal→project carry-over of user fields (inspector shows "from proposal"); 159 parity cases |
| B5 Screens | ✅ 2026-12-11 (`docs/status/B5.md`) | table (virtualised), search, filters incl. ranges, inspector, export sheet, Settings window (⌘,) + About, native menus, logo (negative in dark mode), snapshot polling; Vitest 25, Playwright 20 (axe A+AA clean, light/dark); **native windows/menus not yet checked by hand on macOS**; not in a release yet |
| B6 / B6a UI | ✅ 2026-12-11 (`docs/status/B6-ui.md`) | typed field editing, pending queue + send (⌘S, offline-safe), conflicts view, add field / add choice, PI-missing filter + bulk PI, match review with overlap warning, undo merge; Vitest 89, Playwright 36 (axe clean light/dark); native window not yet checked by hand |
| Display decisions | ✅ 2026-12-11 | role shown/filtered as "Coordinator", label "Role", call year + granted EU contribution visible by default; **localisation merged** (`docs/status/i18n.md`): EN default, DE/FR/ES, language setting (System/EN/DE/FR/ES), translated menu and export headers; FR/ES need native review; Rust-side messages still English |
| macOS in-place update | ✅ 2026-12-11 merged (`docs/status/mac-update.md`) | verified archive extracted next to the app, bundle swap with rollback, quarantine removed, relaunch; refuses translocated/read-only locations. Effective from the next release on (installed 0.0.3 needs one manual update); not yet tried on a real release |
| CI incident | ✅ fixed 2026-12-11 | `explorer.yml` was invalid YAML from the B5 merge (unquoted `: ` in a step name) → explorer CI did not run for 11 pushes; fixed in `7bdc337`; validate workflow YAML after merges |
| G7 rehearsal (automated) | ✅ 2026-12-11 (`docs/status/G7-rehearsal.md`) | `explorer-core/tests/g7_rehearsal.rs`: all G7 steps on synthetic data with the real Rust core + Python operator (edit, conflict + re-apply, PI → candidate → accept → merge, carry-over, undo, weekly fetch, add_choices, recover). Real G7 on pilot devices stays an owner step. G2 input: equal PI + portal number + different title → no candidate |
| B8 user guide | ✅ 2026-12-11 (`docs/status/B8-refresh.md`) | `docs/user-guide.md` refreshed for i18n, B7, B9, G-D2; 16 screenshots (mock data) in `docs/images/user-guide/` via opt-in `user-guide-shots.spec.ts`; OneDrive wording and macOS uninstall note unverified on a device; personal fields section follows with B9a UI |
| Sync backlog 2 | ✅ 2026-12-11 (`docs/status/sync-backlog-2.md`) | content-based no-op publish (no republish after recover), system fields (`pi`) protected in `fields`/`teams apply`, stale-master check (exit 35) for the apply commands, **no implicit migration any more**: `cycle`/`fields apply`/`teams apply` stop with "run `portal-sync db upgrade`" when the schema is behind |
| G-D2 design review | ⏳ passes with minor items per independent review (`explorer/design/reviews/G-D2-independent/report.md`): A5 (roving header tab stop), C6 (8 s Undo for Discard), N1, N3, N6, N7, N8, K4 fixed with B9a UI; K5 (sidebar label wrap) and F6 pane cycle left; on-device checks open (VoiceOver, NVDA, native ⌘A, WebView2 text scaling, clipboard in packaged app) | Report `explorer/design/reviews/G-D2/report.md`: 1 blocker (A1 inspector breakpoint), A2–A4 a11y, C1–C3 conventions, K1/K2; CSS/token fixes merged. Owner 2026-12-11: glass/blur look (brief §7) **dropped**. **Fixes merged** (`docs/status/G-D2-fixes.md`): inspector docks above 68.75 rem (modal sheet below), rem container-query breakpoints, grid focus ring, own Select All menu item (⌘A ticks rows in the table), toolbar per view, one primary button in Settings, empty state with Clear filters, heading hierarchy; regression spec `gd2-fixes.spec.ts` (axe en/de, light/dark, 3 widths, 200 % text). Logo e2e test made to wait for image decode (was flaky). Independent report-only re-review (`agent/G-D2-independent`) running |
| G2 prep (matching gap) | ✅ analysis 2026-12-11 (`docs/status/G2-prep.md`) | G7 finding explained (same PI + same call, one numbered, title and acronym changed → no candidate; not caused by call grouping); options A/B/C for the owner at G2; strict `xfail` test |
| Table tools (owner request for 0.0.5) | ✅ 2026-12-11 (`docs/status/B9a-ui.md` Part 3) | resizable columns (drag, double-click fit, keyboard separator, widths per view, reset); cell focus with ←/→, ⌘C copies cell or row, context menu Copy value / Copy row / Copy ID / Filter by this value; inspector copy buttons. Range filters still need plain numbers/ISO dates when typed by hand |
| D18 / B9 teams | ⏳ D18 decided 2026-12-11 (option B, operator-maintained membership, owner's fields → owner's team) | **B9 backend merged** (`docs/status/B9-backend.md`): contract v1.3 (`teams`, `team_members`, `field_definitions.team_key`), migration `0009`, `portal-sync teams apply`, member guard in ingest + app core (set_value, add_choices, archive_field, define_field, re-apply); names compared in sanitised form; old apps' non-member edits conflict at ingest (no min_app_version bump). **B9 UI merged** (`docs/status/B9-ui.md`): name picker over published members in Settings, inspector sections (my team / shared / other teams collapsed and read-only), columns grouped by team with toggle for other teams, team choice in Add field, team refusal in Conflicts, 19 new keys in 4 languages. Owner 2026-12-11: non-team users create only shared fields (as built); **personal fields** added to D18 → step B9a **B9a backend merged** (`docs/status/B9a-backend.md`): contract v1.4 `field_definitions.owner_user`, `define_field.personal`, migration `0010` (tested on a copy of the owner's master 0008→0010), owner guard in ingest + core with parity tests, `fields apply personal_for`; key namespace shared with all fields; **B9a UI merged** (`docs/status/B9a-ui.md`): "Personal (only me)" in Add field, inspector order My team / My fields / Shared / other teams / other people's personal (folded, read-only), one toggle for other teams' and personal columns, key-clash message; the owner's real teams file pending (names + team label) |
| B7 packaging | ⏳ merged 2026-12-11 (`docs/status/B7.md`), Windows parts untested | per-user installer (stock Tauri template and folder `%LOCALAPPDATA%\EU Data Explorer`, owner decision), EN/DE/FR/ES, uninstall keeps unsent changes (Yes/No/Cancel), automatic update check (start + daily, setting), bundle content gate, installer CI incl. standard user (non-gating). Installer test run via `workflow_dispatch` (no signing) before tagging 0.0.4 |
| Phase C (Microsoft Lists) | ⏸ deferred | decided last (C0), may be dropped |

### Step 0.1 result (2026-12-10, Windows, Python 3.11 `.venv`)

- **Reviewed the 4 open code changes** and kept them: `README.md` (Windows/PowerShell setup, link
  to plan v2), `acquisition/browser.py` (+ `tests/test_browser.py`: an export of a *different*
  organisation id is reported as `ConfigurationError`, the foreign id is masked as
  `{other_organisation_id}` in observations), `persistence/database.py` (escape `%` as `%%` in the
  Alembic URL – needed for Windows paths, `C:` → `C%3A`).
- **Nested duplicate `EU_Data_Management/EU_Data_Management/`**: not present in this checkout
  (nothing to remove); the name stays in `.gitignore`.
- **`.DS_Store`**: was tracked in Git; removed from the index and disk, `.DS_Store` added to
  `.gitignore`.
- **`entwicklungsleitfaden_portal_sqlite_sync_v1_1.md`**: deleted in the working tree by mistake →
  restored with `git restore`.
- **Test fix:** `tests/test_discover.py::test_private_json_has_owner_only_permissions` failed on
  Windows (`os.stat` does not report POSIX `0600`). Split into `test_private_json_is_written`
  (all platforms) and the permission check, which is skipped on `win32`. The production code
  (`write_private_json`) is unchanged.
- **Full suite without time limit:** `115 passed, 1 skipped, 1 warning in 39.5 s`
  (slowest: `tests/test_browser.py` Chromium tests, 1–3 s each). `ruff check .` clean.
- **Open points:** (1) the warning is `starlette.testclient` deprecating `httpx` (use `httpx2`) –
  harmless, revisit at the next dependency update. (2) Owner-only file permissions on Windows are
  not enforced by `write_private_json` (the mode argument is ignored); the files live under the
  git-ignored `runtime/` in the user profile – consider an ACL hardening step in the operator
  runbook (A8). (3) The `sync` CI matrix (step 0.2) must run this test on Linux/macOS, where it
  is not skipped.

### Step 0.2 result (2026-12-10) – monorepo restructure

> **Path note:** older entries in this file say `runtime/…`, `src/…`, `tests/…`. Since 0.2 these
> are `sync/runtime/…`, `sync/src/…`, `sync/tests/…`; the guide is `docs/entwicklungsleitfaden_…`.

- **Layout (all moves with `git mv`, history preserved):** `src/`, `tests/`, `scripts/`,
  `pyproject.toml`, `config.example.toml`, `README.md` → `sync/`; guide v1.1 and plan v2 →
  `docs/`; `progress.md`, `LICENSE`, `.gitignore` stay at the root. New root `README.md` as
  monorepo overview. `explorer/` and `contracts/` are not created yet (nothing to put in them).
- **`runtime/` moved to `sync/runtime/`** (local, git-ignored; 305 files). The live database was
  verified byte-identical (SHA-256) after the move and after `db upgrade` (no schema change
  pending). The virtual environment stays at the repo root (`.venv`) and was re-pointed with
  `pip install -e` from `sync/` (the editable `.pth` now references `sync/src`).
- **Code change (small, tested):** `config.py` gets `sync_root()` and `resolve_local_path()`.
  Relative config paths (`database.path`, `acquisition.browser_profile`) and the default
  `auth discover` output are now anchored at `sync/`, independent of the working directory
  (before: relative to the current directory, so running from another folder created a second,
  empty `runtime/`). Config lookup: `-c`, `$PORTAL_SYNC_CONFIG`, then
  `sync/{runtime/config.toml, config.toml, config.example.toml}`, then the same names in the
  current directory. Absolute paths are used as given. `browser.py`/`discover.py` use the new
  `AppConfig.browser_profile_path()`. 5 new tests in `sync/tests/test_config.py`.
- **CI (not yet run on GitHub):** `.github/workflows/sync.yml` (ruff + pytest + `portal-sync
  doctor` smoke test on `windows-latest` and `ubuntu-latest`, Python 3.11, Chromium installed so
  the browser tests run; this also executes the POSIX-permission test skipped on Windows) and
  `explorer.yml` (placeholder: runs `cargo test` + `clippy -D warnings` on `windows-latest` and
  `macos-latest` as soon as a Cargo workspace exists, otherwise a no-op).
- **Docs:** `sync/README.md` (cd into `sync/`, shared `../.venv`, config lookup, layout tree; the
  duplicated Windows/bash configuration sections merged), root README, plan v2 (D0 decided,
  `sync/runtime/` paths).
- **Tests (from `sync/`):** `120 passed, 1 skipped, 1 warning in 43.4 s`; `ruff check .` clean;
  `portal-sync doctor` works from `sync/` and from an unrelated directory.
- **Open points:** (1) **G0 is open until the first CI run is green on GitHub** – push and check
  the Actions tab; likely first-run issues are the Chromium install step on Linux or the
  `ubuntu-latest` run of tests that were only run on Windows so far. (2) Your shell/IDE should
  start in `sync/` for `portal-sync`; scripts or shortcuts that used the repo root need `cd sync`
  (or `-c sync/runtime/config.toml`, which also works from anywhere). (3) The stale root-level
  `.pytest_cache/` and `.ruff_cache/` are git-ignored and can be deleted. (4) The browser
  profile folder still contains the portal session; unchanged by the move (see the earlier
  security note).

### Step P0.1 / P0.2 result (2026-12-10)

**Done and verified on this machine (Windows, standard user, not elevated):**

- `explorer/` is a Cargo workspace: `crates/explorer-core` (no UI deps: signed manifest, snapshot
  cache, changesets, signed releases, settings) + `src-tauri` (thin Tauri 2 command layer,
  plain-JS prototype UI in `ui/`; Svelte/TS starts with B1). Rust 1.100 installed **per user**
  via rustup (GNU target + WinLibs MinGW via winget, no admin); `cargo-tauri` 2.13.
- **Updater decision:** `tauri-plugin-updater` was *not* used. Its endpoints are `url::Url`s,
  `http://` is refused in release builds, and the installer is fetched with `reqwest`: a OneDrive
  folder is not reachable that way. `explorer-core::release` implements the same `latest.json`
  shape over the local path, signed with minisign, plus SHA-256 and size per installer. The
  NSIS arguments were taken from the Tauri installer template and the plugin source
  (`/S /UPDATE /R`).
- **Signing:** `sync/src/portal_sync/publishing/` implements minisign (Ed25519, pre-hashed) on
  `cryptography`. Proven against the reference CLI **in both directions** (`test_minisign.py`) and
  against the Rust verifier on the files the Python script really wrote
  (`explorer-core/tests/python_publisher.rs`). minisign 2 generates post-quantum keys by
  default - the app (`minisign-verify` 0.3) supports Ed25519 only, so keys must be created with
  `-E` (Python tool: always Ed25519).
- **P0 test key** created in `sync/runtime/keys/` (git-ignored); only the public key is committed
  (`explorer/src-tauri/pubkey/minisign.pub`, embedded with `include_str!`).
- **Tests:** Rust `cargo test --workspace`: 34 tests (31 unit, 1 cross-language, 2 shared-folder),
  `clippy -D warnings` and `fmt --check` clean. Python (from `sync/`): `137 passed, 1 skipped,
  1 warning in 62.8 s` (17 new: minisign, fixture publisher, bundle gate), `ruff check .` clean.
- **Real installer test** (`check_installer.ps1`, `explorer/scripts/`): the 0.0.1 NSIS setup
  (6.7 MB, unsigned) requests `asInvoker`, installs below `%LOCALAPPDATA%\EU Data Explorer`, writes
  its uninstall entry to `HKCU`, leaves `Program Files` and `HKLM` unchanged, starts, and
  uninstalls without leftovers. **Update 0.0.1 → 0.0.2** with `/S /UPDATE /R` while the app was
  running: the running app was closed, files replaced, **the new version relaunched by itself**,
  user settings kept.
- Shared-folder behaviour (unit/integration tests): wrong signature, checksum or size mismatch,
  unsynced snapshot, replayed older manifest, unsupported schema, app too old, unreachable
  folder (offline start from cache) - each refused with the old cache kept; the app writes only
  below `inbox/<user>/`; a synthetic Unicode path with spaces and > 260 characters works.

**Findings that change the plan:**

1. **Long paths:** the Rust standard library handles > 260-character paths by itself, but
   **SQLite does not** (it fails on a path > 260 characters on Windows without the `\\?\` prefix
   it cannot use) and Python needs the `\\?\` prefix explicitly. Consequences already in the
   code: the app only ever opens the *local cache* copy with SQLite (the plan already says so);
   the Python publisher uses `extended_path()` for everything inside the shared folder. Step A6
   must keep that rule (never hand a shared-folder path to SQLite / `sqlite3`).
2. **Two-file switch is not atomic:** `latest.json` / `manifest.json` and their `.minisig` cannot
   be replaced together. A reader may briefly see new JSON + old signature; it fails
   verification and the app keeps its verified cache ("update arriving"). Never accepted wrongly,
   only briefly unavailable - recorded in `fixture.write_signed`; A6 should write the signature
   file first only if the app is changed to tolerate the reverse order.
3. **`windows_subsystem`/WebView2:** this machine already has WebView2, so the *missing
   WebView2* path (`embedBootstrapper`) is only verified by configuration, not by behaviour -
   that is exactly what the Win 10 pilot row is for.
4. **Not testable here (needs the human pilot, P0.3):** SmartScreen, Smart App Control,
   AppLocker/WDAC, Defender reaction, real OneDrive Files On-Demand, macOS (Gatekeeper, the
   `.dmg`, the macOS update path). The macOS update is intentionally only "stage + reveal in
   Finder" in P0; automatic bundle replacement is part of B7.
5. A signed-in standard user **without** admin rights was not available; the check ran as a
   non-elevated user, which is what matters for UAC, but group policy on managed devices can
   still differ.

**Decisions after review (2026-12-10):**

- **Path-length fallback recorded** (plan D10/D16, `windows-deployment.md` §6): measured with the
  real root (154 characters) snapshot 205, installer 217, worst-case changeset 260 characters -
  at, not over, the classic limit. If Explorer/Excel/OneDrive trip over it in the pilot, move the
  shared folder to a short root in the operator's own OneDrive (63 characters), shared as a
  shortcut; no code change (root is a per-machine setting). Trade-offs written down: the folder
  belongs to one account (needs owner/IT blessing), per-user paths differ (fine), per-folder
  permissions become possible (`inbox/` writable, `snapshots/` + `releases/` read-only).
  New P0.3 row: open files from the real root in Explorer/Excel/OneDrive.
- **Smart App Control is Off (`0`) on the dev machine** (Win 11 24H2, build 26100), so it cannot
  block here. Owner: all devices of the fleet are the same (fleet default). Decision: the SAC row
  is **not applicable for our fleet** (recorded as "not testable", never as "passed"). Residual
  risk = users on private / freshly reset Windows 11 devices with SAC On (hard block, no
  "Run anyway"); documented as a limitation in G-P0 and the user guide, with Azure Trusted
  Signing as the fallback if it turns out to matter. Not a gateway criterion.
- **Win 10 out of scope** for G-P0 (no device, out of support). Only the "WebView2 installed per
  user if missing" check was specific to it; `embedBootstrapper` stays as insurance, untested.
- The full local path was removed from the plan (rule 2: no personal paths in Git); it stays in
  the local config only.

**Repository audit after the repo became public (2026-12-10):**

- Scope: all 52 local commits (10 are public on `origin/main`, 42 are local-only Cline
  checkpoints under `refs/cline/`), current files and history, by pattern and by value (the
  organisation ID from the local config, the signing key bytes, and ~10,000 record strings from
  the live database were searched for without printing them).
- **Never committed:** the signing key (neither the secret key bytes nor any key file), any
  database / spreadsheet / HAR / browser profile / `runtime/` content, tokens, passwords, record
  data (the 6 matches of database values in public text were common words such as "technology" in
  the LICENSE and plan, and the organisation ID, below).
- **Found and cleaned:** the organisation ID in `sync/tests/browser` (public commits), the user
  account name in the plan (D10) and a Rust test, internal intranet / library / folder names in
  the plan and two path-length tests, and a stray `.DS_Store` (6 KB, shows a folder called
  "build"). Current files are sanitised (synthetic values), tests green (Rust 34, Python
  subset).
- **History rewrite done and force-pushed (2026-12-10, owner approved):** all 11 public commits
  were rewritten with `git filter-repo` (sensitive strings replaced, `.DS_Store` removed from
  every commit); tip is now `03391d2`. Verified on a **fresh clone of the public repo**: the
  organisation ID, the account name and the intranet / library names occur in **0 of 11**
  commits. Consequences: all commit hashes changed (any other clone must be re-cloned or
  `git fetch && git reset --hard origin/main`); old hashes may stay reachable on GitHub for a
  while via cached views or forks (the organisation ID is an identifier, not a credential); a
  private pre-rewrite backup bundle exists outside the repo (`~/EU_Data_Management_pre-rewrite.
  bundle`, contains the old history - delete when no longer needed). The 42 local-only Cline
  checkpoint commits under `refs/cline/` still hold the old values (not on GitHub).
- `.gitignore` hardened (keys, certificates, env/token files, HAR/recordings, databases,
  spreadsheets/CSV outside fixture folders, installers, `sync/runtime/`); the public key is the
  explicit exception. See `docs/local-files.md` for what must be moved by hand between machines.
- Note: the P0 signing key was never committed, so nothing needs rotating.

**P0.3 results so far (owner, 2026-12-10, Win 11 24H2):**

- **SmartScreen, setup downloaded via browser (GitHub artifact): blue warning, bypass possible,
  install completes without problems → outcome "runs after one click" = the documented go
  criterion.** Not yet recorded: exact wording of the button (the plan/user guide say *More info →
  Run anyway*; owner reported "install anyway"), OS language, screenshot.
- Still open on Windows: SmartScreen from the OneDrive folder (different path, may carry no
  internet mark), the app's own *Install update* button (0.0.1 → 0.0.2), Defender, AppLocker,
  real operator-shaped path in Explorer/Excel/OneDrive. Smart App Control: n/a for the fleet.
- macOS: this evening.

**Update channel moved to public GitHub Releases (owner decision 2026-12-10, plan D7 revised):**

- First install: users download the setup from the repository's Releases page. In-app update:
  the app checks on start (and on the *Check for update* button) and installs on confirmation.
  The shared-folder `releases/` stays as a **fallback used only when GitHub is unreachable**
  (offline, proxy, rate limit, outage); a verification failure is never hidden by the other
  channel (tested).
- **Trust model unchanged:** the app trusts only a `latest.json` signed with the operator's
  minisign key plus an installer matching the SHA-256 and size inside it. GitHub (and the account
  behind it) is *not* trusted; the private key stays on the operator machine, never in CI.
- Built and tested (all local, `cargo test --workspace`: 49 tests, `clippy -D warnings`, fmt
  clean): `http.rs` (https-only, redirect check, size caps, OS certificate store + system proxy),
  `github.rs` (plain release-download URLs, **not** `api.github.com`, whose per-IP rate limit
  one university proxy would exhaust), `updater.rs` (channel order, never re-trusts the webview),
  async Tauri commands on a worker thread, check on start in the UI.
  New tests include a local HTTP server imitating GitHub: forged list, swapped installer,
  oversized response, redirect to `http://`, 403/429/503 → fallback, bad signature → no fallback.
- Python: `make_release.py` + `publishing/release.py` (renames the installer to a safe ASCII
  name, writes and **self-verifies** the signed `latest.json`); `files.py` holds shared helpers.
  Cross-language test: the Rust app accepts exactly what `make_release.py` writes
  (`tests/python_release.rs`). CI names artifacts `EU-Data-Explorer_<version>_x64-setup.exe`.
- **Bug found and fixed on the way:** the app took its own version from `CARGO_PKG_VERSION`,
  which CI's `--config` version override does not change - a build released as 0.0.2 would have
  called itself 0.0.1 and offered itself as an update forever. It now uses Tauri's
  `package_info().version`.
- Not yet verified end to end: the real GitHub path. It needs a published release signed with
  the key that matches the embedded public key (steps in `docs/windows-deployment.md` §2). The
  app currently gets "no release yet" (404) and reports "up to date".
- Before the first release to real users: generate the **production** signing key and embed its
  public key. Apps built with the P0 test key can only be updated by releases signed with that
  same key, so anything installed from it must be reinstalled once when the key changes.

**Open / your call:**

- 🛑 **P0.3 pilot matrix** (`docs/windows-deployment.md` §4) and gateway **G-P0**.
- **CI not yet run on GitHub.** Push, then check `sync` and `explorer` workflows; the
  `installers` job builds both platforms (macOS universal is unverified until it runs).
  Download the artifacts from the run; run the workflow a second time with version `0.0.2`.
- The P0 icon is a generated placeholder (red square, white "E").
- Production key: generate a new one before the first real release (never reuse the P0 key).

Decisions recorded 2026-12-10 (plan §3): D2 read-only published snapshot + changesets (edits
and match decisions); D3 Tauri 2; D5 NSIS per-user (`currentUser`), no admin; D6 WebView2
`embedBootstrapper`; D7 app updates via public GitHub Releases (minisign-signed; shared-folder `releases/` only as fallback); D8 no
code signing – verified in P0; D9 all runs manually triggered (fetch about weekly); D10 shared
Teams/OneDrive library linked into the local file system, root configured once per machine,
no per-folder permissions → integrity by signed manifest/releases; D11 matching driven by a
user-entered PI field, matches decided by any user in the app; D15 Universität Heidelberg
colours on top of the apple-design tokens; D16 Unicode/long-path-safe shared paths; D17
Microsoft Lists moved to optional Phase C; UI follows Apple HIG via the `apple-design` skill.

Facts measured for the plan (live DB, read-only): 15 proposals without `number` (all
`Draft`, `businessIdentifier` `SEP-…`); 187 duplicate proposal acronym groups; 341 of 446
projects share `number` with a proposal; no retained payloads yet; DB 7.4 MB, journal mode
DELETE.

### Review and automation (2026-12-11)

State found: CI green on `5fef438` (sync, explorer); no GitHub release yet; plan steps done: 0.1, 0.2,
P0.1/P0.2; open: P0.3 (owner), everything from A1/A5 on. Cause of the slow progress: all work was
sequential and manual (release = build by hand, sign by hand, upload by hand; no agent setup).

Done today:
- **Automated release** (`.github/workflows/release.yml`, owner decision: signing key as a GitHub
  secret in a protected environment): push tag `vX.Y.Z` on `main` -> build both installers (reuses
  `explorer.yml`) -> job `sign-and-publish` waits for the owner's approval in environment `release`
  -> signs `latest.json` with secret `MINISIGN_KEY` -> draft release, all files attached, then
  published. `make_release.py` now refuses to sign if the key does not match the public key embedded
  in the app. Manual run (always a dry run) = dry run (signed files as workflow artifact).
  **Plan D7 change:** the signing key is no longer "never in CI"; GitHub is still not trusted for
  *content* (app verifies signature + SHA-256), but anyone controlling the repo admin / the secret
  can now sign. Mitigation: required reviewer + 2FA. Not Authenticode: SmartScreen stays (D8).
- **Production key generated** (id `8F30257548BD49F1`, local `sync/runtime/keys/minisign.key`); the P0 test
  key is kept as `minisign-p0-test.key`. Public key in `explorer/src-tauri/pubkey/minisign.pub`
  replaced -> the 0.0.1 test build on the dev machine must be reinstalled from a new build.
- `CLAUDE.md` (rules for all agents), seven agents in `.claude/agents/` (model: sonnet), reports go to
  `docs/status/` (no parallel edits of this file), `dependabot.yml`.
- Still manual by design: portal login (`cycle --fetch`), P0.3 device checks, owner gateways.
- **Owner TODO to activate the release:** see `docs/mac-todo.md` (`gh` cannot be installed on the Windows machine without admin; the Mac is the admin machine).
  with required reviewer, set secret `MINISIGN_KEY` (see `docs/windows-deployment.md` §2).

## Next steps

> Superseded by `docs/entwicklungsplan_v2.md` §8; kept for history.

1. Bootstrap importer for legacy Excel/Lists data and safe linking (§9).
2. Configurable Excel profiles (columns, filters, "laufend" rule once decided).
3. Browser UI navigation + `fetch` implementation (§8), then live verification
   with a manually authorised session.
4. Restart/scheduling + failure notification (§8/§12).
5. Microsoft Lists worker (read → dry-run → one-way write, outbox, cursors).
