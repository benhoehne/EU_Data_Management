# B9a-backend: personal fields (contract v1.4), migration 0010, guard in ingest and app core

Branch `agent/B9a-backend`. Owner decision 2026-12-11 (plan D18 / B9a). Backend only: **no Svelte
screen was touched**. Personal fields are a guard against mistakes, not privacy (the snapshot is
readable by everybody; the author is a self-declared name). Users in no team still cannot create
team fields.

## What was done
- **Contract v1.4 (additive)**: `field_definitions.owner_user` (nullable, the *sanitised* creator
  name, compared with `user_key` exactly like team membership; exclusive with `team_key`).
  `define_field.personal` (boolean) in `changeset.schema.json`: the owner is always the changeset
  author, there is no free-text owner; `personal: true` excludes `team` and `is_match_key: true`.
  `schema.md` (v1.4 section, header, table row, migration list), `field_ownership.md` (rule 5),
  sample changeset (a personal `define_field`), fixture builder (personal text field `alice_todo` of
  alice, who is also in `team_a`; bob is the team member who is not the owner), golden
  `column_owner_users` in `query_cases.json`. The snapshot needs no whitelist change
  (`field_definitions` is published as a whole). Manifest unchanged.
- **Alembic `0010_personal_fields`**: one nullable column, no rebuild; downgrade drops it. Models updated.
- **Ingest** (`services/user_fields.py`, `ops/changesets.py`): `team_edit_conflict` became
  `edit_conflict`. `set_value`, `add_choices`, `archive_field` on a personal field by another author
  are a conflict: `only <owner_user> can change this personal field` (stored name). Team members who
  are not the owner are refused too. `define_field` with `personal` stores the author as owner (via
  `sanitize_name`), merges only into an identical definition of the same owner, otherwise conflict
  (`key 'x' already exists as a personal field of alice` / `as a shared field` / `as a team field`).
- **`fields apply`** supports it (simple): `personal_for = "Person 1"` in a `[[field]]`. Never
  changes the owner of an existing field; a file that disagrees with the stored owner is an error
  (nothing written). `teams apply` refuses to assign a personal field to a team. Runbook,
  `fields.example.toml` (commented example) and `local-files.md` updated.
- **Rust `explorer-core`**: `FieldDef.owner_user` and `FieldDef.scope`; `teams::FieldScope`
  (`shared`, `my_team`, `other_team`, `my_personal`, `others_personal`), `field_scope`,
  `field_access` (replaces `field_team_info`), `FieldScope::editable`. `edit_refusal` covers personal
  fields (same wording as the ingest), so `Editor` (`set_value(s)`, `add_choices`, `archive_field`),
  re-apply in `reconcile` and `conflict_views` follow automatically. `Operation::DefineField.personal`
  (validated: not with team, not with match key), `NewField.personal`, pending definitions carry the
  author as owner. `editing_view::create_fields_owned` + `Ownership {Shared, Team, Personal}`
  (`create_fields` / `create_fields_for_team` unchanged). Older snapshots (no column) are read as
  nothing personal.
- **Views/IPC**, all keys left out for a shared field (the shapes of shared fields did not change):
  `owner_user` on `FieldDef`, `Column`, `UserField`, `UserFieldValue`; `scope` (+ `editable_by_me`) on
  `UserFieldValue` and `EditField` (user known), `scope` on `list_fields` entries (field catalogue).
  Tauri `define_field` takes `personal: Option<bool>` (error if also `team`), `#[allow(clippy::too_many_arguments)]`
  because the UI calls it by named arguments. No new command.
- **UI types and mock (no screens)**: `types.ts` (`FieldScope`, optional keys), `ipc-shapes.json`
  (new `...Personal`, `...Scoped` variants; `UserFieldValueTeam` and `EditFieldTeam` gained `scope`),
  mock backend: personal field `private_todo` of "Alice Example", `scope`, the refusal wording,
  `define_field` with `personal`. `view_detail.rs` now looks up the global field `notes` instead of
  index 0 (index 0 became the personal field `alice_todo`).

## Tests and results (final commit)
See the end of this file for the exact commands and counts.
- `sync/tests/test_personal_fields.py` (24): migration on a copy of a populated 0009 db and **on a
  copy of the fixture master (downgrade to 0009, upgrade; fields, values, team_key, edit log survive,
  `owner_user` NULL, integrity and foreign-key checks clean)**, snapshot carries the owner, owner /
  bob (same team) / carol / dave, add_choices and archive by non-owner, owner compared like a member
  (`Person_1` = `person_1`), define (author is owner, free-text owner rejected, personal+team
  rejected, user in no team may, merge rules), `fields apply` (idempotent, owner never changed,
  validation), `teams apply` refusal. Also `test_contract` (4 schema mutations), `test_ops_recover`
  (owner restored), `test_query_cases` (golden), version bumps to 0010, one snapshot count 23 -> 24.
- `explorer-core/tests/teams.rs` (+6): **Editor vs the real Python ingest** for four users (owner
  applied, others refused locally and conflict at ingest with the same reason, queued unguarded as an
  older app would; then `reconcile`/`conflict_views`/`resolve_conflict`: reason shown, only
  "Discard"), archive, define personal (file has `personal: true`, no owner; ingested with owner),
  views/scopes for four users, a **v1.3 snapshot (`team_key` present, no `owner_user`)**, and the
  existing pre-v1.3 test extended. `ipc_teams.rs` (+1), `query_parity.rs` (owner golden),
  `changeset.rs` unit tests, `teams.rs` unit test for scopes.
- Vitest `ipc-shapes.test.ts` (+3): shapes for personal fields (owner and non-owner), refusal wording,
  define with `personal`.
- Playwright (`npm run test:e2e`): 45 passed, 17 skipped, **7 failed; the same 7 fail on the base
  commit `0499ddc`** (700 px "inspector not visible" in `screens`, `editing`, `i18n` specs); not
  caused by this branch (the design-fix agent is changing those screens). The run overwrote tracked
  review screenshots under `explorer/design/reviews/`; they were restored with `git checkout`.

## Compatibility of installed apps
- Evidence (run, not only read): `git grep "SELECT \*" v0.0.4 -- explorer/crates explorer/src-tauri`
  finds only `overlay.rs:187` (`SELECT * FROM proposals|projects`, unchanged tables), the same at
  base `0499ddc`. `field_definitions` is read with explicit column lists (`fields.rs`, `query.rs`,
  `detail.rs`); `v0.0.4` already checks `column_exists(..., "team_key")`. So a v1.4 snapshot opens in
  0.0.4. The old binary itself was not run against a v1.4 snapshot.
- 0.0.4 shows a personal field like a shared one and lets everybody queue edits; those edits (and
  archive/add_choices) are conflicts at ingest with the reason above. The new-app fallback (snapshot
  without the column) is tested twice (no teams at all; v1.3).
- An operator older than this branch rejects `define_field` with `personal` (schema) and would not
  enforce the owner. `min_app_version` is unchanged (my view: acceptable, same as v1.3).

## Decisions for the owner (please confirm)
1. **Shared key namespace.** Personal fields live in the `(entity_type, key)` namespace of all
   fields: two users cannot both have `my_note`, and a user can collide with a personal field of
   somebody else that is hidden from them by default (message: `key 'x' already exists as a
   personal field of alice`). Alternative: scope uniqueness by owner (needs a unique-index change
   and key lookups everywhere). Not done.
2. My own additions beyond the task: `personal` excludes `is_match_key`; `teams apply` refuses
   personal fields; `fields apply` never changes an existing owner; a team member who is not the
   owner has no extra right.
3. **Downgrading 0010 turns personal fields into shared ones** (owner lost). Only matters for a
   rollback; tested.
4. **Until the UI step, the current screens do not hide other users' personal fields**: they show
   them like shared ones (the data is there: `owner_user`, `scope`, `Column.owner_user`).
   `api.ts` does not pass `personal` yet. The mock now contains the personal field `private_todo` in
   its default data, so the existing screens render one more field.
5. `min_app_version` stays as it is (see above).
6. Personal field values are not private: anybody can read them in the snapshot or the export.

## For the UI step
- Use `field.scope` (`list_fields`), `EditField.scope` / `editable_by_me`, `UserFieldValue.scope`;
  for columns `Column.owner_user` plus the field list for `scope` (the column itself carries no
  scope; match `field:<key>` to `list_fields` or compare the sanitised user name).
- "New field" sheet: a "Personal" choice next to the team picker -> `define_field({..., personal: true})`
  (exclusive with `team`); users in no team may use it.
- Other users' personal fields: hidden by default, "show" = read-only (`editable_by_me: false`).

## Final run (committed state, all green)
`ruff check .` clean; `pytest` (from `sync/`) all passed (see count in the hand-off); `cargo fmt --check` ok;
`cargo clippy --workspace --all-targets -- -D warnings` clean; `cargo test --workspace --no-fail-fast`
with `REQUIRE_PYTHON_PUBLISHER=1`: exit 0, 21 result lines ok, 192 tests; `check_bundle_config.py` OK;
`npm run check` 0 errors; `npm test` 146 passed (12 files). Playwright: see above (7 pre-existing failures).
