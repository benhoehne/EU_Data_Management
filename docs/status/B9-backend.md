# B9-backend: teams (contract v1.3), operator command, Rust core

Branch `agent/B9-backend`. Owner decision D18 (2026-12-11), option B. Backend only; the UI follows.
Teams are a guard against mistakes, not security (no logins, self-declared author); the docs say so.

## What was done
- **Contract v1.3 (additive)**, `contracts/schema.md` (v1.3 section, `field_definitions` table,
  header), `changeset.schema.json` (`define_field.team`), `field_ownership.md` (rule 5), example
  changeset (team on the sample `define_field`), fixture builder (teams `team_a` = alice, bob;
  `team_b` = carol; dave in none; team field `review_state` of `team_a`; `pi`, `notes`, `priority`
  stay global). The manifest needs nothing (no new key, `schema_version` stays 1).
- **Alembic `0009`** (`persistence/migrations/versions/0009_teams.py`): tables `teams`,
  `team_members` (FK to `teams.key`), nullable `field_definitions.team_key` (plain column, no
  rebuild). Models updated. Tables added to `OPTIONAL_PUBLISHED_TABLES` (as `acronym_history`);
  `recover` restores them.
- **Ingest** (`ops/changesets.py`, `services/user_fields.py`): `define_field` with `team` (team must
  exist, author must be a member), `set_value` / `add_choices` / `archive_field` on a team field by a
  non-member are conflicts ("only members of <label> can change this field"). A definition with an
  existing key but another team is not merged (conflict).
- **`portal-sync teams apply <file> [--dry-run] [--remove-missing] [--move-fields]`**
  (`ops/teams_apply.py`, `teams_cli.py`). Same guards as `fields apply`; the shared skeleton moved
  to `fields_apply.run_on_master` (lock, handover exit 36, one transaction, dry run on a copy).
  Members missing from the file are only reported unless `--remove-missing`; moving a field to
  another team needs `--move-fields`; fields missing from the file stay in their team (reported);
  `pi`/match keys, portal and archived fields are refused. Assignment writes an `edit_log` row
  (`op` `set_team`). `sync/teams.example.toml`, row in `docs/local-files.md`, section in
  `docs/operator-runbook.md`.
- **Rust `explorer-core`**: new `teams.rs` (`load_teams`, `members_of`, `is_member`,
  `teams_of(conn, user)`, `edit_refusal`, `user_key`). `FieldDef.team_key`, `Operation::DefineField.team`,
  `NewField.team`. `Editor` refuses (clear error, same wording as the ingest) `set_value(s)`,
  `add_choices`, `archive_field` on a team field and `define_field` with a team for a non-member or
  an unknown team; the user is `queue.user()` (= the changeset author). Older snapshots (no tables,
  no column) are read as all-global. `create_fields_for_team` threads a team through the sheet
  helper; `create_fields` is unchanged.
- **Exposed to the UI, additively** (all keys are left out of the JSON for global fields, so the IPC
  shapes in `ui/src/lib/ipc-shapes.json` and the shape tests did **not** change; the UI types should
  add them as optional): `FieldDef.team_key`; `EditField.team_label` + `editable_by_me` (inspector
  editing state); `query::detail::UserFieldValue.team_key/team_label/editable_by_me`
  (`record_detail_as(conn, ctx, id, Some(user))`; `record_detail` is unchanged, the flag is then
  absent); `Column.team_key` and `UserField.team_key` (column chooser, user-field columns only).
  `src-tauri/src/browse.rs` `get_record` now calls `record_detail_as` with the current user (one line).
  No new Tauri command, no UI file touched.
- **Column attribute parity**: Python `explore.Column.team_key` / `UserField.team_key`, golden
  `column_team_keys` in `contracts/fixtures/query_cases.json` (regenerated with
  `UPDATE_QUERY_CASES=1`; the diff is only the new `review_state` facets plus that block), checked by
  `test_query_cases.py` and `query_parity.rs`.

## Tests
- `sync/tests/test_teams.py` (36 cases): migration on a copy of a populated 0008 database (nothing lost,
  all fields global, downgrade ok), snapshot publishes the tables, ingest member/non-member/global,
  `add_choices`, `archive_field`, `define_field` (team, unknown team, no merge across teams), name
  matching (`Person 1` vs `Person_1`), `teams apply` (create, idempotent, members reported/removed,
  label, move needs flag, unknown/match-key/archived fields, dry run, validation, handover exit 36,
  lock, CLI exit codes, example file). Also `test_ops_recover` (teams restored), `test_contract`
  (schema mutations for `team`), version bumps in three tests (0009; one snapshot count 22 -> 23).
- `explorer-core/tests/teams.rs` (6): members/`teams_of`; **Editor vs real Python ingest** for four
  users (member applied, non-member refused locally *and* conflict at ingest with the same reason,
  queued through an unguarded queue as an older app would, plus a global-field edit in the same
  changeset that is applied for all four; then `reconcile` / `conflict_views` / `resolve_conflict`
  for the non-members: reason shown, only "Discard" offered, "Re-apply" refused); `add_choices`/`define_field`; defined team
  field ingested; views expose `team_key`/`editable_by_me`; pre-v1.3 snapshot. Unit tests in
  `changeset.rs`, `teams.rs`; `query_parity.rs` column test.
- Results: `pytest` all green, `ruff check .` clean; `cargo fmt --check`, `cargo clippy --workspace
  --all-targets -- -D warnings`, `cargo test --workspace` (with `REQUIRE_PYTHON_PUBLISHER=1`, incl.
  `g7_rehearsal`) green; `npm run check` 0 errors, `npm test` 89 passed.

## Compatibility of installed apps (checked against the tags and `main`)
- Evidence: `git grep "SELECT \*" v0.0.3 -- explorer/crates explorer/src-tauri` finds nothing outside
  tests; the same on `af8584e` (main before this branch) finds only `overlay.rs:187`
  (`SELECT * FROM proposals|projects`, unchanged tables). `field_definitions` is read with explicit
  columns in `query.rs`, `fields.rs` (`FIELD_SQL`), `detail.rs`, `edit.rs`.
- Tags `v0.0.2`, `v0.0.3`: read-only apps; the only readers of `field_definitions` select explicit
  columns (`SELECT id, key, label, type ...`, `EXISTS (... JOIN field_definitions ...)`), and the
  new tables are never touched. A snapshot with the new tables/column is read as before.
- Current `main` (0.0.4 before this branch): `fields.rs` `FIELD_SQL` and `query.rs`/`detail.rs`
  select explicit columns too; the only `SELECT *` is on `proposals`/`projects` (unchanged tables).
  I did not run the old binary against a v1.3 snapshot, this is a code reading; the app-side
  fallback of the new code (snapshot without the column/tables) is tested.
- An older app shows team fields as editable; its edits become conflicts at ingest with the clear
  reason, visible in the Conflicts view. **My view: acceptable, `min_app_version` need not rise**
  (nothing breaks, no data is lost; the cost is a confusing round trip for non-members on old
  apps). Raise it only if the owner wants non-members never to see an editable team field; the
  coordinator decides. An *operator* older than this branch rejects `define_field` with `team`.

## Decisions I took / open points for the owner
0. **`archive_field` on a team field is guarded too.** The task and D18 named only
   `set_value` / `add_choices` (and `define_field`); I extended it because otherwise a non-member
   could hide a team's field. One `if` in `_op_archive_field` (Python) and `Editor::archive_field`
   (Rust) plus the schema/doc sentences to drop it if the owner disagrees.
0b. **IPC shapes.** The new keys (`team_key`, `team_label`, `editable_by_me`) are *omitted* for global
   fields, so `ipc-shapes.json`, the mock and both shape tests are unchanged. The shape tests pass
   only while the first checked element is global (`pi`/`amount` today); once a team field is the
   first element they need the optional keys listed. Alternative: always emit (null/true) and
   update `ipc-shapes.json`, `types.ts` and the mock together in the UI step.
0c. **Re-applying a conflict** (`reconcile::resolve_conflict`, `ReapplyOnCurrent`) also goes through
   the team check, and `conflict_views` no longer offers that action for a team field of a team the
   user is not in (only "Discard"). Found in review; tested end to end.
1. **Names.** The app writes the *sanitised* user name as author (`Person 1` becomes `Person_1`,
   umlauts become `_`). Membership therefore compares `user_key(name)` (the same reduction,
   ASCII lower case) on both sides; documented. Consequence: two different names with the same
   reduction are one member. Better than failing silently for every name with a space. The planned
   "pick your identity from the member list in Settings" would remove the ambiguity.
2. **`archive_field` on a team field is guarded too** (spec named only `set_value`/`add_choices`);
   otherwise a non-member could hide a team's field. One `if` in `_op_archive_field` and
   `Editor::archive_field` to drop it.
3. A **match key** cannot be assigned to a team (`pi` stays global); `teams apply` refuses it.
4. `teams apply` never un-assigns a field and never makes a team field global again (only
   `--move-fields` to another team). If you want "make global" say so.
5. A field's `team_key` has no foreign key (plain column); an unknown team label falls back to the key.

## For the UI step
- Add optional `team_key`, `team_label`, `editable_by_me` to `FieldDef`, `UserFieldValue`,
  `EditField`, `Column`, `UserFieldDef` in `types.ts` and the mock (shapes JSON unchanged until a
  fixture field with a team is the first element of a checked list).
- A Tauri command for `teams_of(user)` and for the member list (Settings identity picker) is not
  added; `explorer_core::teams::{load_teams, members_of, teams_of}` are ready. The "new field"
  sheet needs `create_fields_for_team`.
- `editable_by_me` is absent (not `false`) when the user is unknown or the field is global.
