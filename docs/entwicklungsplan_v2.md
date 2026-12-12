# Development plan v2: EU Data Sync + EU Data Explorer

Version 2.1 – 2026-12-10. Step-by-step plan for subagents to reach two products:

1. **EU Data Sync** (Python, `portal-sync`): manually triggered portal download → master SQLite
   (with robust proposal matching, supported by a user-entered **PI** field) → safe publishing
   to the shared Teams/OneDrive folder, keeping all user-created fields. Microsoft Lists sync is
   deferred to the very end and may be dropped (Phase C).
2. **EU Data Explorer** (Rust, Tauri 2, Windows + macOS): read the published database, filter,
   edit fields, add new fields, review and decide match suggestions, export filtered rows as
   XLSX/CSV. Per-user install without admin rights. UI follows Apple's Human Interface
   Guidelines via the `apple-design` skill, in the colours of Universität Heidelberg.

**Changes in 2.1:** shared folder path fixed (D10); Heidelberg corporate colours (D15, D16);
all runs triggered manually (D9); Lists moved to optional Phase C (D17); matching is done by
users in the app, based on a PI field and other match-key fields (D11, A3).

`entwicklungsleitfaden_portal_sqlite_sync_v1_1.md` stays the technical reference for the portal
interface, authentication limits and the import/delta rules. Status is tracked in `progress.md`.

---

## 0. How to use this plan

### Legend

| Symbol | Meaning |
|---|---|
| **Step** | One work package for one subagent: goal, tasks, tests, exit criteria |
| 🛑 **Breakpoint** | Subagent stops and hands over to the human (live portal login, pilot devices, business judgement, IT/site owner) |
| ◆ **Decision point** | Options + recommendation; dependent work does not start before it is decided and recorded in §3 |
| ⛩ **Gateway** | Quality gate between phases; all listed checks must pass |

### Rules for every subagent

1. Read `progress.md` and this plan first; update `progress.md` when done (what, tests, open points).
2. Synthetic fixtures only. No real records, tokens, organisation IDs or personal paths in Git.
3. Every schema change is a new Alembic revision and is tested on a **copy** of the live database.
4. Done = tests green + `ruff` / `cargo clippy -D warnings` clean + docs updated + `progress.md` updated.
5. Never delete business records, never merge on a fuzzy match without a human decision, never
   write to Microsoft Lists or the shared folder without an explicit `--apply`/`publish` step.
6. The Explorer app never writes anywhere in the shared folder except `inbox/<user>/`.
7. Design decisions in the app cite the HIG page used (`file.md › Heading`) or are labelled as
   own judgement (rule of the `apple-design` skill).

### Subagent roles

| Role | Owns |
|---|---|
| **Contract** | Shared schema, changeset format, manifest format, fixture database (`contracts/`) |
| **Sync-Identity** | Proposal identity, aliases, PI-based candidate matching, merges, proposal→project links (A1–A4) |
| **Sync-Ops** | Changeset ingest, publish cycle, recovery, operator commands (A6, A8) |
| **Sync-Lists** | Microsoft Graph / Lists adapter (Phase C, only if still needed) |
| **Design** | `apple-design` skill setup, design brief, tokens, design reviews (B0, G-D1, G-D2) |
| **Rust-Core** | `explorer-core`: DB access, queries, export, changesets, match decisions, updater (B1–B4, B6/B6a core) |
| **Rust-UI** | Tauri shell, screens (incl. PI entry, match review), settings, menus, packaging (P0, B5–B8) |
| **QA** | Parity tests Python↔Rust, end-to-end loop, gateway checks, pilot coordination |

---

## 1. Starting point (measured 2026-12-10)

Implemented in `sync/src/portal_sync` (before 0.2: `src/portal_sync`): config, Alembic `0001`–`0003`, offline importer with
all-or-nothing batch validation, delta engine (`canonical-v2`, SHA-256, idempotent re-import),
partner mapping, Excel snapshot/delta, backup/restore, assisted browser fetch (direct URL = 401;
`fetch --auto` clicks Download → Download Json, first live run pending), read-only FastAPI
explorer. Not started: legacy bootstrap, Lists worker, scheduling, any Rust code.

Facts from the live database (`sync/runtime/database/portal.sqlite3`, 7.4 MB, journal mode DELETE):

| Fact | Value | Consequence |
|---|---|---|
| Proposals / projects | 2038 / 446 | One real import so far |
| `source_key` = `internalId` | 100 % | Today every record has an `internalId` |
| Proposals without `number` | 15, all status `Draft`, `businessIdentifier` = `SEP-…` | The "no ID before submission" case |
| Duplicate acronyms (proposals) | 187 groups | Acronym is **not** an identity |
| Projects whose `number` = a proposal `number` | 341 / 446 | Deterministic proposal→project link possible |
| `source_payload_json` retained | 0 | `draftId` behaviour cannot be analysed yet |
| Annotations / links | 0 / 0 | No user data to migrate yet – cheap moment for schema changes |

**Core open question:** does a proposal keep its `internalId` when it moves from draft to
submitted? The export also has a `draftId` field. If the `internalId` changes, today's importer
creates a new record and the draft (with any user fields) is left as "not seen". Step A1
measures this before matching logic is designed (D1).

Environment gaps on the dev machine: no Rust toolchain, no Node.js. P0 builds in GitHub Actions,
so this does not block the prototype; local installs are needed from B1 on.

---

## 2. Target architecture

```
                 operator laptop (local disk, never synced)
EU Portal ──fetch (manual, weekly)──► master.sqlite3 ··► Microsoft Lists (Phase C, optional)
                                          ▲     │
                     changesets (ingest)  │     │ publish (new immutable file + signed manifest)
                                          │     ▼
        shared Teams/OneDrive folder (synced to every laptop, path set once per machine)
        <shared.root>/EU-Data-Explorer/
        ├── manifest.json (+ .minisig)   ← written LAST
        ├── snapshots/explorer-<seq>.sqlite3   (immutable, last 5 kept)
        ├── inbox/<user>/<changeset-id>.json   ← the only place the app writes
        ├── releases/latest.json (+ signed installers)   ← fallback channel; primary = GitHub Releases
        └── docs/
                                          ▲     │
                        write changeset   │     │ copy snapshot to local cache, verify, open read-only
                                          │     ▼
                     EU Data Explorer (Tauri 2, per-user install, Windows + macOS)
```

Key principles:

- **One writer.** Only the operator's `portal-sync` writes the master database, on one machine at a time (Mac or Windows; moved with `portal-sync handover`, owner decision 2026-12-11). The shared
  folder never contains a database that is modified in place.
- **Immutable snapshots + pointer.** Each publish writes a new file; `manifest.json` is switched
  last. Readers see either the old or the new state, never a mix.
- **User data is separate from portal data.** User fields live in their own tables keyed by the
  stable local UUID; imports never touch them.
- **Edits travel as changesets.** Small JSON files, idempotent by ID, checked against the base
  version (no "last write wins").
- **The shared folder is untrusted.** Every user can write everywhere (no per-folder
  permissions without the site owner), so the app verifies the **signature** of `manifest.json`
  and of every installer, and the checksum of every snapshot. The operator's preflight detects
  foreign changes to `manifest.json`/`snapshots/`.

### Repository layout (D0)

```
/sync/        Python package portal_sync (moved with git mv, incl. pyproject, tests, migrations)
              runtime/ (git-ignored: config.toml, database, browser profile, keys, reports)
/explorer/    Tauri 2 app: src-tauri/ (Rust), crates/explorer-core/, ui/ (Svelte + TS + Vite)
/contracts/   schema.md, changeset.schema.json, manifest.schema.json, field_ownership.md,
              fixtures/build_fixture_db.py + generated fixture.sqlite3
/docs/        guide v1.1, this plan, operator runbook, user guide, windows-deployment.md
progress.md   stays at the root
.design-rules/  apple-design skill as git submodule (pinned commit)
.clinerules/    agent rule: load the skill for UI work
```

---

## 3. Decision register

| ID | Decision | Status | Result / recommendation |
|---|---|---|---|
| D0 | Repository layout | **decided 2026-12-10** | Monorepo `sync/` + `explorer/` + `contracts/` + `docs/` (§2); unified maintenance. Local data (`config.toml`, database, browser profile, later keys/changesets/reports) lives in the git-ignored **`sync/runtime/`**; relative config paths are anchored at `sync/` |
| D1 | Proposal identity strategy | **open – needs A1 data** | Alias table; rule depends on `internalId`/`draftId` behaviour |
| D2 | Multi-user editing model | **decided** | Read-only published snapshot + changesets via `inbox/` (field edits and match decisions) |
| D3 | UI technology | **decided** | Tauri 2 + Rust core (needed for the apple-design skill tokens/stylesheet) |
| D3b | Frontend framework | proposed | Svelte + TypeScript + Vite, virtualised table |
| D4 | Look on Windows | proposed | Apple design language inside the window; native window chrome, menus and shortcuts per OS |
| D5 | Windows package | **decided** | NSIS `-setup.exe`, `installMode: currentUser`, no admin; no MSI |
| D6 | WebView2 | **decided** | `embedBootstrapper` (internet available on company devices) |
| D7 | App updates and first install | **decided, revised 2026-12-10** | **Public GitHub Releases are the primary channel** for the first install (users download the setup from the repository's Releases page) and for in-app updates (the app checks on start and offers to install). Each release carries the installer, `latest.json` and `latest.json.minisig`; the app trusts only a `latest.json` signed with the minisign key (**revised 2026-12-11: stored as a secret of the protected GitHub environment `release`, a required reviewer approves every run; releases are built, signed and published by `.github/workflows/release.yml` on a `v*` tag**) and an installer that matches the SHA-256 and size in it - so GitHub itself is not trusted. The app reads plain release-download URLs, not `api.github.com` (rate limit per IP address, which one university proxy would exhaust). **Fallback:** `releases/` in the shared folder, used only when GitHub is *unreachable* (offline, proxy, rate limit, outage); a verification failure is never papered over by the other channel. Installers are published under safe ASCII names (`EU-Data-Explorer_<version>_x64-setup.exe`), because GitHub rewrites special characters in asset names |
| D8 | Code signing | **decided** | None available. Must work unsigned → verified in prototype P0 (G-P0) |
| D9 | Sync cadence | **decided** | Everything is triggered **manually** by the operator: `cycle --fetch` about weekly (portal login needed anyway), `cycle` (ingest + publish, no login) whenever edits should become visible. No scheduled task for now; can be added later without design change. **Owner decision 2026-12-11:** the operator role may run on the owner's Mac or on the Windows machine, never in parallel (exactly one writer at a time); it moves with `portal-sync handover export/import`, guarded by a stale-master check (exit 35) |
| D10 | Shared folder access | **decided** | Teams/OneDrive library linked into the local file system; root configured once per machine (app + `portal-sync`). Operator root: a Teams library folder below the user's profile (154 characters; the real name and path stay in the local config, never in Git). The app works in the sub-folder `EU-Data-Explorer/`. No per-folder permissions (would need the site owner) → integrity via signatures (§2). **Fallback** if path length or permissions become a problem: a short folder in the operator's own OneDrive (e.g. `…\OneDrive - Universität Heidelberg\Shares\EU_Data`, 63 characters), shared with the users as a shortcut; see D16 |
| D11 | Matching approach | **decided (rules), threshold open** | Users enter match-key fields (first: **PI**) in the app; the sync proposes duplicate/continuation candidates from them; **any user** decides in the app (decision = changeset); operator ingest applies. Thresholds fixed at G2 from real suggestions |
| D15 | Corporate design | **decided** | Universität Heidelberg colours as brand/accent tokens on top of the apple-design semantic tokens (B0); exact values verified from the official CD manual or site CSS |
| D16 | Path robustness | **decided** | All shared-folder paths handled as Unicode (`ä` in "Universität"), with spaces, long-path aware on Windows (`\\?\` prefix or manifest-enabled long paths); file names written by tools stay short ASCII. **Measured (P0):** with the real operator root (154 characters) the longest app-written files are 205 (snapshot), 217 (installer) and at most 260 (changeset with a 40-character user name) characters - at the limit, not over it; the app and the Python publisher cope with longer paths anyway, SQLite only ever opens the local cache copy. **Fallback (decided 2026-12-10):** if Explorer, Excel or the OneDrive client trip over long paths in the pilot, move the shared folder to a short root in the operator's own OneDrive (63 characters, e.g. `…\OneDrive - Universität Heidelberg\Shares\EU_Data`) and share it as a shortcut. No code change: the root is a per-machine setting. Things to weigh before switching: the folder belongs to one person's account (leaving or role change = data goes with it → needs the owner's / IT's blessing), every user's path differs (fine, it is configured per machine), and per-folder permissions become possible (`snapshots/` and `releases/` read-only, only `inbox/` writable; signatures stay as the second check) |
| D17 | Microsoft Lists | **deferred** | Moved to Phase C, done last and only if still needed; nothing in A/B depends on it |
| D12 | CSV dialect | proposed | UTF-8 with BOM, separator configurable, default `;`; decimal separator default `,` (owner 2026-12-11) |
| D13 | Who may create new fields | **decided 2026-12-11 (owner)** | Everyone may create; field definitions become active on ingest; operator can archive. The operator predefines fields from a local, git-ignored file (`portal-sync fields apply`); dropdown values can be added later (`add_choices`, contract v1.2), never removed or renamed. Optional admin list in the manifest. Field type `match_key` reserved for fields used by matching (PI is the first, predefined by the operator) |
| D14 | Notification on failed cycle | proposed | Console report only (runs are manual and attended) |
| D18 | Teams (groups) and shared field sets | **decided 2026-12-11 (owner)** | **Option B** (step B9): teams organise fields and views; editing a team's fields limited to its members, checked by the app and at ingest; no real access control. Membership maintained by the operator in a local file (`portal-sync teams apply`). The owner's list fields (Status, Fachgebiet, Berater, Institut, …) become the owner's team fields. **Plus personal fields** (B9a): editable only by their creator, hidden for others by default. **Changed 2026-12-12 (owner): self-service membership** (step B11): the operator creates the teams; people pick their name (known names + "New name…") and join one team at a time in the app, and can switch; `teams apply` stays for creating teams and operator corrections |
| D19 | Edits visible before the cycle; conflicts to the operator | **decided 2026-12-12 (owner)** | Apps show other users' sent changes at once (read-only overlay from `inbox/*/`, marked "not yet published"); value-vs-value clashes are **held** for the operator, who decides with a `portal-sync` command; all other refusals stay with the author (step B10) |

---

## 4. Phase 0 – Baseline and repository split

### Step 0.1 – Clean baseline (any subagent)
- Review/commit the 4 open changes (`README.md`, `acquisition/browser.py`,
  `persistence/database.py`, `tests/test_browser.py`).
- Remove the nested duplicate `EU_Data_Management/EU_Data_Management/` and `.DS_Store`
  (check with `git status` that nothing unique is lost).
- Run the full suite without time limit; record duration and result in `progress.md`.
- **Tests:** `pytest` green, `ruff check` clean.

### ✅ D0 – Repository layout (decided) → Step 0.2 – Restructure + CI
- `git mv` the Python package to `sync/`; fix `pyproject.toml`, config lookup, default paths,
  README commands. **Done 2026-12-10**, see `progress.md`.
- GitHub Actions: `sync` (pytest + ruff on `windows-latest`, `ubuntu-latest`); `explorer`
  placeholder (cargo test + clippy on `windows-latest`, `macos-latest`).
- **Tests:** suite green from the new location; `portal-sync doctor` works.

### ⛩ G0 – Baseline
Suite green in the new layout, CI green, `progress.md` updated.

---

## 5. Prototype P0 – unsigned per-user distribution (early, right after G0)

**Goal:** prove on real managed devices, before any UI investment, that an **unsigned** Tauri app
can be installed without admin rights, can read the shared folder, write a changeset and update
itself. This replaces any up-front IT policy inquiry (AppLocker/WDAC, SmartScreen, Smart App
Control and Gatekeeper are tested instead of assumed).

### Step P0.1 – Throw-away-but-honest prototype (Rust-UI, Rust-Core)
- Minimal Tauri 2 app `explorer/` with:
  1. Settings: choose the shared folder root once (native folder dialog), stored per user
     (Windows `%APPDATA%`, macOS `~/Library/Application Support/`). The app uses
     `<root>/EU-Data-Explorer/` and offers to create it if missing. Must work with the real
     operator path (D10, D16): non-ASCII (`Universität`), spaces, ~150 characters before the
     app's own sub-paths – test with a synthetic path of the same shape and length > 260.
     On macOS the same library is typically under `~/Library/CloudStorage/OneDrive-…/`; the
     pilot records the actual pattern.
  2. Read `manifest.json`, verify its minisign signature with the embedded public key, copy the
     referenced snapshot to the local cache, verify SHA-256, open it read-only with `rusqlite`,
     show record counts.
  3. Write one test changeset to `inbox/<user>/` (temp file + rename).
  4. Update from `releases/latest.json` (0.0.1 → 0.0.2): verify signature, run the NSIS setup
     silently (`/S`, per-user) or replace the macOS `.app`.
- `tauri.conf.json`: `bundle.targets = ["nsis", "app", "dmg"]`,
  `bundle.windows.nsis.installMode = "currentUser"`,
  `bundle.windows.webviewInstallMode = {"type": "embedBootstrapper", "silent": true}`.
- Updater: try `tauri-plugin-updater` with the local path. If it does not accept a file path,
  implement a small updater with the `minisign-verify` crate and the same `latest.json` format.
- Build both installers in GitHub Actions (no local Rust/Node needed). macOS: universal binary,
  ad-hoc signed only.
- Python side: `scripts/p0_publish_fixture.py` creates a signed manifest + fixture snapshot +
  signed release folder in a test directory.
- Key management: generate the minisign key pair once (`tauri signer generate`); private key in
  the operator's password manager + GitHub secret; public key embedded in the app. Document
  the loss scenario (all users reinstall once).

### Step P0.2 – Automated checks
- CI: build fails if `installMode` ≠ `currentUser` or the setup manifest requests
  `requireAdministrator` (check `requestedExecutionLevel` = `asInvoker`).
- CI (Windows): create a temporary standard user, run `setup.exe /S` as that user, assert files
  only under that user's `%LOCALAPPDATA%`, registry only under its `HKCU`, no change in
  `Program Files` / `HKLM`; start the app headless against the fixture folder; uninstall.
- Unit tests: wrong signature on manifest/release → refused; checksum mismatch → old cache kept.

### 🛑 Step P0.3 – Pilot device matrix (human, pilot devices available)
Each test with a **standard user without admin rights** on a **managed** device:

| Check | Win 11 | Win 10 | macOS |
|---|---|---|---|
| Install without admin prompt | ☐ | ☐ | drag to `~/Applications` ☐ |
| SmartScreen when the setup is started **from the OneDrive folder** | ☐ | ☐ | – |
| SmartScreen when the setup is **downloaded via browser** | ☐ | ☐ | – |
| Smart App Control (may block unsigned apps entirely) | ☐ | – | – |
| AppLocker/WDAC: app starts from `%LOCALAPPDATA%\Programs` | ☐ | ☐ | – |
| Defender: no detection of setup or app | ☐ | ☐ | – |
| WebView2 installed per user if missing | – | ☐ | – |
| Gatekeeper: "Open Anyway" path (System Settings › Privacy & Security) | – | – | ☐ |
| Shared folder path configurable, manifest + snapshot read | ☐ | ☐ | ☐ |
| Changeset arrives on the operator laptop via OneDrive | ☐ | ☐ | ☐ |
| Update 0.0.1 → 0.0.2 from **GitHub Releases** with the in-app button, without admin | ☐ | ☐ | ☐ |
| Update falls back to the shared-folder `releases/` when GitHub is unreachable (e.g. offline / proxy) | ☐ | ☐ | ☐ |
| First install: download the setup from the GitHub Releases page in the browser | ☐ | ☐ | ☐ |
| Update while OneDrive file is "online-only" (Files On-Demand) | ☐ | ☐ | ☐ |
| Path length: open the app's exported/staged files and the `inbox/` file from the **real** root (Explorer, Excel, OneDrive client, no errors) | ☐ | ☐ | ☐ |

**Win 10 (decided 2026-12-10):** no Win 10 device is left and Win 10 is out of support, so the
Win 10 column is **out of scope** for G-P0. The only check that was Win 10-specific is "WebView2
installed per user if missing": Win 11 always ships WebView2, so the `embedBootstrapper` setting
stays as cheap insurance but cannot be exercised on any device we have. If a user turns up on
an old Windows without WebView2, treat it as a bug report, not as a gateway criterion.

Record results (with screenshots of any warning dialogs) in `docs/windows-deployment.md`.

### ⛩ G-P0 – Go / no-go for unsigned distribution
- **Go:** all checks pass, or only a one-time "More info → Run anyway" (Windows) / "Open Anyway"
  (macOS) is needed → document as a click-path in the user guide.
- **No-go fallbacks** (in order of effort): IT allow rule by hash or path → Azure Trusted Signing
  (low monthly cost, eligibility check) → central deployment via Intune (then add an MSI target)
  → Apple Developer ID (yearly fee) for macOS.
- Decisions D5–D8 are confirmed or revised here.

---

## 6. Phase A – EU Data Sync (Python)

### Step A1 – Measure proposal identity behaviour (Sync-Identity) 🛑
- Set `retain_raw_exports = true` locally.
- New read-only command `portal-sync identity-report`: per proposal status, which of
  `internalId`, `draftId`, `number`, `businessIdentifier` are filled; uniqueness within a run;
  stability across runs; relations (`draftId` of a submitted record = earlier `internalId`?);
  acronym reuse. Output: counts and shapes only, no record content (existing privacy rule).
- **Tests:** synthetic export series: draft → submitted with new `internalId`; with same
  `internalId`; acronym renamed; resubmission with the same acronym to another call. The report
  classifies each case correctly.
- 🛑 **Breakpoint:** the weekly manual fetches continue for 2–4 weeks, ideally across a
  submission deadline, so that at least one proposal moves Draft → Submitted between two runs.
  Work on A5, B0–B4 continues in parallel with synthetic data.

### ◆ D1 – Proposal identity (decided from A1 data)

| Finding | Consequence |
|---|---|
| `internalId` stable through submission | Keep as primary key; matching only as safety net |
| `internalId` changes, submitted record's `draftId` = old `internalId` | Deterministic alias link |
| Neither | PI-based candidate matching with user confirmation in the app (A3) |

In all cases: the stable local UUID is the record identity; portal IDs are **aliases**. The
PI-based matching of A3 is built regardless of the D1 outcome, because it also finds
duplicates and resubmissions that no portal ID reveals.

### ⛩ G1 – Identity evidence
D1 documented with numbers in `progress.md` and signed off by the business owner.

### Step A2 – Alias-based identity, migration `0004` (Sync-Identity)
- `entity_aliases(entity_type, entity_id, alias_kind, alias_value, first_seen_run,
  last_seen_run)`, unique on `(organisation_key, entity_type, alias_kind, alias_value)`;
  kinds: `internal_id`, `draft_id`, `number`, `business_identifier`.
- `acronym_history(entity_type, entity_id, acronym, first_seen_at, last_seen_at)`.
- Importer resolves each record via **all** aliases, not only `source_key`:
  aliases pointing to different existing records → `SourceValidationError` (batch blocked,
  explained); safe alias link per D1 → update existing record (version +1, no new record);
  otherwise → create.
- Backfill aliases for existing records in the migration.
- **Tests:** draft→submitted with new `internalId` resolves to the same UUID and keeps user
  fields; conflicting aliases block; identical re-import = 0 changes; migration on a copy of
  the live DB.

### Step A3 – PI-based candidate matching, decided by users (Sync-Identity, Contract)

**Idea (owner, D11):** the portal data alone cannot reliably tell whether two proposal records
are the same proposal (renamed acronym, new ID after submission) or a resubmission. Users know
the **PI** (principal investigator). They enter it in a user field; the sync uses it to propose
matches; **any user** can confirm or reject a match in the app.

**Match keys**
- `field_definitions.type = match_key` (D13). The operator predefines `pi` ("PI") for proposals
  and projects in migration `0005`; more match keys can be added later (e.g. "Faculty") without
  code changes – the matcher reads all active match-key fields.
- PI is free text entered by users. Normalisation for matching only (stored value unchanged):
  trim, case-fold, Unicode NFKC, strip titles (`Prof.`, `Dr.`, `PD`, `apl.`), collapse
  whitespace, handle "Last, First" vs "First Last", umlaut folding (`ü`↔`ue`). The app offers
  autocomplete from already-entered PI values to keep spelling consistent.
- Optional later: an optional `pi_email` match key for exact matching (decide at G2).

**Candidate generation** (runs in `cycle`, phase 3, after ingest + import):

| Kind | Pairing rule | Purpose |
|---|---|---|
| `same_proposal` | Same normalised PI **and** one record "not seen" this run + one "new" this run, or both without `number`, plus same call/topic or close deadline | Draft got a new ID / acronym renamed → merge |
| `duplicate` | Same normalised PI + same call (or same topic) + similar title/acronym, both currently visible | Two records for one proposal → merge |
| `resubmission` | Same normalised PI + similar title/acronym + **different** call | Related, not the same → link only, never merge |
| `proposal_project` | Same PI on proposal and project without a `number` link (A4 covers exact numbers) | Link |

- Score from: PI equality (required for all kinds except the existing `number`-based links),
  call/topic, deadline/submission date distance, title and acronym similarity (token-set ratio,
  standard library only unless a dependency is approved), `numberOfPartners`, requested amount,
  own role. Evidence stored per candidate.
- Records **without** PI still get the portal-only signals, but only as low-score suggestions
  marked "PI missing – please add PI" (encourages data entry; never auto-applied).
- `match_candidates(id, kind, left_id, right_id, score, evidence_json, status[open|accepted|
  rejected|superseded], decided_by, decided_at, decision_changeset_id)`; rejected pairs are not
  suggested again unless evidence changes materially (new PI value, new number).
- Candidates are **published in the snapshot** so the app can show them.

**Decisions by users (via changesets):**
- New changeset operations (A5 contract): `decide_match {candidate_id, decision[accept|reject],
  base_status}` and `create_match {kind, left_id, right_id, note}` (user finds a pair the
  matcher missed).
- Ingest validates: candidate still `open` (`base_status`), both records still exist (follow
  `merge_log`), kind allowed. Two users deciding differently → first ingested wins, second gets
  a conflict shown in the app.
- **Accept** `same_proposal`/`duplicate` → merge (`merge_log`, reversible): user field values,
  annotations, links, sync links and aliases move to the survivor (record with portal
  `number`, else the most recently seen); if both have a value for the same user field, keep the
  survivor's and record the other in `edit_log` + surface as a field conflict. The other record
  is marked `merged_into` and hidden by default.
- **Accept** `resubmission`/`proposal_project` → link only (`proposal_links` with
  `link_kind`, `proposal_project_links`).
- **Undo:** `portal-sync matches undo <merge-id>` (operator) and an "Undo merge" request
  operation from the app (`undo_merge {merge_id}`, applied on ingest).
- Operator CLI stays available: `portal-sync matches list | show | accept | reject | undo`
  (decisions written as changesets with author = operator, same code path).

**Tests:** normalisation table (titles, order, umlauts, case, extra spaces); same PI, same call
and renamed acronym → `same_proposal`; same PI + different call → `resubmission`, never merged;
different PI + same acronym → no candidate; no PI → only low-score "PI missing" suggestion;
two drafts of the same PI and call → suggested but not auto-applied; concurrent decisions →
one applied, one conflict; merge moves user fields; field-value collision handled; undo
restores exactly; candidates survive a publish and are visible in the snapshot.

### Step A4 – Proposal → project links (Sync-Identity)
- Automatic links on exact `number` equality (`link_source = 'number'`, ~341 expected);
  everything else only via A3 (`proposal_project` candidates decided by users).
- **Tests:** idempotent; unmatched projects stay unlinked.

### 🛑 ⛩ G2 – Matching sign-off (D11)
Runs after B6 (users need the app to enter PIs and decide matches). After the pilot users have
entered PIs for a meaningful share of current proposals: the owner reviews a sample of
suggestions and of accepted/rejected decisions; no false merges in the sample; score thresholds
per kind fixed in config; decide whether a `pi_email` match key is needed.

### Step A5 – Shared contract (Contract) → ⛩ G3
- Migration `0005` – user fields:
  - `field_definitions(id, entity_type, key, label, type[text|number|date|bool|choice|user],
    is_match_key, choices_json, owner[portal|user], created_by, created_at, archived_at)` –
    seeded with `pi` ("PI", text, `is_match_key = 1`) for proposals and projects
  - `entity_field_values(entity_type, entity_id, field_id, value, value_version, updated_by,
    updated_at)` – unique `(entity_type, entity_id, field_id)`
  - `edit_log` (append-only), `applied_changesets(changeset_id, status, reason, applied_at)`
  - migrate `proposal_annotations` / `project_annotations` (currently empty) into these tables.
- `contracts/schema.md`: tables/columns the Explorer may read; `PRAGMA user_version` =
  contract schema version.
- `contracts/changeset.schema.json`: `{changeset_id (UUIDv7), format_version, author,
  created_at, app_version, base_snapshot_seq, operations: [set_value {entity_type, entity_id,
  field_id, base_value_version, value} | define_field {…} | archive_field {…} |
  decide_match {candidate_id, decision, base_status} | create_match {kind, left_id, right_id,
  note} | undo_merge {merge_id}]}`.
- Published match tables: `match_candidates`, `merge_log` (read-only for the app), plus
  `merged_into` on entities so the app can hide merged records and resolve old IDs.
- `contracts/manifest.schema.json`: `seq, snapshot, sha256, size, schema_version,
  min_app_version, published_at, previous_seq, counts{records, field_values}`; detached
  minisign signature `manifest.json.minisig`.
- `contracts/field_ownership.md`: portal fields read-only in the app; user fields (incl. match
  keys such as PI) editable by every user; computed fields local.
- `contracts/fixtures/build_fixture_db.py` → deterministic `fixture.sqlite3` used by Python
  and Rust tests.
- **Tests:** sample changesets/manifests validate in Python (`jsonschema`) and Rust (`serde`
  round-trip); fixture builds deterministically (same hash twice).
- **⛩ G3 – Contract frozen:** reviewed; from here A6+ and B1+ run in parallel. Changes after
  G3 need a version bump in the contract.

### Step A6 – Safe delta publishing to the shared folder (Sync-Ops)

**Rule:** the SQLite file in the shared folder is **never modified in place** (OneDrive would sync
journal files separately, deliver half-uploaded files and create conflict copies). The delta
update happens in the **master** (only new/changed records are written, as today); what is
published is a new immutable file plus a signed pointer. At ~7 MB this costs nothing.

**Configuration** (`sync/runtime/config.toml`, per machine):

```toml
[shared]
# OneDrive-linked Teams library, set once per machine (D10); operator value see D10.
# Never hard-coded in code or config.example.toml.
root = "<path to the linked folder>"
subfolder = "EU-Data-Explorer"            # all published files live below root/subfolder
keep_snapshots = 5
signing_key = "runtime/keys/minisign.key"                     # relative to sync/, never in Git
changeset_quarantine_hours = 24
```

**`portal-sync cycle [--fetch] [--dry-run]`** – one locked run:

| # | Phase | What happens | Stops when |
|---|---|---|---|
| 0 | Preflight | Lock file; `shared.root` reachable; current `manifest.json` signature valid and equal to the one recorded at the last publish (`publish_log`); backup of master | Foreign/unsynced manifest → stop and report |
| 1 | Ingest | Read `inbox/**/*.json`; parse + schema check; skip known `changeset_id`; resolve merged entities via `merge_log`; check `base_value_version` → apply or record conflict; one transaction per changeset; append to `edit_log` / `applied_changesets` | Unparsable file younger than quarantine window → left for next run |
| 2 | Fetch (only `--fetch`) | Existing browser fetch + import (manual login) | Import error → continue with ingest-only publish, failure in report |
| 3 | Matching | Apply match decisions from phase 1 (merges/links); run A3 candidate generation with the current PI values; report open suggestions | – |
| 4 | Lists | Phase C outbox worker – only if Phase C is built and enabled | Errors reported, publish not blocked |
| 5 | Build | Consistent copy via online backup API → drop non-published columns/tables (`source_payload_json`, partner `data_json`, staging, sync internals) → `journal_mode=DELETE`, `VACUUM`, `user_version` → `integrity_check` | Any failure |
| 6 | Guards | See "Publish guards" below | Any guard fails → **no publish** |
| 7 | Publish | Write `snapshots/explorer-<seq+1>.sqlite3.tmp` → fsync → rename → re-read + SHA-256 → write `manifest.json.tmp` + `.minisig` → rename (manifest **last**) → record in `publish_log` → prune beyond `keep_snapshots` (never the previously referenced one) | Checksum mismatch → abort, old manifest untouched |
| 8 | Tidy | Move processed changesets from `inbox/` to the local archive (`runtime/changesets/`); report | – |

`--dry-run` runs 0–6 against a temp directory and changes nothing in the master or the shared
folder. `portal-sync publish` = phases 0, 5–7 only.

**Publish guards (phase 6)** – protect user-created fields and the data set:

1. Every `entity_field_values` row in the previous snapshot exists in the new one, unchanged or
   changed by a changeset applied in this cycle (checked by diffing the two snapshot files).
2. Number of active `field_definitions` does not decrease (archiving keeps the definition).
3. Record counts per entity do not drop below the quarantine ratio.
4. `PRAGMA integrity_check = ok`; `user_version` matches the contract.
5. No raw payload columns present; no table outside the published whitelist.
6. Snapshot size within a sane bound of the previous one (configurable, default ±50 %).

**Signing:** manifest and release files are signed with minisign (Ed25519). Python side: the
`minisign` CLI if installed, or a small implementation on `cryptography` (Ed25519, minisign file
format), tested against signatures from the reference CLI and verified by the Rust app.

**`portal-sync recover --from-snapshot <path>`** – if the operator laptop/master is lost:
rebuild a new master from the latest published snapshot (records, user fields, aliases, links,
`applied_changesets`), then re-ingest the inbox. The next weekly fetch restores portal payloads.
Must be rehearsed once (G7).

**`portal-sync release --version x.y.z --win <setup.exe> --mac <app.tar.gz>`** – copy installers
to `releases/`, write and sign `latest.json` (`version`, `notes`, `pub_date`,
`platforms{windows-x86_64, darwin-universal}{file, signature, sha256}`); the next publish may
raise `min_app_version`.

**Changeset edge cases**

| Case | Handling |
|---|---|
| File still syncing / partial JSON | Retry next run; quarantine (`inbox-rejected/`) after 24 h with reason |
| Duplicate or OneDrive conflict copy (`… -PC-NAME.json`) | Same `changeset_id` → no-op |
| Stale `base_value_version` and value differs | Conflict in `sync_conflicts`, shown to the author in the app |
| Same value already set | No-op, not a conflict |
| Two users define the same field key with the same type | Merged into one definition |
| Same key, different type | Conflict; operator decides |
| Field archived | Values kept; hidden in the app |
| Target entity merged | Redirect via `merge_log` |
| Match decision on a candidate that is no longer `open` | Conflict ("already decided by …"), shown in the app |
| PI changed after a candidate was created | Candidate re-scored in phase 3; `superseded` if no longer valid |
| Unknown `format_version` | Rejected with reason "update the app" |

**Tests (A6):**
- Import with changed portal data after user edits → all user field values unchanged
  (importer table whitelist test: imports touch only portal tables).
- Every guard: a deliberately broken build is not published; old manifest unchanged.
- Crash injection after every write in phase 7 → a reader always resolves a complete, verified
  snapshot (old or new).
- Changesets: partial file, duplicate, conflict copy, stale base, merged target, unknown format.
- Recovery: delete master → `recover` → user fields (incl. PI), aliases, links, match
  candidates and merge log equal the original.
- Paths: all shared-folder operations pass with a synthetic root of the real shape (umlaut,
  spaces, total length > 260 characters on Windows) (D16).
- Simulated sync delays: manifest present before snapshot arrived; foreign file in
  `snapshots/`; manually edited `manifest.json` (bad signature) → preflight stops.
- `--dry-run` writes nothing (compare file hashes and DB before/after).

### Step A7 – (moved) Microsoft Lists
Deferred to **Phase C** (§10, D17). Nothing in Phase A or B depends on it.

### Step A8 – Operator workflow (Sync-Ops)
- All runs are **manually triggered** by the operator (D9); no scheduled task for now.
- **Weekly:** `portal-sync cycle --fetch` – log in when the browser opens, review the report
  (new/changed records, ingested changesets, conflicts, open match suggestions).
- **Ad hoc:** `portal-sync cycle` (no fetch, no login) whenever user edits or match decisions
  should become visible to everyone (e.g. after a team meeting where PIs were entered).
- `--until <phase>`; single-writer lock; exit codes per error class; run report in
  `runtime/reports/` (D14: console only).
- `portal-sync status`: last fetch, last publish, pending changesets in `inbox/`, open conflicts,
  open match suggestions (by kind, with/without PI), PI coverage of current proposals, app
  versions seen in recent changesets.
- `docs/operator-runbook.md`: weekly routine, ad-hoc publish, release routine, key handling,
  recovery, error codes.
- A scheduled `cycle` (no fetch) can be added later without design change (templates would go to
  `sync/ops/`).
- **Tests:** pipeline test with the JSON-file source; failure in phase N leaves earlier phases
  committed and skips later ones as specified; `status` output on the fixture.

---

## 7. Phase B – EU Data Explorer (Rust / Tauri 2)

### Step B0 – Design foundation with the apple-design skill (Design)
1. Add [dickwu/apple-design-skill](https://github.com/dickwu/apple-design-skill) as submodule
   `.design-rules/` (pinned commit, deliberate updates). Add `.clinerules/apple-design.md`:
   *"For any UI design, review or styling task, follow `.design-rules/SKILL.md` and load the
   relevant `.design-rules/references/hig/*.md` pages; for Tauri use
   `references/cross-platform.md` and `references/tokens.md`."*
2. License note: skill = MIT; the HIG text in `references/hig/` belongs to Apple and is used
   for development only – it is **never bundled** into the app (checked in B7).
3. Design brief `explorer/design/brief.md` (skill improvement mode): users, core jobs (find,
   filter, inspect, edit, export), structure, ASCII wireframes at narrow and wide window width,
   one signature element (proposal: the filter summary that is also the export header), motion
   (none or one).
4. Component map:

| Function | HIG pattern |
|---|---|
| Proposals / Projects / Match suggestions / Conflicts | Sidebar (`sidebars.md`), with counts |
| Match review (pair side by side, evidence, Accept / Reject) | Split view + sheet (`split-views.md`, `sheets.md`) |
| PI entry with autocomplete | Text field with suggestions (`text-fields.md`, `combo-boxes.md`) |
| Search, filter, columns, export | Toolbar (`toolbars.md`), search field (`search-fields.md`) |
| Record table | `lists-and-tables.md`; sortable columns; context menu per row |
| Facet filters | Popover / sidebar section |
| Record detail | Inspector pane (right) |
| Edit value / add field | Sheet (`sheets.md`), typed inputs |
| Settings (shared folder path, name, CSV separator) | Settings window (`settings.md`), ⌘, / Ctrl+, |
| Status (snapshot age, pending edits, update available) | Text + icon, never colour only |

5. Tokens `explorer/ui/src/styles/tokens.css` derived from the skill's `assets/apple-style.css`;
   keep semantic names (`--label`, `--bg-grouped`, `--accent`), and add a brand layer with the
   **Universität Heidelberg corporate colours** (D15). Sources checked 2026-12-10: the
   university's "Logo und Farben" page (house colour = red of the seal background; red-brown
   for the seal outline only; sand as additional colour for backgrounds) and the CD
   specification published for UKL-HD / Heidelberg theses (RGB/CMYK values below). Confirm
   against the official CD manual (communications office, internal download) before G-D1:

   | Token | Value | CD name | Use in the app |
   |---|---|---|---|
   | `--brand-red` | `#C61826` (RGB 198/24/38, CMYK 20/100/90/0) | Rot (Siegel-Hintergrund), house colour | `--accent` in light mode: primary buttons, selection, focus ring, links, active sidebar item |
   | `--brand-red-dark` | `#590D08` (RGB 89/13/8) | Rot-Braun (Siegel-Outline) | Sparingly: pressed state, header rule; never as a large surface |
   | `--brand-sand` | `#F4F1EA` | Sand (Zusatzfarbe, RGB 244/241/234; confirmed in the CD manual 2026-12-11) | Grouped/secondary background (`--bg-grouped`) in light mode, inspector background |
   | `--accent` (dark mode) | `#ED6974` | derived: same hue as `#C61826`, lighter | Accent text/links/focus in dark mode |

   Contrast (WCAG 2 formula, computed 2026-12-10; re-check with `explorer/design/contrast.py`):
   `#C61826` on white 5.90:1, on `#F4F1EA` 5.23:1 (pass); white text on `#C61826` 5.90:1
   (pass); `#590D08` on white 14.13:1. **Dark mode:** `#C61826` on `#1C1C1E` is 2.88:1 →
   fails for text, so dark mode uses the derived `#ED6974` (5.57:1 on `#1C1C1E`, 4.56:1 on
   `#2C2C2E`) for text-like accents and keeps `#C61826` only for fills with white text.
   Status colours (success, warning) stay the
   system semantic colours so that red remains the brand and is **not** reused for errors
   alone – errors always carry text + icon.
6. Fonts and icons: the CD typeface (Trade Gothic) is a licensed font and is **not** embedded;
   use the system font stack (`-apple-system, BlinkMacSystemFont, "Segoe UI Variable",
   "Segoe UI", system-ui, sans-serif`) as the skill requires; no SF font files, no SF Symbols;
   one free icon set (e.g. Lucide) with stroke matched to text; no Apple trademark in the app
   name. Owner decision 2026-12-11: the university logo
   is committed to the repo and bundled in the app, and the seal is the app icon (common practice at the
   university); the CD manual rules apply (no alteration, protection zone, geöffnetes Siegel for screens,
   colour version on light grounds). Derived screen assets: `explorer/design/brand/`; originals and the
   manual stay local.
7. D4: Apple design language inside the window; on Windows native title bar and controls
   (optionally Mica), Ctrl shortcuts; on macOS traffic lights, ⌘ shortcuts, app menu.
8. Command map: search ⌘/Ctrl+F, export ⌘/Ctrl+E, settings ⌘/Ctrl+,, reload ⌘/Ctrl+R,
   edit Enter, cancel Esc – every command also in the native menu bar.

**🛑 ⛩ G-D1 – Design brief approved (owner, 2026-12-11, on condition of finalization against the CD manual; done, see `explorer/design/brief.md` §10):** brief, wireframes and tokens approved by the owner;
Heidelberg colour values confirmed against the official CD source; contrast script passes for
all text pairs in light and dark mode (incl. the derived dark-mode accent).

### Step B1 – Workspace (Rust-Core)
- Evolve the P0 prototype into `explorer/`: `crates/explorer-core` (no UI deps),
  `src-tauri` (thin command layer), `ui/` (Svelte + TypeScript + Vite, D3b).
- Crates: `rusqlite` (bundled), `rust_xlsxwriter`, `csv`, `serde`/`serde_json`, `sha2`,
  `minisign-verify`, `uuid` (v7), `chrono` + `chrono-tz`, `directories`, `thiserror`.
- Install Rust (`rustup`) and Node 18+ on the dev machine.
- CI matrix `windows-latest` + `macos-latest` (universal): `cargo test`, `cargo clippy -D
  warnings`, `npm test`, contrast check.

### Step B2 – Snapshot access (Rust-Core)
- Settings: shared folder path (set once per machine, D10), validated by finding a signed
  `manifest.json`.
- Load: verify manifest signature → if `seq` is new, copy snapshot to the local cache → verify
  SHA-256 + size → open the **local copy** read-only; never hold a file in the synced folder
  open. Keep the last good copy.
- Mismatch / not yet synced → keep last good copy, show "Update arriving…".
- `user_version` unsupported or `min_app_version` > app version → "Please update" + offer the
  update from `releases/`.
- Poll the manifest (every 2 minutes and on window focus); offer reload when `seq` changes.
- User guide: set the folder to "Always keep on this device" (Files On-Demand).
- **Tests:** bad signature, checksum mismatch, missing snapshot, unsupported schema, folder
  unreachable (offline start with cache), manifest changes while open.

### Step B3 – Query layer (Rust-Core)
- Port `services/explore.py`: whitelisted columns, bound parameters, facets with counts,
  `(blank)` vs `0`, local-day date filters in Europe/Brussels, classification code/title
  columns, stable paging + sorting, search incl. acronym history and user field values.
- **Parity tests:** shared case file `contracts/fixtures/query_cases.json` runs against
  `fixture.sqlite3` in Python and Rust; identical IDs, order and facet counts required.

### Step B4 – Export (Rust-Core)
- XLSX and CSV of **all filtered rows**, visible columns and sort order, user fields included.
- XLSX: real numbers/dates, text cells as literal strings, `Filter` sheet (filters, row count,
  snapshot `seq` and date, time zone).
- CSV (D12): UTF-8 with BOM, separator from settings (default `;`), formula-injection guard
  (prefix `'` for values starting with `=`, `+`, `-`, `@`, tab, CR); filter summary in the
  file name or a companion `.txt`.
- **Tests:** injection cases; order/columns equal the view; leading zeros preserved; parity
  with the Python filtered export on the fixture.

### Step B5 – Screens and settings (Rust-UI)
- Implement the B0 brief: sidebar, toolbar, virtualised table (~2,000 rows smooth), inspector
  (partners, version history, linked proposal/project, acronym history, user fields), settings
  window, native menus (Tauri menu API) with all commands and shortcuts.
- Respect system settings: light/dark follows the OS (no in-app switch); reduced motion;
  reduced transparency (no glass); text scaling via `rem`. Glass only on toolbar/sidebar.
- Accessibility: names for icon-only controls, visible keyboard focus, full keyboard use of the
  table, status never by colour alone. Each UI PR cites the HIG pages applied.
- **Tests:** UI in a browser against a mocked Tauri backend (`@tauri-apps/api/mocks`) with
  Playwright: axe accessibility scan, screenshots light/dark × narrow/wide, keyboard-only flows
  filter → export and edit → save. Windows app E2E via `tauri-driver`; macOS via manual
  checklist (WebDriver for macOS Tauri apps not assumed).

### Step B6 – Editing and new fields (Rust-Core + Rust-UI)
- Edit user fields with typed inputs; portal fields read-only (per `field_ownership.md`).
- "Add field" sheet → `define_field` operation (D13).
- Local pending queue (per user, `%LOCALAPPDATA%` / `~/Library/Application Support`): pending
  values shown as an overlay on the snapshot with a "pending" marker.
- Write changesets to `inbox/<user>/` atomically (temp + rename); retry when the folder is
  unreachable (offline editing).
- After each new snapshot: read `applied_changesets` → clear applied entries; conflicts go to
  the "Conflicts" view with base / yours / current and actions (re-apply on current / discard).
- **Tests:** generated changesets validate against the JSON schema; offline queue; two users
  edit the same value → the second gets a conflict after ingest and sees it in the app.

### Step B6a – PI entry and match review (Rust-Core + Rust-UI)
- **PI field:** visible column and inspector field for proposals and projects; autocomplete
  from existing PI values in the snapshot (normalised comparison, original spelling shown);
  filter "PI missing" to support data entry; bulk entry: set PI for all selected rows (one
  changeset, one `set_value` per row).
- **Match suggestions view** (sidebar item with count): list of open candidates grouped by kind
  (`same_proposal`, `duplicate`, `resubmission`, `proposal_project`, "PI missing"), sorted by
  score; side-by-side comparison of both records (portal fields, PI, user fields, evidence
  with the signals that produced the score); actions **Accept**, **Reject**, **Skip**;
  wording explains the effect ("Merge into one record" vs "Link as resubmission").
- **Manual match:** context menu on a row → "Match with…" → pick the other record → choose kind
  → `create_match`.
- Merged records are hidden by default (toggle "Show merged"); opening an old ID resolves to
  the survivor via `merged_into`; "Request undo" on a merge → `undo_merge`.
- Decisions are pending until the next published snapshot (same overlay/pending marker as
  edits); a decision overtaken by another user appears in "Conflicts".
- **Tests:** decide → changeset with correct `base_status`; manual match changeset; merged
  record hidden and resolvable; conflict view for a candidate decided elsewhere; parity with
  the Python ingest on the fixture (accept/reject produce the same final state).

### ◆ D18 / Step B9 – Teams and shared field sets (raised by the owner 2026-12-11)
**Need:** several teams use the Explorer. Each team (e.g. the owner and two colleagues) works with
its own set of fields and wants to maintain those fields together; other teams have their own
shared fields. Today every user field is global: visible and editable for everyone (D13), and the
app knows only a self-declared user name (Settings), no logins.

**Constraint (any option):** the snapshot is one file in the shared folder that every app user
can read, and changesets carry a self-declared author. Without authentication, teams can
**organise and guard against mistakes**, but cannot hide data from or stop a determined
colleague. Real access control would need separate shared folders per team with OneDrive
permissions (option C).

**Options:**
- **A – Teams as organisation only.** Teams and their members are published; a field can belong
  to a team; the app shows "My team's fields" first (inspector section, default columns, a
  "Team" filter in the column chooser) and hides other teams' fields by default (one click to
  show). Everyone can still edit everything.
- **B – A + edit guard (recommended).** Fields of a team are editable in the app only by its
  members; ingest rejects a `set_value`/`add_choices` on a team field whose author is not a
  member (conflict with reason, like other conflicts). Global fields (no team, e.g. PI) stay
  editable by everyone. Honest wording in the UI: "Only members of <team> can change this field."
- **C – Real separation.** Per-team shared folders/snapshots with OneDrive permissions; the
  operator publishes several snapshots. Large change to A6/B2/B7; only if team data must be
  confidential.

**Sketch for A/B (contract v1.3, additive):**
- New published tables `teams` (`key`, `label`) and `team_members` (`team_key`, `user`);
  `field_definitions.team_key` (nullable, NULL = global). Alembic revision for the master.
- Operator maintains teams like fields: `portal-sync teams apply <local file>` (git-ignored,
  contains names), idempotent, never deletes silently; moving a field to another team is an
  operator action.
- Users pick their identity from the published member list in Settings (instead of free text),
  so author names match team membership; a user may be in several teams.
- `define_field` gets an optional `team` (only a team the author belongs to; default: the
  author's team if exactly one, else global – decided in the sheet).
- Saved column sets per team ("team view"); export follows the visible columns.
- Ingest (B): membership check for team fields; tests for member/non-member/global.
- **Tests:** contract fixtures with two teams; parity cases for team filtering/visibility in
  Python and Rust; ingest guard; UI: team section, hidden-by-default, read-only for non-members.

**Decided 2026-12-11 (owner):** option **B**; other teams can see a team's fields (hidden by
default, one click); membership maintained by the **operator** via a local file; the owner's
existing list fields become the owner's team fields.

**Added 2026-12-11 (owner): personal fields (step B9a).** Users who are in no team can only
create shared fields (as built). In addition, every user can create **personal fields**: only the
creator can edit them (values, dropdown values, archive); others do not see them by default and
can show them read-only, like another team's fields. They go through the operator like every
other change, so they are backed up. Not real privacy (the snapshot is readable by everyone).
Contract v1.4 (owner of a field definition), new migration, guard in app core and ingest; UI after
G-D2 fixes.

### Step B11 – Self-service team membership (owner 2026-12-12, changes D18)
- **Teams** are created by the operator (`portal-sync teams apply`, file without members is fine).
  Initial teams: three, names in the owner's local `sync/runtime/teams.toml`.
- **Name:** Settings › *Your name* lists the known names (team members and authors of published
  changes from the snapshot) plus **New name…**; a new person types it once.
- **Join a team:** Settings shows the teams; the user joins **one team at a time** (joining another
  leaves the current one) or leaves. New changeset operation (contract v1.6, additive) applied by
  ingest in file order **before** later operations of the same author, so a join followed by edits in
  the same cycle works. Membership is still not security (self-declared names).
- **App prediction:** a pending join counts for the user's own edits and for the peer overlay (D19);
  the inspector shows team fields as editable once the join is sent, marked "pending".
- `teams apply` keeps working for corrections (add/remove members with `--remove-missing`).
- Sequenced after B10 (same files: contract, ingest, Settings).

### ◆ D19 / Step B10 – Edits visible before the cycle, conflicts to the operator (owner 2026-12-12)
Owner: user changes should count as long as they do not clash with other users' changes; only clashes
go to the operator. Today non-clashing changes are already applied automatically by `cycle`; the gap is
**latency** (others see a change only after the next cycle) and **who decides clashes** (today: the
author). Decided:

1. **Peer overlay (app, read-only).** Each app reads the changeset files of all users under
   `inbox/*/` (it still writes only to `inbox/<user>/`), skips those already listed in the snapshot's
   `applied_changesets`, validates them like ingest (schema, size cap, author as ingest derives it,
   team and personal-field guards) off the main thread, and shows their **`set_value` operations on
   existing fields** on top of the snapshot, marked "not yet published" with author and time. Peer
   merges/match decisions, new fields and dropdown values are **not** overlaid (at most listed as
   pending). Default: overlaid values appear in table and inspector; sorting, filtering and export
   keep using published values (as for one's own pending edits) – revisit after the pilot.
2. **Held conflicts (ingest).** A `set_value` whose `base_value_version` is behind the current
   version **and** whose value differs from the current value is no longer a `conflict` for the
   author but **`held`** for the operator (new result status, contract v1.5, additive). Identical
   values stay `noop`. All other refusals (unknown/archived field, team or owner guard, invalid
   value, key clash, stale match decision) stay `conflict` for the author as today.
3. **Operator decides.** `portal-sync conflicts list` / `conflicts resolve <id> --keep current|held`
   (or an explicit value), with the write guards 36 → 2 → 35; the decision is applied and published
   by the next `cycle`; the author's app shows "waiting for the operator" until then, then the result.
4. **One rule, two implementations.** The app's prediction (would apply / noop / held) follows the
   ingest order (files sorted by path, operations in order) and is specified once in
   `contracts/`; parity cases in `contracts/fixtures/`.
5. **Compatibility.** Check what 0.0.6 does with a `held` result (it treats unknown per-operation
   statuses as cleared); raise `min_app_version` only if that misleads users.

### Step B12 – Saved filters (owner 2026-12-12)

Owner decisions: saved filters are **personal and stored on this machine only** (app local storage,
like column widths; no contract change, nothing sent to the operator). A saved filter remembers the
**filter conditions, the search text and the sort order** (not columns, widths or order). There is
**one list for all views**: applying it on Proposals, Projects or "PI missing" uses the conditions
whose columns exist in that view and names the skipped ones. Save / apply / rename / overwrite /
delete from the filter bar; export and import as a JSON file so the list can move between the owner's
Mac and Windows machine. Agent: rust-ui. Done = unit + e2e tests, 4 languages, user guide section.

### Step B13 – Contact person of a proposal (owner 2026-12-12)

The portal's proposal payload carries our organisation's contact person (`proposalPartnerList[]
.contactInfo`: e-mail, first/last name, contact role); it was never mapped. Owner decisions: three
columns **Contact e-mail / Contact name / Contact role**; projects show the contact of their linked
proposal; published like other portal columns (visible to all app users). Display, search and filter
only – not used for matching or PI autofill (that would be a G2 question). Migration `0012`, contract
v1.7 (additive), backfill with `db rebuild-partners`. Backend + core first (B13-backend), UI labels
after B12. Checked by the owner 2026-12-12: `sendContactAuthorized` is a portal permission flag of the
fetching account (may it contact the organisation), not a consent flag of the person; every app user
can see the same contacts in the portal with their own account. Publishing within the university
teams is approved.

### Step B14 – Assign proposals and projects to a team (owner 2026-12-12)

Owner decisions: a record is assigned to **at most one team** (or none). **Anyone may claim an
unassigned record for their team; once assigned, only members of that team (or the operator) may
reassign or release it.** *Changed 2026-12-12 (owner, step B14a): any member of any team may assign,
reassign or release any record to/from any team; concurrent different changes are held for the operator
(D19).* A project **inherits** its linked proposal's team until its own team is set.
Visible and editable through: a **Team column with a coloured badge** (visible by default, both views),
a **team picker in the inspector header**, **bulk assign** for selected rows, and **sidebar views
"My team" and "Unassigned"** for proposals and projects. Sent as changesets like other edits (peer
overlay and held conflicts as in D19). Built after B13-backend (both touch the contract, migrations
and the query columns).

### ⛩ G6 – Core parity
All parity tests (query, export) green on Windows and macOS.

### ⛩ G-D2 – Design review
Skill review mode on screenshots and code, order accessibility → conventions → craft → polish;
no open accessibility or convention findings; report in `explorer/design/reviews/`.

### ⛩ G7 – End-to-end loop
On pilot devices: user A edits a field (standard user) → changeset reaches the operator via
OneDrive → `portal-sync cycle` ingests and publishes → user B sees the value; conflict case
verified; user A enters PIs → next `cycle` proposes a match → user B accepts it → merge visible
to everyone after the next `cycle`, user fields of both records preserved; weekly
`cycle --fetch` with changed portal data → all user fields intact; `recover --from-snapshot`
rehearsal succeeds. Afterwards: 🛑 G2 (matching sign-off) with real PI data.

### Step B7 – Packaging and distribution (Rust-UI)
**Windows (D5, D6, D8):**
- NSIS `-setup.exe`, `installMode: "currentUser"` (never `perMachine`/`both` – they need
  admin), `webviewInstallMode: embedBootstrapper` (silent), languages English + German.
- Locations: program `%LOCALAPPDATA%\EU Data Explorer` (stock Tauri folder; owner 2026-12-11), settings
  `%APPDATA%`, cache/pending queue/logs `%LOCALAPPDATA%`; the app never writes into its program
  folder.
- Registry only `HKCU` (incl. uninstall entry under Settings › Apps); no service, no scheduled
  task; Start menu shortcut for the current user, desktop shortcut optional.
- Silent install for scripted rollout: `setup.exe /S` (still no admin).
- Uninstall removes program + cache, asks about settings, **warns if changesets are still
  pending** and offers to export them.
- Unsigned (D8): the user guide documents the one-time SmartScreen click-path verified in P0.

**macOS:** universal `.app` in a `.dmg`; drag to `~/Applications` or `/Applications` (no admin
for the former); settings `~/Library/Application Support/`; ad-hoc signed; the user guide
documents the one-time "Open Anyway" path verified in P0.

**Updates (D7, revised 2026-12-10):** the tag `v<version>` triggers
`release.yml`, which builds, signs (`make_release.py`, after owner approval) and publishes the
GitHub Release with installer, `latest.json` and `latest.json.minisig`. The app checks the latest GitHub release on start and daily, verifies the minisign
signature and SHA-256, and installs on user confirmation (Windows: per-user NSIS
`/S /UPDATE /R`; macOS: replace the bundle), keeping settings, cache and the pending queue. If
GitHub is unreachable it falls back to `releases/` in the shared folder (same signed format).
First installs: users download the setup from the Releases page.

**CI checks:** `installMode = currentUser`; setup requests `asInvoker`; standard-user silent
install/update/uninstall with before/after diff of `Program Files`, `HKLM`, the user profile;
1.0.0 → 1.0.1 update keeps settings and pending changesets; no `references/hig` content in the
bundle (grep the built resources); bundle contains no keys.

### 🛑 ⛩ G8 – Release readiness
Pilot matrix from P0.3 repeated with the real app on managed Windows 11, Windows 10 and macOS,
standard users: install, first start, folder setup, filter, export XLSX/CSV, edit, update,
uninstall – no admin prompt; only the documented one-time OS warnings.

### Step B8 – Pilot and rollout (QA + owner)
- 3–5 pilot users (Windows + Mac) for two weeks; feedback round; fix list.
- Docs: `docs/user-guide.md` (+ PDF in the shared `docs/`): install click-paths, folder setup,
  "Always keep on this device", editing and conflicts, entering PIs and deciding matches,
  export.
- Decide the future of the FastAPI explorer (retire or keep as developer tool).

### ⛩ G9 – Rollout
No critical pilot findings; user guide and operator runbook complete; first production
release published via `releases/`.

---

## 8. Sequence and parallel tracks

```
0.1 → D0 → 0.2 → G0 → P0 prototype → 🛑 P0.3 pilot devices → G-P0 go/no-go
   │
   ├─ A1 (weekly fetches, 🛑 2–4 weeks) → D1 → G1 → A2 ─┐
   │                                                     │
   └─ A5 contract (incl. PI, match ops) → G3 ─┬─ A3 matching + A4 links ─┐
                                               ├─ A6 cycle/publish/recover/release → A8
                                               └─ B0 → 🛑 G-D1 → B1 → B2 → B3 → B4 → G6
                                                     → B5 → B6 → B6a → G-D2
                                                               D18 ✅ → B9 teams (backend now, UI after i18n)
                                                                         ↓
                          G7 (needs A2, A3, A6, B6a) → 🛑 G2 → B7 → 🛑 G8 → B8 → G9
                                                                                   ↓
                                                            🛑 C0 Lists still needed? → C1 → G4 → 🛑 G5
```

- The A1 waiting time is used for A5, A3 (on synthetic data), A6, B0–B4.
- A3 does not depend on D1: PI-based matching is built in any case; D1 only decides whether
  some links can additionally be made deterministically in A2.
- G2 needs real PI data, so it follows G7 (pilot users enter PIs with the app).
- P0 runs before A5 on a throw-away fixture format; findings flow into A5/B2/B7.
- Phase C starts only after G9 and only if C0 says yes.

---

## 9. Open points (owner)

| # | Question | Needed by |
|---|---|---|
| 1 | Pilot devices available (confirmed): Win 11 and macOS; Win 10 no longer exists (out of scope, see P0.3). Prepare standard (non-admin) accounts | P0.3 |
| 2 | ✅ Shared folder root known (D10). Open: record the macOS path pattern of the same library during P0.3 | P0.3 |
| 3 | ✅ Heidelberg colours (D15). Colours confirmed (CD manual p. 10) and seal/logo approved by the owner 2026-12-11; negative logo derived per manual p. 6 (owner-approved 2026-12-11; replace if K&M supplies an official one); app icon = seal on a sand squircle | G-D1 |
| 4 | ✅ Manual triggers only (D9) | – |
| 5 | Microsoft Lists: decided last (C0); IT prerequisites only if C0 = yes | C0 |
| 6 | ✅ Matching decided by users via PI (D11). Open: who reviews the G1 identity report and the G2 sample | G1 / G2 |
| 7 | Should a second match key besides PI be predefined (e.g. PI e-mail, faculty)? | G2 |
| 8 | ✅ D18 teams decided 2026-12-11: option B, operator-maintained membership, owner's list fields → owner's team | B9 |

---

## 10. Phase C – Microsoft Lists (optional, last; D17)

🛑 **Decision point C0 (owner):** after G9, decide whether Lists is still needed (the Explorer
may make it unnecessary). If **no**: remove the unused sync tables (`sync_targets`,
`sync_links`, `sync_cursors`, `sync_outbox`) in a later migration or leave them dormant – stop
here. If **yes**, continue:

🛑 **Prerequisites (IT / site owner):** app registration, delegated vs. application permissions
(`Sites.Selected` preferred), site/list IDs, a test list and a production list, column mapping.

### Step C1 – Lists adapter (Sync-Lists), stages with own gates
1. **Read** (`portal-sync sync lists --target X --read`): read items via Graph (`httpx` +
   `msal`, token cache in `runtime/`), map internal column names, diff report.
2. **Dry-run:** fill `sync_outbox` from change events; show creates/updates; no cursor advance.
3. **Apply (one-way for portal fields + published user fields):** each item carries the local
   UUID in an indexed column `LocalId`; lookup before create (idempotent after lost responses);
   honour 429 `Retry-After`; `$batch` ≤ 20; store `external_item_id`, confirmed version, target
   hash, ETag, then complete the outbox entry.
4. **Optional two-way user fields:** Graph delta with all `nextLink` pages, `deltaLink` stored
   only after durable processing; three-way compare (base/local/remote); Lists edits become
   changesets internally (same ingest path as app edits); conflicts into `sync_conflicts`.

**Tests:** mocked Graph (`httpx.MockTransport`): lost response + retry → no duplicate; 429;
multi-page delta; manual change of a portal field in the list → overwritten per ownership;
crash after commit → outbox survives; dry-run writes nothing.

**⛩ G4:** full idempotent run against the test list (2nd run: 0 writes).
**🛑 ⛩ G5:** owner approves production list + mapping; `cycle` phase 4 enabled.
