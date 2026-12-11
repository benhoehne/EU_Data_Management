# B9-ui: teams in the app (status report)

Branch `agent/B9-ui`, not pushed. `progress.md` not edited. Synthetic data only. No contract, migration or ingest change.
Owner decision D18 (option B): teams organise fields; only members change a team's fields; global fields stay open; no logins, so the wording is honest ("Only members of <team> can change this field.").

## What was done
**Core (additive):** `teams::team_views(conn, user)` / `TeamView {key,label,members,mine}` (+ unit test).
**Tauri (async):** `list_teams` and `my_teams` (empty without a snapshot or for a pre-v1.3 snapshot); `define_field` takes an optional `team` and calls `create_fields_for_team` (the core still refuses a non-member). `browse::with_snapshot` is now `pub(crate)`.
**IPC types:** `team_key`, `team_label`, `editable_by_me` are optional in `types.ts` (`Column`, `UserFieldDef`, `UserFieldValue`, `FieldDef`, `EditField`), plus `Team`, `TeamView`. `ipc-shapes.json` gained the team variants (`ColumnTeam`, `UserFieldDefTeam`, `UserFieldValueTeam`, `FieldDefTeam`, `EditFieldTeam`, `Team`, `TeamView`); both variants are checked: Rust `tests/ipc_teams.rs` (real serialisation on the contract fixture, global and team element) and the Vitest shape tests (mock). The shape tests no longer depend on the first element being global.
**UI:**
- Settings: the name is a picker over the published members (option text shows the team(s)); "Other..." gives a free text for people in no team; shows "Your teams: ..." or the no-team note; explains the name is how others see edits. Stored setting unchanged (`user`). Plain text field when the snapshot has no teams. The main window refreshes teams, edit state and detail when the name changes.
- Inspector: "My team: X" (one per team), "Shared fields" (heading only when team fields exist), then a collapsed `<details>` "Other team: X . read-only" per other team. Non-editable fields render as text (not disabled inputs) with the note. Enter/Edit Value still focuses PI first.
- Columns: grouped by team; other teams' columns and their filters are hidden until the single toggle "Show other teams' fields"; preference in localStorage, non-destructive (`browse.visible` untouched, `browse.effective` is what is requested, so table and export follow it).
- Add field: "Team" select (own teams + "Shared (all)"), default = the single own team else shared; hint line; shown whenever the snapshot has teams.
- Conflicts: a team refusal shows the reason, only "Discard", plus a team-specific hint.
- i18n: 19 new keys in en/de/fr/es (existing translations and owner's terms untouched).
- Mock: two synthetic teams (Team Alpha: Alice Example, Bob Sample; Team Beta: Bob Sample, Carol Demo), team fields Review state / Budget note, member guard with the core's wording; `?mockUser=` in the dev build.
- `docs/user-guide.md`: new "Teams" subsection in section 6 plus pointers.

## Tests
- Rust: `cargo fmt --check`, `cargo clippy --workspace --all-targets -D warnings`, `cargo test --workspace` (REQUIRE_PYTHON_PUBLISHER=1) green; `check_bundle_config.py`, `design/contrast.py` ok.
- UI: `npm run check` 0 errors, `npm test` 143 passed, e2e 52 passed (new `teams.test.ts`: grouping, picker, read-only, add-field default, columns toggle, conflicts), `npm run build`, `npm run test:e2e` (new `e2e/teams.spec.ts`: member edit, non-member read-only, toggle + export, add-field team, team conflict, Settings picker, German axe; axe A+AA light/dark at 1280/700, en and de). Screenshots in `explorer/design/reviews/B9/`.
- `pytest`, `ruff check .` (sync/) green.

## Open points / decisions for the owner
1. A user in no team sees all team fields read-only and the add-field sheet offers only "Shared (all)". Intended by D18; say if the owner wants non-team users to be able to create team fields.
2. The "show other teams" toggle governs columns/filters only; the inspector always lists other teams as collapsed sections.
3. The Settings picker lists member names as the operator wrote them; the core compares by the sanitised key (documented in B9-backend).
4. The core's reason text in the conflicts view is English (it comes from the core/ingest); only the hint below it is translated.
