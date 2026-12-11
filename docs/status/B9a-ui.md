# B9a-ui + G-D2-polish: personal fields in the UI, polish from the independent G-D2 review

Branch `agent/B9a-ui`. No Rust, Python or contract change (the backend of B9a is merged); everything is
in `explorer/ui`, `docs/user-guide.md` and this file.

## Part 1: personal fields
- **Add-field sheet:** a checkbox **Personal (only me)** under the team choice. Ticking it disables the team
  select (exclusive by construction), swaps the team hint and sends `define_field({..., team: null, personal: true})`
  (`api.defineField` has a new last parameter `personal`). It is offered to users in no team and when the
  snapshot has no teams at all. *Why a checkbox and not an option in the team select:* the select keeps its
  label "Team" and its exact options (existing tests and the user guide rely on them); a personal field is not a team.
- **Inspector order:** My team, **My fields**, Shared fields, other teams (folded), then one folded section per
  other owner: "Personal: Alice Example · read-only" with "Only Alice Example can change this field."
  (`FieldEditor` picks the personal wording from `owner_user`). *Why My fields after My team:* the team's fields are
  the shared daily work, personal fields a side notebook; both are "mine", so they form the top block. "My fields"
  carries a one-line hint that others can still read it. The owner name is the stored sanitised name with `_` shown as a space.
- **Columns / filters** (both panels are grouped the same way: My team, My fields, General columns, then others): `teams.fields` (the `list_fields` catalogue, loaded with the teams) gives a column's scope
  (`personalKind`: match `field:<key>`, `scope === my_personal`); a personal column without a catalogue entry counts as
  someone else's (hidden). My personal columns: group "My fields". Others': hidden by default, per owner when shown.
  The filter panel follows because it uses `browse.listed`. *One toggle, not two:* both are "fields that are not mine,
  read-only", the setting stays one stored preference. The label becomes "Show other teams' and personal fields"
  only when there are other people's personal columns (otherwise the old text is shown, unchanged).
- **Conflicts:** a personal refusal shows the reason, only "Discard my change" and the new hint ("This is a personal
  field of ..., only they can change it ... ask ...").
- **Key collisions:** the real `define_field` (core) fails with "a field with the key 'x' already exists" for any field
  of the snapshot; the sheet looks the key up in the field catalogue and, if it is somebody else's personal field, says
  "The key “x” is already used by a personal field of Alice Example, which you may not see. Choose a different name."
  (otherwise a generic "used by another field"). The ingest's wording ("key 'x' already exists as a personal field of
  alice", which arrives as a conflict) is handled too: in the sheet's regex and in Conflicts for `define_field`
  ("Discard this change and add the field again with a different name"; no "ask the owner" hint there).
- **Docs:** `docs/user-guide.md`: Personal fields subsection (incl. "not private": everyone can read them in the
  snapshot and exports; the creator is a typed name), Add field step, Columns bullet, the Discard/Undo behaviour.
- **Strings:** 16 new keys in en/de/fr/es; no existing key changed. The parity test passes.

## Part 2: G-D2 polish
- **A5:** the header row is one tab stop (roving tabindex): Left/Right/Home/End move between the sort buttons,
  Enter/Space sort. I did not add the F6 pane cycle (not asked in the task; the review said "or").
- **C6:** Discard in "Unsent changes" is undoable for 8 s. The row turns into "Discarded: ... [Undo]" in place (focus
  on Undo, a persistent live region announces it); the status line is inert behind the modal sheet, so the Undo is in
  the row. The state lives in the `edits` store: the change really leaves the queue when the time is up, the sheet
  closes, or any send starts (`edits.send()` flushes first, also for the shortcut/menu path; tested). "Discard my
  change" in Conflicts has no undo. *Limit:* there is no backend undo,
  so the discard is deferred; if the app is quit within the 8 s the change is still in the queue next time (the safe
  direction; documented in the guide). During the window the rest of the UI (inspector, table mark) still shows the
  change as unsent, true because it still is.
- **N1:** `<aside>` is now `<div class="inspector" role={modal ? "dialog" : "complementary"}>`; tests and specs
  that used `aside.inspector` now use `.inspector`. axe `aria-allowed-role` is clean.
- **N3:** the version is hidden under `@container content (max-width: 60rem)`.
- **N6:** `.sheet-actions` is sticky at the bottom of the scrolling sheet.
- **N7:** dark scrim and dialog backdrop 0.55 (light stays 0.4).
- **N8:** the Columns popover lists My team / My fields first, then "General columns" (new heading, only when there
  is a "mine" group), then other teams and persons; scroll-shadow cue at both edges of the popover; checkboxes
  centred on the label in the lists.
- **K4:** the inspector hint line no longer reserves an empty line under every field.
- **K6:** is N3. **K5 (Match suggestions wraps in the sidebar): not done**, it needs a sidebar width or label decision.
  K7 untouched. N2, N4, N5 not in the task.

## Tests
- Vitest: 168 passed (14 files, with Part 3; new `src/personal.test.ts` with 12 tests; `editing.test.ts` got the undo flow and the
  send-after-discard flow; `teams.test.ts`/`App.test.ts` adapted: "My fields" heading, `.inspector` selector).
- Playwright (`PORT=5190 npm run test:e2e`, port now read from `process.env.PORT`, default 1421): new
  `e2e/personal.spec.ts` (8 tests; axe in light/dark x 1280/700 px, en and de; `timeout: 180_000`) and in
  `e2e/gd2-fixes.spec.ts` regression tests for A5, C6, N1, N3, N6, N7. `flows.spec.ts` reaches the Acronym header with
  the arrow keys now (the header is one tab stop). Final run at the end of this file.
- Screenshots: the specs write to `explorer/design/reviews/B9a/` (1.7 MB, **not committed**, regenerate by running the
  spec); screenshots the full run regenerated elsewhere were reverted.

## Open points / decisions for the owner
1. The user-guide screenshots under `docs/images/user-guide/` (teams-inspector, teams-columns) predate "My fields";
   regenerate them with `user-guide-shots.spec.ts` when convenient (not done: it rewrites many images).
2. Keys are one namespace for all fields (decision 1 of B9a-backend); the UI now explains a clash but cannot avoid it.
3. Owner display name: the stored name is sanitised, so "Alice Example" is shown from "Alice_Example". A name with
   other special characters will look slightly different from what was typed in Settings.
4. C6: a real backend undo (re-queue a removed entry) would remove the deferral; it needs `explorer-core` work.
5. F6 pane cycle (rest of A5) and K5 are still open "could" items.

## Part 3 (added 2026-12-11, owner): resizable columns, copying, "Filter by this value"
Everything in `explorer/ui`; no Rust, no Tauri capability, no plugin (see "Clipboard" below).

**3a Resizable columns (Proposals and Projects)**
- Each header cell has a `role="separator"` (`aria-orientation="vertical"`, `aria-valuenow/min/max` in px, label "Resize
  column <name>", hint via `aria-describedby`) at its inline end. Mouse: pointer drag with pointer capture (live, stored on
  release); double-click fits the column to the header and the loaded rows (canvas `measureText`; with nothing loaded the
  width is reset to the default). Keyboard: Left/Right 0.5 rem, Shift 2 rem, Enter fits, Home resets (RTL flips the arrows).
  Minimum 4 rem, maximum 60 rem (`MIN_WIDTH`/`MAX_WIDTH` in `browse.svelte.ts`).
- The separators join the A5 roving tabindex: only the active header column has two tab stops (its sort button and its
  separator), the rest of the row is reached with the arrow keys on the sort buttons.
- Widths are in rem (so 200 % text scales them), stored per view in `localStorage` as `widths:<entity>` (same pattern as
  `columns:<entity>`), unknown/invalid entries dropped on load. **Columns -> Reset column widths** (disabled when nothing
  is customised). CSS uses logical properties; the grid keeps its sticky header, virtualisation and horizontal scroll.

**3b Copying**
- **Cell focus:** Left/Right in the focused row moves a cell focus (`aria-activedescendant` points at `cell-<row>-<col>`,
  the focus ring moves to the cell; clicking a cell focuses it; the cell scrolls into view). Left/Right used to scroll the
  grid sideways; they now move the cell (the scroll bar and the cell reveal still scroll).
- **Copy:** the grid handles both the keydown (Cmd/Ctrl+C) and the `copy` event (the native Edit > Copy item on macOS may
  swallow the key), only when the grid itself has the focus: text fields, buttons and the search box keep their own copy.
  Focused cell = that cell as displayed; no cell = the row, tab-separated, as displayed. Feedback in the status line
  ("Copied", "Row copied", "Filter added: <column> = <value>", disappears after 5 s).
- **Context menu on a cell:** Copy value, Copy row (now as displayed, it used the raw values before), Copy ID, **Filter by
  this value** (hidden for blank cells and columns without a filter). With the keyboard (Shift+F10) the focused cell is used.
- **Filter by this value:** list column -> value added to the facet selection; text column -> the existing text filter
  (it matches "contains", the app's only text filter); number/date column -> the range filter with min = max.
- **Inspector:** `CopyButton` ("Copy <field>") next to every detail value and every user field, read-only ones included.
- **Clipboard:** `navigator.clipboard.writeText` with a `textarea` + `execCommand("copy")` fallback (`lib/clipboard.ts`).
  The Tauri 2 web views allow it from a user gesture, so no plugin and no new capability were added. **Not verified in the
  packaged app** (WebView2 / WKWebView): please try Copy once on a Windows and a macOS build.

**Decision for the owner (the request's premise was not right):** the request said the range filters accept the localised
number/date format, so that "copy as displayed" could be pasted back. They do not: the core's grammar is strict
(`parse_number`: plain `[+-]digits[.digits][e..]`, no thousands separator or decimal comma; days `YYYY-MM-DD`). I did what
was asked (**copy as displayed**, which is what a spreadsheet paste wants) and made "Filter by this value" write the plain
machine form itself; the guide says that pasting a displayed number or date into a range field does not work. If you want
a "Copy value (plain)" item or to make the range filters accept the localised form, that is a separate step (the latter
touches `explorer-core`/`sync` parity).

**Tests:** Vitest `src/table-tools.test.ts` (widths store, separator semantics, filterByValue, copy event/keydown, no
interference in the search box). Playwright `e2e/table-tools.spec.ts` (8 tests, `timeout: 180_000`, clipboard permissions
granted): drag + persistence + other view untouched + reset, keyboard resize incl. min/home/Enter and axe, double-click fit
and horizontal scroll at 200 % text, Ctrl/Cmd+C of row and cell, context menu copy and "Filter by this value" for list,
number and date columns, copy inside a text input, inspector copy buttons (also read-only), axe in light and dark at 1280
and 700 px. `editing.spec.ts` (context menu items) and `flows.spec.ts` (header tab stop) were adapted.

## Final run (committed state)
- `npm run check` 0 errors / 0 warnings; `npm test` **168 passed** (14 files); `npm run build` ok;
  `PORT=5190 npm run test:e2e`: **90 passed, 27 skipped (opt-in review specs), 0 failed** (an earlier full run had one
  flaky About-window logo decode in dark mode, `screens.spec.ts`; it passed alone and in the next full run).
- `cargo fmt --check` ok; `cargo clippy --workspace --all-targets -- -D warnings` clean; `cargo test --workspace` with
  `REQUIRE_PYTHON_PUBLISHER=1`: every result line ok, no failure (no Rust change on this branch; the run was made before Part 3);
  `check_bundle_config.py` OK; `design/contrast.py` "all pairs pass"; `pytest` (sync) 521 passed, 2 skipped, 1 xfailed;
  `ruff check .` clean.
- Review screenshots regenerated by the runs were reverted; `explorer/design/reviews/B9a/` (written by the new specs)
  is not committed (regenerate with the specs).
- Side effect for test authors: the new copy buttons have the accessible name "Copy <field>", so a non-exact
  `getByLabel("Amount (user)")` now matches two elements; the two such calls in the specs got `{ exact: true }`.
