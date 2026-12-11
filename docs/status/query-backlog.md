# Status query-backlog - branch `agent/query-backlog`, not pushed

Python query layer (`sync/src/portal_sync/services/explore.py`) and Rust query/export layer
(`explorer/crates/explorer-core`) changed together; the shared golden file
`contracts/fixtures/query_cases.json` now has 132 query cases (+36) and 11 export cases (+1).
All pre-existing golden values are unchanged (the diff of the file is additions only).

## What was done
1. **Unicode case-insensitive search (both sides).** SQLite `lower()`/`LIKE` fold ASCII only, so a
   SQL function `ufold` is registered on every SQLite connection: Python `str.lower()`
   (global `Engine` "connect" listener in `explore.py`), Rust `str::to_lowercase()`
   (`db.rs`, registered in `open_readonly` and `Context::load`). Used by free-text search (columns,
   classification parts, user-field values, partner names, acronym history) and all `_contains`
   filters. **Decision: Unicode lower case, not full casefold** - `ökologie` finds `Ökologie`, but
   `ß` and `ss` do not match each other (`straße` finds only `straße`, `STRASSE` does not find it).
   Rust std has no casefold; full casefold would need an extra crate whose output would have to be
   verified against Python. Sorting still uses SQLite `lower()` (ASCII) on both sides, identical
   order on both, so unchanged (see open points).
2. **Acronym-history search.** The brief said it exists in Python; it did not (neither side).
   Added on both sides: `acronym_history` rows of the record (`entity_type` is the plural name,
   unlike `entity_field_values`). Rust skips this part if a snapshot has no `acronym_history`
   table (`Context.has_acronym_history`, tested). `acronym_history` is not described in
   `contracts/schema.md` (not edited; see open points).
3. **Typed user fields.** `number` and `date` user fields now get kinds `number` / `day` with a
   range filter (`field:<key>_min` / `_max`) instead of a text "contains" filter, and sort by value.
   Registered SQL functions `unum` / `uday` implement one strict grammar on both sides:
   - number: `[+-]digits[.digits][e[+-]digits]`, finite, no spaces, no thousands separator, no
     decimal comma (`12,5` is NOT a number), no `nan`/`inf`.
   - date: exactly `YYYY-MM-DD`, ASCII digits, real calendar date, year 1..9999. Plain calendar day,
     no time zone, inclusive bounds.
   - Unparsable and blank values sort last (both directions) and are excluded by range filters;
     unparsable values are displayed (and exported) as their original text; parsable numbers are
     numbers (XLSX: real numbers; `day` values are real XLSX dates when valid).
   - Range bounds use the same grammar; an invalid bound is an error. `_contains` / multi on a
     number/date field is an error now.
   - Date-filter bounds of the portal date columns (`..._date_min`) are now strict `YYYY-MM-DD` in
     Python too (Python 3.11+ `fromisoformat` accepted `20260101`; Rust never did).
4. **Merged records hidden in the old web UI.** The rule (`merged_into IS NULL`) was already in
   `explore.build_where` since B3, so list, facets and export hide them. New: the single-record
   endpoint `/api/<dataset>/record/<id>` now returns 404 for merged records. No parameter was
   added (nothing needs the opposite behaviour). Test: `test_merged_records_are_hidden_in_the_web_ui_like_in_the_explorer`.
5. **CSV decimal separator.** `CsvOptions::default()` is now `;` + decimal comma. `CsvOptions::
   with_decimal_separator('.')` selects the point; `with_separator(',')` forces the point (a
   decimal comma next to a comma separator is ambiguous; combining them explicitly is refused).
   Only `Cell::Float` (money, user numbers) is affected; integers, text and dates are unchanged;
   unparsable user-number text is never reformatted. XLSX unchanged (real numbers). There is no
   Python CSV export (only XLSX), so nothing to change on the Python side. D12 row in the plan updated.
   `Settings` was NOT extended (it is built as a struct literal in `src-tauri/src/commands.rs`);
   the UI can pass the option to `CsvOptions` - rust-ui please wire a setting.

## Fixture / golden (append-only)
`build_fixture_db.py`: two proposal user fields `amount` (number) and `due_date` (date) with
values on the five visible proposals (9, 10, 100.5, `12,5`, blank / dates incl. `31.12.2025` and
`2026-02-30`), and `acronym_history` rows (incl. unicode, a merged record, another organisation, a
project). Keys `budget`/`deadline` were avoided because `test_ops_changesets.py` defines them.
Visible totals and facets did not change. Cases: unicode search (6), acronym history (7),
typed number/date sort/filter (13), typed errors (10), one XLSX export case.
Side effect: `sync/tests/test_ops_publish.py` expects `field_values` 21 (was 12).

## Tests (from the worktree)
- Python: `cd sync && PYTHONPATH=<worktree>/sync/src /Volumes/LUCARIO/Github/EU_Data_Management/.venv/bin/python -m pytest -q` -> all pass;
  `... -m ruff check .` -> All checks passed. (`import portal_sync` verified to resolve inside the
  worktree; the shared venv's editable install points at the main checkout.)
- Rust (from `explorer/`): `PYTHON=/Volumes/LUCARIO/Github/EU_Data_Management/.venv/bin/python REQUIRE_PYTHON_PUBLISHER=1 PYTHONPATH=<worktree>/sync/src cargo test --workspace` -> all ok
  (the parity tests build the fixture with the worktree's builder and `sync/src`);
  `cargo fmt --check` ok; `cargo clippy --workspace --all-targets -- -D warnings` ok.
- Golden file regenerated with `UPDATE_QUERY_CASES=1 pytest tests/test_query_cases.py`, diff reviewed:
  additions only.

## Behaviour changes to know about
- rust-ui: `Kind` has two new serialised values `number` and `day`; user fields of type number/date
  now have `filter: range` (not `contains`) - the filter UI needs a range input (number / date) for them.
- Search is now case-insensitive for non-ASCII letters (also in the old web UI); web record endpoint 404 for merged.

## Open points
- `ß`/`ss`: owner may want full casefold (`STRASSE` finds `straße`); needs a casefold implementation
  verified on both sides (e.g. a Rust crate; Python `str.casefold`).
- Sorting of text columns is still ASCII-lower-case then byte order (same on both sides); German
  sorting (`ä` next to `a`) would need a collation; not requested.
- `acronym_history` is not in `contracts/schema.md` / the contract agent's text; if Explorer snapshots
  should guarantee it, the contract agent should add it (additive table).
- Settings: a persisted CSV decimal-separator setting is not added (UI/Tauri-owned struct).
