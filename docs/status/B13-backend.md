# B13-backend: contact person of a proposal (contract v1.7)

Branch `agent/B13-backend`. Backend + core only; no UI screens, i18n or user guide.

## What was done
- **Migration 0012** (`sync/src/portal_sync/persistence/migrations/versions/0012_proposal_partner_contact.py`):
  nullable `contact_email`, `contact_name`, `contact_role` on `proposal_partners`; model updated.
  Tested up/down on a scratch DB with data (`tests/test_contact_person.py`) and on the existing migration
  tests (head is now `0012`).
- **Mapping** (`domain/fields.py`): `build_contact_values` (strip, empty -> NULL, name = "First Last" trimmed,
  NULL when both blank, non-object `contactInfo` -> all NULL). Used by `build_partner_values` for proposals only.
- **Backfill**: `portal-sync db rebuild-partners` fills the columns from `source_payload_json` (test: re-import is
  reported unchanged and leaves rows empty; rebuild fills them; record version unchanged). Runbook section
  "Contact person of a proposal ... one-time backfill" (`db backup`, `db upgrade`, `db rebuild-partners`, publish).
- **Contract v1.7** in `contracts/schema.md` (additive; `user_version` stays 1). Guard 5 / snapshot builder needed
  no code change: the whitelist is per table and strips only `data_json`, so the columns are published (asserted
  in `test_ops_publish.py`). Fixture DB: contacts (`@example.org`, invented names) on p1-p5, new unlinked project j6.
- **Explore** (`services/explore.py`) and **Rust core** (`query.rs`): `contact_email` / `contact_name` (contains
  filter), `contact_role` (multi-select), searchable by free text, exportable (they are normal columns, so XLSX/CSV
  follow). Visible by default in Proposals, hidden in Projects. Placed after `own_role`.
- **Rule for projects** (documented in schema.md, identical in Python and Rust): among linked proposals only
  non-merged ones; latest `submission_date` (integer, NULL last), then lowest proposal id; the proposal is chosen
  first, no fallback if it has no own row/contact; unlinked/only-merged -> empty. Tie-break tested in
  `test_contact_person.py`.
- **Golden cases**: 17 new cases in `contracts/fixtures/query_cases.json` (with contact, without contactInfo, one
  link, two links where the later submission wins, merged proposal, unlinked, search by e-mail/name/role, contains,
  role facet, sort, error cases). Goldens regenerated with `UPDATE_QUERY_CASES=1`; diff reviewed (project
  count 5 -> 6 because of j6, new columns in the default proposal rows/exports).

## Decisions
- `contactInfo` of **project partners is not mapped**: `project_partners` has no contact columns (migration scope
  was `proposal_partners`; the projects payload has no person contact; the displayed project contact comes from the
  linked proposal). Add columns later if wanted.
- `contact_role` is a multi-select (3 portal values) rather than a contains text filter; e-mail and name use contains.
- **`normalizer_version` is NOT bumped**: the record hash does not include it, so a bump would not make the importer
  refresh partner rows; changing the hash instead would flag every record as changed. Unchanged records never get
  their partner rows rewritten, so the one-time `db rebuild-partners` is required. Without a retained payload the
  record is skipped and its contact stays NULL until the record changes in the portal (stated in the runbook).
  Optional follow-up if you want it automatic: let the importer refresh partner rows of unchanged records.

## Version skew
- (a) **0.0.7 against a post-0012 snapshot: keeps working.** 0.0.7 reads partner tables only with explicit column
  lists (`query.rs`, `query/detail.rs`); the only `SELECT *` is on `proposals`/`projects` (overlay). Verified
  empirically: tag `v0.0.7` checked out in a scratch worktree, its `explorer-core` test suite run against the fixture
  DB built with migration 0012 + the new fixture: no "no such column" and no failure other than golden counts that
  changed because of the new fixture project j6. The new columns are ignored (0.0.7 just shows no contact).
  `user_version` stays 1, so the app's version gate does not trigger.
- (b) **New core against a pre-0012 snapshot:** `Context.has_contact_columns` (PRAGMA table_info on
  `proposal_partners.contact_email`); missing -> contact columns are NULL. Test
  `contact_columns_are_null_on_a_snapshot_before_contract_v1_7` (columns dropped from the fixture): display, sort,
  contains/multi filter, search and facets work for both entities.
- Python explore always runs on an upgraded master; no skew handling there.

## Tests
- `sync/`: `ruff check .` clean; `pytest -q -rfE -p no:cacheprovider` exit 0.
- `explorer/`: `cargo fmt --check` ok, `cargo clippy --workspace --all-targets -- -D warnings` ok,
  `cargo test -q --workspace` (REQUIRE_PYTHON_PUBLISHER=1, worktree PYTHONPATH) all green.
- `explorer/ui`: `npm ci`, `npm run check` (0 errors), `npm test` (187 passed). No IPC shape change.
- Existing tests adapted: head revision 0012, fixture counts (projects 6, publish records 12, view_detail projects 6),
  legacy-DB test drops the contact columns like it does for earlier migrations.

## Open points for the owner / other agents
- UI labels: `col.contact_email|contact_name|contact_role` are not in i18n (another agent owns `i18n/*.ts`); the
  columns carry the English labels "Contact e-mail", "Contact name", "Contact role" from core. Check that the UI
  falls back to the core label for keys without i18n entry, or add the keys.
- `explorer/ui/src/mock/backend.ts` mock has no contact columns (not needed to compile).
- Owner of the master: run the backfill from the runbook once after `db upgrade`.
