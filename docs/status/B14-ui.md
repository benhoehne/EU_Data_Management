# B14-ui: assign proposals and projects to a team (screens)

Branch `agent/B14-ui` (contains `agent/B14-backend`, merged in because `main` does not have it yet). UI and Tauri
shell only; no change to `sync/` Python, `contracts/` or migrations.

## What was done
- **Team column with a coloured badge** (`TeamBadge.svelte`, `DataTable.svelte`): visible by default in Proposals
  and Projects, placed right after the acronym (the core lists it after the contact columns, off screen next to
  the inspector; a column order the user set is not touched). The badge always shows the label. Colour = fixed
  palette of six by position in the teams list (`teamColor`), neutral for an unknown team. A project's inherited
  team is an **outlined, dashed badge** with a tooltip and screen-reader text ("inherited from the linked
  proposal"). Unsent / sent / held and peer (sent, not yet published) assignments reuse the existing cell markers
  (clock, hourglass, users icon, italics, tooltip) through `team_pending` / `team_peer`; the status line counts
  peers' team assignments too. The hidden core column `assigned_team_inherited` is requested as a trailing extra
  column of the list query only (`browse.listRequest`), never in export, "select all" or the column chooser.
  Facets show the label, chips and export keep the core text.
- **Existing users:** `columns:<entity>` in localStorage would hide the new column, so the first open after the
  upgrade adds it once per view (flag `columns:<entity>:team-added`); a later "hide" stays hidden.
- **Team picker in the inspector header** (`TeamPicker.svelte`): "Team: HRS ▾" next to the title; ARIA menu button
  (Enter/Space/Up/Down open, arrows/Home/End move, Enter chooses, Esc closes the menu only, Tab closes). Disabled
  choices stay reachable (`aria-disabled`) and show the reason as visible text. The inspector no longer lists the
  three published team columns as plain facts under Details (the picker replaces them).
- **Bulk assign** (`TeamSheet.svelte`, command `assign-team`, context menu "Assign n rows to a team...", native
  menu item **Edit > Assign to Team...** in four languages, no shortcut): preview from `record_team_info` (n will
  be assigned, n already are, n cannot be changed with reasons), then the core's partial answer (queued, refused
  rows with reasons).
- **Sidebar views "My team" and "Unassigned"** (group "Team"): filter presets on the `assigned_team` column
  (`multi`), so they show in the filter summary, combine with other filters and saved filters. "My team" uses
  `teams.mineKeys` (incl. a pending join), is disabled with a visible hint when the user has no team; toggle buttons
  (`aria-pressed`); from Matches/Conflicts they open the list shown last.
- **Wiring:** `assignTeam` / `recordTeamInfo` in `api.ts` (the only `invoke` site; `recordTeamApi` removed from
  `record-team.ts`), mock twin of the core rule (`mock/editing.ts`: decide order noop, claim, permission; partial
  bulk; inheritance; peers; ingest), both commands removed from the exclusion list in `registry.test.ts`.
- **Refusal reasons:** derived from `RecordTeamInfo` (code `join` / `members{team}` / `claimOwn` / `noRelease`)
  and mapped to i18n; the core's English text is only the fallback for a refusal the UI did not foresee. No Rust
  change was needed for this.
- **i18n:** about 45 new keys in en/de/fr/es (parity test), incl. `col.assigned_team*`. No existing key changed.
- **Colours:** tokens `--team-1..6-fg/-bg` (light and dark); `design/contrast.py` has pairs for fg on own bg and
  the outlined badge on all surfaces / selected / hovered rows; all pass.
- **User guide:** section "Assigning records to a team", two screenshots from the mock, shortcut table, menu list.
- **Rust:** new `crates/explorer-core/tests/ipc_team.rs` (key lists of `RecordTeamInfo`, `PendingTeamMark`,
  `AssignOutcome`, `TeamRefusal` against `ipc-shapes.json`, same lists checked on the mock in Vitest); menu item in
  `src-tauri/src/menu.rs`.

## Tests (all in this worktree)
- `explorer/ui`: `npm run check` 0 errors; `npm test` 257 passed (33 new in `src/record-team.test.ts`: colour,
  picker permission states, bulk preview/result, sidebar views, badge, inherited, pending, peer, column migration,
  default order, saved filter with the team column, keyboard, i18n parity); `npm run build` ok.
- Playwright (`e2e/team-assign.spec.ts`, 10 tests): claim, inherited team + override + release falls back, refusal
  for another team's record, no team, bulk with partial refusal (6 queued, 2 refused) and send, My team /
  Unassigned (+ disabled), peer marker, keyboard only, narrow window in German; axe (A + AA) light + dark at
  1280 and 700 px on the table, open picker, bulk sheet, views. Full suite result: see the end of this file.
- `explorer/`: `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test -q --workspace`
  (with `REQUIRE_PYTHON_PUBLISHER=1`), `scripts/check_bundle_config.py`, `design/contrast.py`: all green.

## Decisions taken (please confirm)
1. **Views filter the published team.** The core filters on the snapshot; the user's own unsent assignments only
   change the cells. A record just claimed stays in "Unassigned" (with the pending marker) until the operator
   publishes. Documented in the user guide; no core change (the owner may want one later).
2. The three team views/columns use the **team key** in the export ("Team") and chips; the label is in "Team name".
3. "My team" with several teams (the mock's Bob Sample is in two) filters on all of them.
4. Picking the inherited team for a project pins it (own row); the picker shows it as the current choice.
5. Team column default position: after the acronym (UI only). Users with a stored column order get it where the
   view order puts it (appended after their columns); they can drag it.

## Open points
- Copy of a Team cell and "Copy value" put the team key (e.g. `team_alpha`) on the clipboard, not the label.
- No per-view counts on the sidebar views (would need extra queries).
- The English refusal texts of the core are mapped by code; if the core adds a new refusal it shows in English.

## Final Playwright result

Full run (159 tests, 28 opt-in screenshot tests skipped): all other tests passed, including the 10 new `team-assign.spec.ts` tests (axe A+AA light/dark at 1280 and 700 px). One existing test (`table-tools.spec.ts` "the context menu copies the value ...") picked the Status cell by fixed index 3; the Team column now sits after Acronym, so it was adjusted to look the index up from the column headers. Re-run alone: passes. `npm test`: 257 passed; `npm run check`: 0 errors.
