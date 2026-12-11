# Status derived-columns - branch `agent/derived-columns`, not pushed

Read-only derived columns and proposal->project carry-over of user fields, in Python
(`sync/src/portal_sync/services/explore.py`) and Rust (`explorer-core/src/query.rs`, `query/detail.rs`,
`db.rs`) in parity. No Alembic revision, no contract table change. The rules are written down in
`contracts/schema.md` (section "Derived columns and carry-over of user fields").

## What was done
1. **Own partner row** - already per row in both layers (partner `source_key` = record
   `organisation_key`); no setting, no hardcoded PIC. Only change: `ORDER BY p.id` before `LIMIT 1`
   (deterministic if several rows qualify). `query/view.rs` is unchanged: `guess_organisation_key`
   (most frequent key) is only the fallback when no organisation is configured and is not used by
   the derived columns, so B5 open point 1 is answered for these columns.
2. **Columns** (common to proposals and projects):
   `own_role` (label "Rolle", multi enum, default visible, upper case kept: the enum display has no
   title-case mechanism), `own_requested_ec` ("Requested EU contribution (own)"), `own_total_cost`,
   new `granted_ec` ("Granted EU contribution (own)", money, range) and new `call_year` ("Call year",
   int, range). `call_year` uses a SQL function `callyear` registered on both sides
   (`call_year` in `explore.py`, `db::call_year` in Rust), first `-20[0-9]{2}` of the call
   abbreviation (JSON object -> `abbreviation`, else plain text, same as `funding_scheme`).
   `granted_ec`: project = own row; proposal = own row of the project of its single link, else NULL.
   Acronym and title were already separate default columns.
3. **Carry-over** (projects only): effective value = own non-blank value, else the value of the single
   linked, non-merged proposal's non-archived field with the same key and type. Used by sort, filters,
   facets and export (they all go through `raw_expr`). `query/detail.rs`: `UserFieldValue.inherited_from`
   (proposal id or null). Edits: `edit.rs` reads the cell version of the project's own cell and
   writes `entity_type: project`; nothing writes to the proposal (checked, test below). I did not touch
   `changeset.rs`, `edit.rs`, `changesets.py`, `changeset.schema.json`.
4. **UI (minimal):** `inherited_from` in `ui/src/lib/types.ts`, `ipc-shapes.json`, mock backend; the
   inspector shows an inherited value greyed out with "(from proposal)". Mock label "Rolle".

## Fixture / golden
`build_fixture_db.py` (append-style but see below): project user fields `notes`, `priority`, `amount`
(text; a number on proposals), one own project value (`j1` notes), 5 links in total
(p2->j2 inherits, p4+p5->j3 two links, p3(merged)->j4, p5->j5 type mismatch), own partner rows on
j2 and j5, call identifiers with years (ERC-2026-STG, SYN-CALL-2-2025-2026, LEGACY-CALL-2019,
HORIZON-CL4-2024-DATA-01). `query_cases.json`: 132 -> 159 cases (+27) and 11 -> 13 exports.
**Golden diff of the existing cases is NOT additions only** (reviewed cell by cell by script): the only
changes are the new call identifier texts in rows, `partner_rows` 0->1 and own_role/own_*
values for j2/j5, a changed total/ids in `partner_rows_zero` (3 -> 1) and `sort_partner_rows_desc`, a new
`field:priority` facet for projects, and the renamed header in the three XLSX export cases.
`test_ops_publish.py`: `field_values` 21 -> 22.
New explicit tests: `test_call_year_...`, `test_derived_columns_...`, `test_carry_over_rules` (Python,
readable assertions on the golden values) and `explorer-core/tests/carry_over.rs`
(inspector `inherited_from` for each rule, edit writes the project's cell with base version 0).

## Tests (worktree, `PYTHONPATH=<worktree>/sync/src`, checked `portal_sync.__file__`)
- `pytest` (sync): all pass; `ruff check .` clean.
- `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings` clean;
  `cargo test --workspace` (REQUIRE_PYTHON_PUBLISHER=1) all ok incl. `query_parity` and `export_parity`
  against the regenerated golden file.
- UI: `npm run check` 0 errors, `npm test` 25 passed, `npm run build` ok, `npm run test:e2e` 20 passed
  (the e2e run rewrites `explorer/design/reviews/B5/*.png`; reverted, not committed).

## Open points / decisions for the owner
1. **Defaults:** `call_year` and `granted_ec` are NOT default-visible (default columns would change
   every golden case); flipping them is a one-line change per side plus `UPDATE_QUERY_CASES=1`.
2. **Label language:** `own_role` is literally "Rolle" as requested, the others are English; say if
   the UI should be consistent (e.g. "Role").
3. **Role case:** shown as `COORDINATOR` etc.; title case would need a display mapping for enum
   columns (facet values and filter values are the raw values).
4. **Free-text search** matches a project's *own* user-field values only, not inherited ones.
5. `granted_ec` on proposals counts all links of the proposal (also to a merged project); a merged
   project end is not excluded (spec said "exactly one link"). Merging normally re-points links.
6. A cleared own project value falls back to the inherited value again (documented in schema.md).
7. `own_requested_ec` exists also on projects (identical to `granted_ec` there).
8. Fixture counts changed (`field_values` 22, 5 links, project field definitions): other branches that
   touch the fixture (`fields-v1.2`) may need to merge `build_fixture_db.py`/`query_cases.json`
   (regenerate the golden file after merging, review the diff).
