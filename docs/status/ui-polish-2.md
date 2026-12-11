# ui-polish-2 (agent/ui-polish-2)

## What changed
1. **Export in "PI missing" mode.** `explorer-core`: `ExportScope` (row-id subset plus a mode text) in `export.rs`,
   `*_scoped` variants of the XLSX/CSV/summary functions, `query::view::build_export_scoped`,
   `editing_view::build_export_pi_missing` (same rows as `pi_missing_page`, pending PI edits counted, inherited
   PIs excluded). The existing functions delegate with no scope, so the parity output is unchanged. The Filter
   sheet / CSV summary get a `Mode` line right after `Rows`. Tauri `export_rows` takes `pi_missing`; the UI sends
   `browse.piMissing`, the Export button is no longer disabled, `toolbar.exportOffPi` is removed (4 languages), the
   export sheet shows `export.piMissingNote`. User guide updated.
2. **G-D2 leftovers.** A5: the header roving tabindex was already in place; added the missing F6 / Shift+F6
   pane cycle (`cyclePane` in `commands.ts`: sidebar, table/main view, open inspector). K5: sidebar labels are
   one line with ellipsis, the counter does not shrink, the full label is the button title (checked en/de/fr/es
   in e2e). K7: `--text-body` was unused and is removed (`--text-headline` is the body size). P4: below 40 rem window
   height the logo block is hidden (product name stays) so navigation stays in view.
3. **Screenshots** `teams-inspector.png` (now from "User fields" down, shows My team, My fields, Shared fields, folded
   Other team) and `teams-columns.png` (shows My fields) regenerated with the opt-in spec; alt texts updated.
4. **Column reorder.** Drag a header (pointer events, 5 px threshold, drop bar `.col-drop`, dragged header dimmed,
   Esc cancels, the drag does not sort, the edge handle is excluded) and **Alt+Left / Alt+Right** on the focused
   header (screen-reader note via live region; focus stays on the moved column; RTL mirrored). Order saved per view
   in `localStorage` `order:<entity>` next to `widths:`. `browse.effective` follows `fullOrder`, so the request
   column order, the table and the exports follow it (Rust test: export columns follow the request order, CSV and
   XLSX). "Reset column widths" became **Reset columns** (order and widths, key `columns.reset`, 4 languages). Header
   tooltip names both ways; shortcut table and text in `docs/user-guide.md`.
5. **Resizable inspector.** `role="separator"` on its left edge (aria-valuenow/min/max), drag, Left/Right (Shift
   bigger, Left widens), Home / double-click reset, End = widest. 16 to 40 rem, and the table keeps at least 28 rem
   beside the 14 rem sidebar. Docked only (no handle in the modal sheet, breakpoint untouched). Width in
   `localStorage` `inspector:width`; grid uses `--inspector-w`.
6. **Call year.** New column kind `year` (`Kind::Year`, only `call_year`): UI shows `2024` in every language
   (no grouping), right-aligned; XLSX writes a number with format `0`; CSV was already plain. Sorting, range filter,
   chips unchanged (Year behaves as Int). Counts like Partners keep their separator. Python parity fixtures do not
   contain `kind`, so nothing shared changed; Python has no `kind` concept.

## Tests
- `cargo fmt --check`, `clippy -D warnings`: clean. `cargo test --workspace` (with `REQUIRE_PYTHON_PUBLISHER=1`): all
  green. New: `the_pi_missing_export_has_exactly_the_rows_of_the_pi_missing_list`,
  `export_columns_follow_the_order_of_the_request`, `call_year_is_a_plain_number_without_a_thousands_separator`.
- `npm run check` 0 errors; `npm test` 175 passed (new: PI-missing export, header roving, F6 cycle, column order, inspector
  width, year formatting); `npm run build` ok; contrast and bundle-config checks pass.
- `PORT=5197 npm run test:e2e`: 98 passed or skipped, all green on rerun. The "windows light about window" case failed once
  under load while cargo tests ran in parallel and passed on re-run. New e2e: drag reorder (drop bar, no sort, reload,
  reset), Alt+Arrow, inspector handle (mouse, keyboard, double-click, no handle in sheet mode), K5 x4 languages, P4.
- The P4 e2e test also passes without the CSS change at 1280x560 (the sidebar scrolls); it is a regression guard, not proof.

## Open points
- Inspector width and column order are `localStorage` (like column widths), not the Rust settings file.
- The "Alt+Left/Right" choice: Ctrl+Shift+Arrow clashes with word selection / Mission Control. Alt+Arrow on a
  header button does not collide with the roving tabindex (plain arrows). On Windows WebView2 Alt+Left is "back" at
  browser level; we call `preventDefault`, but this should be checked on a real Windows device.
- On-device checks for the owner: drag feel of the header and the inspector edge in the real WebView (macOS and Windows),
  Alt+Arrow on Windows, F6 with VoiceOver/Narrator announcing the panes, P4 logo hiding at heights below 640 px.
- Filter chips/the inspector show years as given by the core (text), not re-formatted: no thousands separator seen.
- Prettier was not run: the repo has no prettier config and a run reformats every file; I kept the existing style.
