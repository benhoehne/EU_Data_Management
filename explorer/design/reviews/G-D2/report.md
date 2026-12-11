# G-D2 design review

Reviewed 2026-12-11 on branch `agent/G-D2` (base `468c5ba`). Method: apple-design review mode, order
accessibility, conventions, craft, polish. Material: committed screenshots (`../B5`, `../B6`, `../i18n`), fresh
screenshots in this folder (`../../ui/e2e/gd2-review.spec.ts`, run with `G_D2_SHOTS=1 npx playwright test e2e/gd2-review.spec.ts`),
the Svelte components, `ui/src/styles/`, `src-tauri/src/menu.rs`, `windows.rs`, and computed contrast of all token
combinations including translucent states.
HIG citations are `page.md > Heading` from `.design-rules/references/hig/`; "own judgement" marks non-Apple statements
(WCAG, Windows, project decisions).

Not possible here: a real Tauri window, VoiceOver, NVDA, the real native menu. Everything below comes from the browser
build with the mock backend (Chromium), the code, and arithmetic. Items that need the real shell are marked
"verify on device".

## Summary

**First review: G-D2 was NOT passed** (superseded: see "Re-review" at the end, which passes). Seven accessibility/convention findings remain open (A1-A4, C1-C3 below; A1 is a
blocker, the others "should"). Eight smaller accessibility defects were fixed on this branch (section "Fixed here").
All open findings are in or depend on files that B9-ui is changing (Inspector, Settings, toolbar/layout) or in the
Rust menu, so they are listed with a concrete fix instead of being patched here. After they are fixed and the screenshots
re-taken (spec is in place), G-D2 can be closed without another full review: only A1-A4, C1-C3 need a look.

| Severity | Open | Fixed here |
|---|---|---|
| blocker | 1 (A1) | 0 |
| should | 8 (A2, A3, A4, C1, C2, C3, K1, K2) | 8 |
| could | 9 | - |

Positives worth keeping: contrast tokens are sound (all 54 token pairs plus 32 state pairs pass after the fixes); reduced
motion removes every transition and the one animation (`app.css` end, `tokens.css` last block); the toolbar and German,
French, Spanish copy hold from 780 to 1400 px (labels give way to icons early, no clipped text found in
`de/fr/es` shots); names for icon-only controls, badges, counts, blanks and sort state are all present in the DOM
(`Toolbar.svelte`, `Sidebar.svelte`, `DataTable.svelte`); sheets use native `<dialog>` (Esc, focus return, inert
background for free); status is never colour only.

---

## 1. Accessibility

### A1 - blocker - the docked inspector crushes the content column at the default window size
- Where: `app.css` `.frame.inspector-open { grid-template-columns: 14rem minmax(0,1fr) 21rem }` and the breakpoint
  `@media (max-width: 900px)`; `Inspector.svelte:60` (`matchMedia("(max-width: 900px)")`). Screenshot
  `default-920-inspector.png`. `tauri.conf.json` opens the main window at **920 x 700**.
- At 920 px with a row selected the content column is 360 px wide. The toolbar needs 483 px, so "PI missing", Send and Export
  run out of the column and under the inspector (the Send icon sits inside the inspector header in the shot). Export and
  Send cannot be reached with the mouse; the status line wraps to four lines; the table shows two columns.
- The brief says the opposite: wide layout is "window >= 1100 px" with the inspector docked, "narrow < 760 px" collapses
  (`brief.md` section 4); the CSS switches at 900 px, which the default window just clears.
- HIG: `split-views.md > Desktop (macOS)` (sensible minimum pane sizes, several ways to restore a pane), `layout.md >
  Adaptability`. WCAG 1.4.10 reflow (own judgement).
- Fix: dock the inspector only when the content column keeps at least ~640 px: breakpoint `max-width: 1100px` (CSS, the
  `.frame` rules and `.inspector` sheet rules) and the same value in `Inspector.svelte:60`, in one change. Keep the 760 px sidebar
  collapse. Then 920 px opens the inspector as a sheet, as the 700 px shot already shows works. Update `editing.spec.ts`/`screens.spec.ts`
  only if they use widths between 900 and 1100 (they use 1280 and 700).

### A2 - should - layout does not adapt to larger text
- Where: all breakpoints in `app.css` are `px` (`900px`, `760px`, the `@container content (max-width: 820px ...)` rules)
  while the columns are `rem` (`14rem`, `21rem`). Screenshots `scale200-table.png`, `scale200-narrow.png` (root font size 32 px
  = 200 %).
- At 200 % and 1280 px the sidebar (448 px) and the inspector (672 px) leave 160 px for the content; at 700 px the
  toolbar (`flex-wrap: nowrap`) pushes Send and Export out of the window with no way to scroll to them.
- HIG: `typography.md > Supporting Dynamic Type` (iOS/iPadOS text; macOS has no Dynamic Type, so this is own judgement for
  Windows "Make text bigger" and browser/WebView text size, WCAG 1.4.4/1.4.10). The sheet and the Settings window survive 200 %
  (`scale200-export.png`).
- Fix: express the breakpoints in `em` (900px -> 56.25em, 1100px -> 68.75em, 760px -> 47.5em; container queries likewise), allow
  `.toolbar .actions` to wrap or move the list tools into an overflow menu when they do not fit, and keep `Inspector.svelte`'s
  `matchMedia` in step. Note `em` media queries follow the browser default size, not a CSS override on `html`, so test by changing the
  browser's default font size, not with `html { font-size }`.

### A3 - should - the inspector as a sheet (< 900 px) is not modal
- Where: `app.css` `@media (max-width: 900px) { .inspector { position: fixed ... } }`, `Inspector.svelte:70-84`. Screenshot `fr-700.png`.
- Below 900 px the inspector covers the content like a sheet but there is no scrim and the sidebar, toolbar and table stay
  focusable and clickable behind it; Tab moves from the pane into hidden content, a screen reader still reads the
  table behind it. The brief calls it "a sheet (Esc closes)".
- HIG: `sheets.md > Best practices` (a sheet is modal: focus the task, dismiss explicitly), `modality.md > Best practices`.
- Fix: while `ui.inspectorOpen` and the sheet media query matches, set `inert` on `.sidebar`, `.content` (not the
  inspector) and draw a `--scrim` backdrop that closes on click; or render the narrow variant as a `<dialog>` with `showModal()`.

### A4 - should - the grid focus ring is hidden under the rows and the table "looks selected"
- Where: `app.css` `.grid-scroll:focus-visible { outline-offset: -3px }` with `.grid-window` (transformed), `.grid-row.marked` /
  `.selected` backgrounds. Screenshot `table-marked-light.png`.
- The focus ring is painted underneath the transformed row window, so it shows only on rows without a fill: after ticking
  rows, every unticked row gets a red bar on its left edge and the right/bottom edge shows a red frame, while the selected
  rows have none. That reads as "all other rows are selected". The active row itself has no focus indicator of its own.
- HIG: `focus-and-selection.md > Best practices` (focus must be unmistakable and distinct from selection).
  WCAG 2.4.7, 1.4.1 (own judgement).
- Fix: draw focus on the active row, not the container: `.grid-scroll:focus-visible { outline: none }` and
  `.grid-scroll:focus-visible .grid-row.selected { outline: 3px solid var(--focus-ring); outline-offset: -3px }`; keep the container ring
  only when `aria-activedescendant` is absent (`:not([aria-activedescendant])`). The forced-colours outline added here already
  uses the row.

### Could (accessibility)
- A5: header sort buttons are tab stops after the grid (up to 12 Tab presses before the status line or inspector;
  4 sidebar + 5 toolbar stops before the grid). All is reachable, but add a roving tabindex in the header row (arrow keys
  inside) and an F6 pane cycle (Windows convention). HIG `keyboards.md > Best practices`; own judgement. `DataTable.svelte:156`.
- A6: facet "summary" rows are 22 px high and the native checkbox was 13 px (fixed, see below); the sort buttons now 24 px.
  Table cell targets are not interactive. `button.small` (24 px) is at the WCAG 2.5.8 minimum; consider 28 px like the other buttons.
- A7: verify on device with VoiceOver and NVDA: grid navigation with `aria-activedescendant` (NVDA browse vs focus mode), the
  live regions (`role="status"` in `Status.svelte`, `UpdateNotice.svelte`) and the native menu. Not testable here (also open in `B5.md`).

### Checked and fine
- Contrast, all themes, hover/selected/ticked/pending states, placeholder, status colours, focus ring on sand, white, dark: see
  `contrast.py` (now with state and boundary pairs). Accent red as text is only used on light surfaces; dark uses `#ed6974`.
- Colour is never the only carrier: pending (clock + "Unsent"), conflict, queued/sent, ticked rows (check + hidden text), sort (arrow + aria-sort),
  filter count (badge text), pressed toggle (now fill + border).
- Keyboard: every command of the brief map has a key and a menu item; Esc layering (menu, ticks, inspector) works; Enter/F2 edit.
  Popovers return focus to the trigger; sheets are native dialogs.
- Reduced motion and reduced transparency honoured (`app.css`, `tokens.css`). Forced colours: fixed (see below).

---

## 2. Conventions

### C1 - should - Select All (Cmd/Ctrl+A) collides with the predefined Edit item
- Where: `menu.rs:263-275` (`PredefinedMenuItem::select_all`), `DataTable.svelte:117-121` (`a` with Cmd/Ctrl selects all rows of the
  filter), brief section 3 ("select all rows of the filter Cmd/Ctrl+A").
- On macOS the menu item owns Cmd+A and the system sends `selectAll:` to the web view, so the key press probably never reaches the grid's
  keydown handler and page text gets highlighted instead of rows. Verify on device.
- HIG: `the-menu-bar.md > Edit menu` (Select All "highlights all selectable content in the current document"), `keyboards.md > Standard keyboard shortcuts`.
- Fix: replace the predefined item with an own `select-all` item (`CmdOrCtrl+A`) that the UI handles: in a text field `select()`, in the table
  `browse.markAll()`.

### C2 - should - list-only controls are shown disabled on Matches and Conflicts
- Where: `Toolbar.svelte` (`disabled={!isList}`), screenshots `matches-light.png`, `conflicts-empty-light.png`.
- On non-list views the toolbar keeps a dead search field with its placeholder, Filters, Columns, PI missing, Send (disabled) and Export. Six
  grey controls that do nothing read as a broken toolbar.
- HIG: `toolbars.md > Best practices` ("choose items deliberately to avoid overcrowding"), `toolbars.md > Actions`.
- Fix: render the search, Filters, Columns, PI missing and Export only for list views; keep Send visible everywhere (it works everywhere).

### C3 - should - Settings has six default buttons and repeats its title (report only, B9-ui area)
- Where: `SettingsWindow.svelte` (Choose folder, Create, Reload snapshot, Check for updates, Install, Write test change are all `class="primary"`),
  screenshot `settings-dark.png`.
- A window has one default button. Here every action is red, so none is the default and the page is a column of alarms.
  The `h1` "EU Data Explorer Settings" repeats the window title.
- HIG: `buttons.md > Style`, `buttons.md > Desktop (macOS) > Push buttons`; `settings.md > Desktop (macOS)` (title `App Name Settings` is the window title; settings apply at once).
- Fix: plain (bordered) buttons everywhere; red only on "Install" when an update is offered; drop the in-page `h1` (keep it for assistive
  technology as `visually-hidden`); label the test action as developer-only.

### Could (conventions)
- C4: Settings window is minimizable (`windows.rs:29`). HIG `settings.md > Desktop (macOS)` dims minimize and maximize.
- C5: menus lack the standard View > Enter/Exit Full Screen, Window > Zoom, and a Help menu on macOS (`the-menu-bar.md > View menu`, `> Window menu`, `> Help menu`);
  Windows menus have no Alt mnemonics (`&File`) (own judgement). The macOS About lives only in the app menu, which is right.
- C6: Discard of an unsent change (`PendingSheet.svelte:35`) and of a conflict has no confirmation or undo. It is a local queue entry, so a
  confirmation is not needed, but a "Discarded - Undo" notice in the status line would fit `feedback.md > Best practices`. The brief's rule "red is the brand, not an
  error" means a destructive button cannot be red; keep a plain button with the confirmation text.
- C7: brief section 7 promises glass/blur on sidebar and toolbar; nothing implements it (only a comment in `app.css`). Delete the promise or implement it
  with `prefers-reduced-transparency` already in place.
- C8: Windows convention puts the default button first in sheets; the app uses the macOS order (Cancel, then default) everywhere. Acceptable and consistent (own judgement).

### Checked and fine
- Menu bar: macOS app menu (About, Settings Cmd+,, Hide, Quit), File, Edit with predefined items, View, Window; Windows: File with Settings/Exit, Edit, View, Help. Every brief
  shortcut exists and matches `commands.ts`. Search in the toolbar leading side is a documented own decision.
- Sheets for single tasks (export, add field, set PI, match with, accept merge, unsent changes), settings and About as separate windows
  (`sheets.md > Desktop (macOS)`, `settings.md`).

---

## 3. Craft

### K1 - should - the "no rows" state sits at the bottom of the window, away from the table
- Where: `DataTable.svelte:246-250` renders `<p class="empty">` after the grid; screenshot `empty-filtered-dark.png`.
- The message "No rows match the filter. 2,000 rows in this collection." is under an empty grid body 560 px below the header, and it has no action.
- HIG: `feedback.md > Best practices`; own judgement for empty states.
- Fix: place the message inside the scroll area under the header (centred, `--space-6` padding) and add a "Clear filters" button (`browse` already removes chips).

### K2 - should - two headings with the same text on Matches and Conflicts
- Where: `Toolbar.svelte` `h1.toolbar-title` plus `MatchesView`/`ConflictsView` `h2` with the same words; screenshots `matches-light.png`, `conflicts-empty-light.png`.
- Screen readers announce "Match suggestions" twice in a row, and the second heading takes 56 px of the first screen.
- Fix: make the view's own heading a `.visually-hidden` `h2`, or start the view with its intro paragraph.

### Could (craft)
- K3: `es-1280-inspector.png`: the role value "COORDINAT-OR" breaks mid-word (`.inspector dd { overflow-wrap: anywhere }`); use `overflow-wrap: break-word` with `hyphens: manual`
  and let the label column shrink (`grid-template-columns: minmax(5rem, 38%) 1fr`). B9-ui area.
- K4: the inspector's user fields leave uneven gaps (`.uf-hint { min-height: 1.2em }` reserves a line under every field, see `inspector-pending-dark.png`); reserve only
  where a message can appear, or put the hint inside the field group with `aria-live`.
- K5: "Match suggestions" wraps to two lines in the sidebar when selected (semi-bold, 14 rem; `matches-light.png`), Spanish "Sugerencias de coincidencia"
  always does. Widen to 15 rem or allow two-line items on purpose with aligned counts.
- K6: at 700 px German the status line wraps "Version 0.0.1" onto its own line (`de-700.png`); hide the version below 760 px (it is in About).
- K7: the type scale has two equal steps (`--text-body` and `--text-headline` are both 1.0625 rem) and the body uses `--text-callout` 1 rem. Headline vs body is carried
  by weight only, which is fine on macOS but ask whether `--text-body` is used at all.
- K8: Add-field and export sheets: the `legend` ("Format", "For") uses the browser default size, larger than the labels (`scale200-export.png`); set it to `--text-subhead` 600.
- Text lengths: German, French, Spanish copy fits at 700 and 1280 px in table, toolbar, inspector (`de-1280-inspector.png`, `fr-700.png`, `es-700.png`, i18n shots); no clipped
  text except K3 (data value, not translated by design).

---

## 4. Polish
- P1: the status-line "No unsent changes" is underlined and red like a link although there is nothing to open; show it as plain text when the count is 0.
- P2: link-style buttons ("Copy summary") carry an icon that is underlined with the text; underline the label only.
- P3: dark mode selected row is barely lighter than the table (fill over `#2c2c2e`); the bar now carries the state (see fixed). Consider `--fill` 0.44 for dark.
- P4: the sidebar brand block (logo, 64 px) pushes the first collection down 120 px; at 1080p it is fine, on 700 px tall windows the sidebar scrolls. Consider hiding the logo below 760 px height (brief 10.2 allows).
- P5: popovers use a solid surface and a heavy shadow (`0 8px 28px .22`); lighter shadow in dark mode (it vanishes on `#1c1c1e` anyway).

---

## Fixed here (all CSS/tokens, no component edited)

| # | Finding | File | Change |
|---|---|---|---|
| F1 | Selection bar in dark mode was `--accent-fill` on a dark fill = 2.36:1 (WCAG 1.4.11) | `app.css` end block | bar uses `--accent` (3.01:1 dark, 4.64:1 light) |
| F2 | Selected row lost in Windows high contrast (fill and shadow are dropped; the current sidebar item only differed by weight) | `app.css` end block | `@media (forced-colors: active)` outlines for selected row, ticked row, current nav item, pressed toggle; badge border |
| F3 | Text-field and select boundaries used `--separator` = 1.4-1.7:1 | `tokens.css`, `app.css` (2 lines) | new `--control-border` (`#7c7c82` light, `#8e8e93` dark, 3.7-5.2:1) |
| F4 | Dark placeholder on the search field 4.44:1 | `tokens.css` | `--placeholder` dark `#a1a1a6` (4.96:1) |
| F5 | "(blank)" dash on selected/hovered rows in dark 3.6-4.1:1 | `app.css` end block | dash uses `--label` on those rows |
| F6 | Pressed toggle "PI missing" had no visual state (`aria-pressed` only) | `app.css` end block | fill + accent border (not colour alone) |
| F7 | Hit targets below 24 px: sort buttons 22 px, "Copy summary"/status link 19 px, facet summary 22 px | `app.css` end block | `min-height: 24px` |
| F8 | Native checkboxes/radios were browser blue, 13 px | `app.css` end block | `accent-color: var(--accent-fill)`, 1.0625 rem |
| F9 | `contrast.py` only checked text on flat surfaces | `contrast.py` | 16 state/boundary pairs per mode: text on selected/hover rows, selected sidebar item, search field, non-text 3:1 for bars, ticks, focus ring, field borders |

Plus `ui/e2e/gd2-review.spec.ts` (opt-in with `G_D2_SHOTS=1`, skipped in the normal run; writes only into this folder).

## Verification
- `python3 -I explorer/design/contrast.py`: all pairs pass (light and dark, text and states).
- `npm run check`: 0 errors, 0 warnings. `npm test`: 125 passed. `npm run build`: ok.
- `npm run test:e2e`: 44 passed, 16 skipped (the opt-in review spec). Regenerated screenshots in `B5`, `B6`, `i18n` were reverted.
- Not run: Rust (no Rust file changed), Python sync suite (untouched).

## Screenshots in this folder
`table-selected-hover-{light,dark}`, `table-marked-{light,dark}`, `inspector-pending-{light,dark}`, `filters-{light,dark}`,
`conflicts-empty-*`, `matches-*`, `empty-filtered-*`, `settings-*`, `scale200-{table,narrow,export}`, `forced-colors-table`,
`focus-{3,9}`, `{de,fr,es}-{1280-inspector,700}`, `default-920-inspector`.


---

## Re-review (2026-12-11, branch `agent/G-D2-fixes`)

**G-D2 passes.** All blockers and all "should" findings (A1-A4, C1-C3, K1, K2) are closed in the code and covered by
tests; the remaining items below are "could"/polish or can only be checked on a device. Method: the same one as above
(browser build with the mock backend, Chromium, fresh screenshots in `after/`, axe, measured layout), plus the new
regression spec `ui/e2e/gd2-fixes.spec.ts` (runs in the normal suite). The first review's screenshots stay in this
folder for comparison; the new ones are in `after/` (same names, written by `G_D2_SHOTS=1 npx playwright test
e2e/gd2-review.spec.ts`).

| # | Result | What changed | Evidence |
|---|---|---|---|
| A1 | closed | Docked inspector only above 68.75 rem (1100 px at 16 px): `@container app` in `app.css` and `ui.sheetMode` (`ui.svelte.ts`, `SHEET_REM`) that `Inspector.svelte` uses instead of `matchMedia`. At the default 920 px window a selected row opens a sheet and the toolbar keeps its full width, Send and Export stay in view. | `after/default-920-inspector.png`; e2e "A1 default window", "A1 docked at 1280 px, sheet below 1100 px" (1100 = sheet, 1101 = docked) |
| A2 | closed | All breakpoints and container queries are in `rem` (`#app` is the container, so they follow the root font size, also for `html{font-size:32px}`); `.toolbar` and `.actions` wrap instead of pushing Send/Export out of the window; at 200 % the inspector is a sheet and the sidebar icon-only. | `after/scale200-table.png`, `scale200-narrow.png`; e2e "A2 text at 200 %" (Send and Export inside the viewport at 1280 and 700 px, content column > 80 % of the window) |
| A3 | closed | Sheet mode is modal: `role="dialog" aria-modal`, `inert` on sidebar and content, dimmed scrim that closes on click, Tab wraps inside, Esc and the close button close it, focus returns to the table (the selected row is its active descendant). | e2e "A3 modal inspector sheet" (60 Tab presses stay inside, Esc, focus on the grid, scrim click) |
| A4 | closed | The container ring is off while the grid has an active row; the ring is drawn on that row (3 px, `--focus-ring`, inset). Selected = fill + accent bar, ticked = tick + light fill, focus = ring. Unticked rows no longer get an edge bar. Ticked+selected rows keep the selected fill. Forced colours: selected = 2 px Highlight, focused = 4 px double CanvasText. | `after/table-marked-{light,dark}.png`, `forced-colors-table.png`; e2e "A4" asserts outline of grid (none) / selected row (3 px solid) / plain row (none) in both schemes |
| C1 | closed in code, verify on device | Own Edit > Select All item (`select-all`, `CmdOrCtrl+A`) replaces the predefined one. Dispatcher: text field selects its text, table ticks all rows of the filter, else `execCommand("selectAll")`. In Settings/About (which do not run the dispatcher) Rust evals `selectAll` in the focused window. | `commands.test.ts` "select-all"; e2e "C1" (Ctrl/Cmd+A ticks rows); Rust test for the text |
| C2 | closed | Search, Filters, Columns, PI missing and Export are rendered for list views only; Send stays everywhere. | `after/matches-*.png`, `conflicts-empty-*.png`; e2e "C2" (one toolbar button on Matches/Conflicts) |
| C3 | closed | Only "Install" (when an update is offered) is `primary`; the other five Settings buttons are bordered. The in-page `h1` is visually hidden (window title carries it). | `after/settings-*.png`; e2e "C3" (no `button.primary` without an offer) |
| K1 | closed | The table shrinks to header height when empty, the message sits right under it, centred in the content area, with a "Clear filters" button (new string `table.clearFilters`, en/de/fr/es). | `after/empty-filtered-{light,dark}.png`; e2e "K1" (< 40 px under the header, centred within 4 px) |
| K2 | closed | The duplicate `h2` is gone from Matches and Conflicts; the toolbar `h1` is the page title; kind groups are `h2`, candidates `h3`, sides `h4`; conflicts `h2`. | e2e "C2" (exactly one heading with the title); `i18n.spec.ts` now expects the `h1` ("Vorschläge", not the old long `h2` text) |
| brief 7 | closed | Glass/blur dropped by owner decision 2026-12-11; brief section 7 says solid surfaces on both platforms; section 4 now says the inspector is a modal sheet below 1100 px and the sidebar collapses below 760 px, in rem. | `design/brief.md` |

### Could / polish
Done: C4 (Settings window no longer minimizable, `windows.rs`), C7 (see brief 7), K3 (role value wraps at word
boundaries, label column `minmax(5rem, 38%)`), K6 (version hidden below 47.5 rem), K8 (legend 600 weight at subhead size), P1 (zero-state
status link reads as plain text, underline on hover; it stays a button so the sheet is still reachable), P2 (icons
in link buttons are not underlined), A6 in part (24 px minimum for inspector disclosure rows and link buttons).
Left: A5 (header roving tabindex, F6 cycle), C5 (View/Window/Help menu items, Windows mnemonics), C6 (undo notice for
Discard), K4, K5, K7, P3, P4, P5, and the native 17 px checkboxes in the filter panel (below 24 px but with the
spacing exception of WCAG 2.5.8; listed by the hit-target test).

### axe (WCAG 2.0/2.1 A + AA, serious and critical impact)
`gd2-fixes.spec.ts` scans: en and de, light and dark, at 1280, 920 and 700 px and at 200 % text (1280 and 700 px), each with the
inspector closed and open; plus Matches, Conflicts and the empty result at 920 and 700 px in light and dark. All clean (0 findings).
The existing scans (`screens`, `editing`, `teams`, `i18n`) are clean too.

### Verify on device (does not block G-D2)
- macOS: Cmd+A in the table with the native Edit menu (C1 depends on the custom item replacing `selectAll:`); Cmd+A in a Settings field.
- VoiceOver and NVDA: grid navigation, live regions, the modal sheet (`aria-modal` dialog, inert background), and the Settings window without a visible `h1`.
- Windows: WebView2 text size "Make text bigger" at 150-200 % (the rem container queries follow the WebView root font size; here tested with `html{font-size:32px}`),
  forced colours (double outline on the focused row).
- The native menu itself (Select All label and accelerator in all four languages).
