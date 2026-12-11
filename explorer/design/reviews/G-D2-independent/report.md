# G-D2 independent design review

> Coordinator note (2026-12-11): the ~85 screenshots (13 MB) referenced below were not committed to
> keep the public repo small; regenerate them with the specs in `capture-scripts/` (rename to `.spec.ts`).

Reviewed 2026-12-11 on `main` at `a7e4905` (branch `agent/G-D2-independent`). Report only: no app code, CSS or test was
changed. Method: plan v2 gate G-D2, order accessibility, conventions, craft, polish. I read the findings section of
`../G-D2/report.md` (A1-A6, C1-C7, K1-K8, P1-P5) but not its "Re-review" section, and judged each item from my own
screenshots, probes and the code.

Material: Chromium (Playwright 1.66) against the Vite dev build with the mock backend; screenshots in this folder; the capture
and probe scripts are kept as `capture-scripts/*.spec.ts.txt` (temporary specs, run from `explorer/ui`, not part of the suite).
HIG: only cited where the original report already did; the new items are labelled "own judgement".

## Verdict

**G-D2 passes with listed minor items.** No blocker, no "should" is open. Of the original findings, A1-A4, C1-C3, K1, K2 and
most could/polish items are closed. Still open, all of them *could* in the original report: A5 (roving tabindex / F6), C6
(no undo for Discard), C5 (menu extras, partly), K3-K5 (K4, K5 visible still), P2 (icon spacing) and P3 (dark ticked fill).
One new minor accessibility item (N1, `role="dialog"` on `<aside>`, axe "minor") has a one-line fix. The gate text says "no open
accessibility or convention findings": A5 and C6 are the only literal matches; the owner should accept them as backlog (they
were never "should") or have them done before G-D2 is signed.

Verified: axe-core (WCAG 2.0/2.1 A + AA + best-practice) on list, inspector docked, inspector modal at 900 px, Columns popover,
Matches, Settings and About, in light and dark, en and de, mock users `tester` and `Alice Example`: **no violation at serious or
critical; one "minor" (N1)**. The existing `gd2-fixes.spec.ts` matrix is a separate, larger axe run (not repeated).

## 1. Original findings

| # | Status | Evidence |
|---|---|---|
| A1 inspector crushes the content at 920 px | **closed** | `light-en-920-insp`/`dark-en-920-insp`: at 920 px the inspector is a sheet over a full-width table, toolbar complete (before: 360 px column). Docks at 1100 px+ (`light-en-1280-insp`: table keeps 720 px). |
| A2 layout ignores larger text | **closed** (with notes N5, N6) | Container queries are in rem (`app.css` 238, 245, 333-345) and `ui.svelte.ts` measures in rem. A script checked toolbar items for overlap or leaving the window, clipped text, page h-scroll, inspector h-scroll at 16/24/32 px root size x 1280/1100/920/700/600 px x en/de x inspector open/closed: **nothing found**. Screenshots `200pct-*` and `200pct-de-*`: sidebar goes icon-only, toolbar wraps to two rows, inspector is the sheet. |
| A3 inspector sheet not modal | **closed** | See section 3 (probe results): `aria-modal` dialog, `.sidebar`/`.content` inert, scrim, Tab wraps both ways, Escape and scrim and close button close it, focus returns to the grid. The Chromium accessibility tree contains only the dialog and its controls while open (no grid, no navigation). |
| A4 grid focus ring hidden / table looks selected | **closed** | `table-marked-focus-{light,dark}`: ring only around the active row; ticked rows carry a check mark; unticked rows have no bar. |
| A5 header sort buttons are tab stops, no F6 | **open (could)** | `DataTable.svelte:181` still renders one `<button class="sort">` per column; no roving tabindex, no pane cycle. Reachable, so it does not fail WCAG 2.1.1. |
| A6 small hit targets | **closed** | Sort buttons, summary links, facet summaries are `min-height: 24px` (`app.css` 358, 397); native checkboxes 1.0625 rem. Axe target-size rules clean. |
| C1 Select All collides with the predefined Edit item | **closed in code, verify on device** | Section 3. Own `select-all` item, routed in `commands.ts`; text fields select their text, the table ticks every row of the filter. |
| C2 disabled list-only controls on Matches/Conflicts | **closed** | `light-matches-1280`, `*-conflicts-*`: Send changes is the only control. |
| C3 Settings: six default buttons, repeated title | **closed** | `dark-settings-en/de`: all buttons plain, no red default, no repeated heading. |
| C4 Settings is minimizable | **closed** | `windows.rs` `.minimizable(false).maximizable(false)`. |
| C5 menu extras (Full Screen, Zoom, Windows mnemonics) | **partly closed (could)** | `menu.rs` has Window and Help submenus on macOS and a Help menu on Windows; no Alt mnemonics, no Full Screen item seen. Native menu: device only. |
| C6 Discard has no undo | **open (could)** | `PendingSheet.svelte:35` discards at once. A local queue entry; the original rated it optional. |
| C7 glass promised in the brief, not built | **closed** | Brief section 7 now says "Solid surfaces ... no glass/blur" (`brief.md:128`); `app.css:68` agrees. |
| K1 empty state at the bottom | **closed** | `dark-empty-1280`, `light-empty-*`: message under the header, centred, with "Clear filters". Same at 700 px. |
| K2 duplicate headings on Matches/Conflicts | **closed** | One `h1`; `light-matches-1280` starts with the intro paragraph. |
| K3 "COORDINAT-OR" mid-word break | **closed** | `app.css:383-384` `overflow-wrap: break-word; hyphens: manual`; `dark-de-700-insp`, `light-en-1280-insp` show "COORDINATOR" whole. |
| K4 uneven gaps under inspector fields | **open (could)** | `app.css:276` `.uf-hint { min-height: 1.2em }` still reserves a line under every field: PI to Amount gap is about 2x the label-to-field gap (`light-en-1280-insp`). |
| K5 "Match suggestions" wraps in the sidebar | **open (could)** | `light-matches-1280`: when selected (semi-bold) the label wraps to two lines and shifts the count. Sidebar is 14 rem. |
| K6 version wraps in the status line at 700 px | **closed at 700, still wraps at 920 in German** | `light-de-920-closed`: "Version 0.0.1" on its own line below the status line; hidden only below 47.5 rem. See N3. |
| K7 duplicate type-scale step | **open (note)** | `tokens.css:56-57` `--text-headline` = `--text-body` = 1.0625 rem. Harmless; ask whether `--text-body` is used. |
| K8 sheet legend size | **closed** | `app.css:382`; `200pct-de-920-export`: legend "Format" is subhead-sized. |
| P1 "No unsent changes" looks like a link | **closed** | Plain text in every shot. |
| P2 icon underlined with link text | **partly closed** | Underline now on the label only (`app.css:385`), but the icon touches the first letter ("Copy summary", all shots); add `gap: var(--space-1)` to `.summary .link`. "Show proposals without a PI" on Matches is a bordered button with underlined red text, a link and a button at once. |
| P3 dark selected row barely lighter | **partly closed** | `table-marked-focus-dark`: the red bar and the check carry state; the fill is still faint. Acceptable because it is not colour-only. |
| P4 logo block pushes items down on short windows | **open (note)** | Brand block is unchanged (about 120 px). Not reproduced as a defect at 700 x 700. |
| P5 popover shadow in dark | **not checked in detail** | Popover looks fine in `teams-*-dark-columns`. |

## 2. Questions asked for this review

### Logo at first paint (light and dark)
Not hidden, not late in a visible way, no jump. A frame sampler (requestAnimationFrame from page start, sidebar-logo box,
`.brand-name` Y, `img.complete`, `layout-shift` entries) shows in all four runs: the sidebar appears in the first frames with the
logo already decoded (about 85-115 ms after navigation, dev server); `.brand-logo` height constant at 81.3 px, `.brand-name`
Y constant at 97 px, **layout shift 0**. `<picture>` picks the correct source (colour in light, `logo-negative-120w` in
dark) before loading, so there is no colour-logo flash in dark mode. With the image request artificially delayed by 600 ms
(and 3 s for `logo-early-light.png`) the space stays reserved (width/height attributes plus padding) and the logo fades in
when ready; nothing moves. Conclusion: the flaky test was an assertion race (`img.complete` right after visibility), not a
visual defect. The fix in `a7e4905` (wait for the image to decode) is the right one; no app change needed. In the packaged app
the image is a local asset, so even the late-decode window is a frame or two.

### Select All
Read: `menu.rs:240-260` (own item `select-all`, `CmdOrCtrl+A`), `menu.rs:345-360` (routing), `commands.ts:120-127`.
Design is sound: the menu item is app-wide, so Rust sends it to the *focused* window; Settings and About get
`document.execCommand('selectAll')` (works in their inputs), the main window gets `menu-command select-all`, which `runCommand`
resolves by focus. Probe (menu event emitted through the mock backend, the same path as the real event):

| Focus | Result |
|---|---|
| toolbar search with text | whole text selected (0..11 of 11), no rows ticked |
| inspector PI field | text selected (0..8), no rows ticked |
| inspector "Amount" (text input) | text selected |
| Add-field sheet name input | text selected (0..10), no extra rows ticked |
| table (after a row click, no explicit focus call) | all rows of the filter ticked (31 rendered of 2,000, the list is virtual) |
| inspector `<select>` | nothing ticked; page text selected (execCommand fallback) |
| toolbar button | nothing ticked; **whole page text highlighted** (5,141 characters) |
| a facet checkbox in the Filters panel | nothing happens (`select()` on a checkbox is a no-op) |

Findings: none against the stated requirement. Minor (N2): when focus is on a button or checkbox, Cmd+A highlights the entire
UI chrome, which is what the system item did before; a no-op there would be calmer. Not needed for the gate. Not testable
here, verify on device: on Windows the muda accelerator may deliver Ctrl+A to the page as well as the menu, which runs
`markAll()` twice (idempotent, a second paginated query loop); on macOS confirm Cmd+A reaches `menu-command` while a text field
is focused (the native item is enabled). `DataTable.svelte:117-121` and the menu path are independent, so a duplicate is
harmless.

### Modal inspector sheet below 1100 px (probe at 900 px)
- Opens with `role="dialog"`, `aria-modal="true"`, name "Inspector"; focus moves to the panel itself.
- `.sidebar` and `.content` carry `inert`; the AX tree (CDP `getFullAXTree`) holds only the dialog, its Close and Add buttons: grid and navigation are gone for a screen reader. Scrim covers the window and closes on click.
- Tab and Shift+Tab wrap inside (60 Tab presses in the existing spec; mine: Shift+Tab from the panel goes to the last control, Tab from the last goes to Close).
- "Add field..." inside the sheet opens the native dialog on top; Escape closes only that dialog, the inspector stays, focus returns to "Add field...".
- Escape in an edited field restores the value and keeps the sheet; second Escape closes it; focus lands on the grid, `inert` removed. Close button and Alt+I (menu event) behave the same.
- Resizing across 1100 px while open drops `role`, inert and scrim (docked pane) and restores them going back; no stuck inert state.
- Dark: the scrim is `rgba(0,0,0,.4)` and is present (the element covers the window), but black over `#1c1c1e` is a weak dim (`modal-900-dark.png`); the sheet shadow does the separating. Polish N7.
- Known trade-off (N4): the status line (`role="status"`) lives inside the inert `.content`, so a status message produced while the sheet is open is not announced until it closes. Edits show their "Unsent" state inside the pane, so the loss is small.

### Container-query breakpoints at 200 % text
No clipping or overlap found by the script across 60 combinations. Visual check (`200pct-{1280,920,700}-{closed,insp,filters}`,
`200pct-de-*`): works. Remaining roughness, all minor: icons stay at pixel size while text doubles, so icon-only toolbar and
sidebar buttons look small next to 32 px text (N5); at 200 % the status line stacks the icon above the text (`200pct-700-closed`);
the Export sheet at 920 x 700 and 200 % is 628 px of a 906 px body, so "Exportieren ..." sits below the fold and is reachable only
by scrolling or Tab (`200pct-de-920-export*`); N6.

### Team sections (inspector and grouped columns)
`teams-{alice,carol,tester}-{light,dark}-*`. Inspector order is My team, Shared fields, one collapsed section per other team
("Other team: Team Alpha - read-only"); members get editable controls, a non-member sees values plus the lock line "Only
members of Team Alpha can change this field."; all sections are fine in light and dark, en and de; axe clean (also with all
"Other team" sections expanded). Columns popover: the "Show other teams' fields" switch sits first, with an explanatory
text; with it on, "Other team: ..." groups appear. Items: (N8) the user's own team group is the *last* block of a long list of
13 shared columns, below the fold of the popover with no scroll cue (`teams-carol-light-columns`: only the heading "My team:
Team Beta" peeks out); native checkboxes sit about 3 px above the label centre line (`teams-tester-dark-columns-others`).
"Reviewed - Not set" shows a red box with a minus for the unset tri-state; red is the brand colour, but a red minus can read as
"error" (own judgement, could).

## 3. New problems introduced by the fixes

None of them blocks. All minor.

| # | Sev | What | Fix |
|---|---|---|---|
| N1 | minor (a11y) | axe `aria-allowed-role` (minor): `<aside role="dialog">` is not an allowed role for `<aside>` (`Inspector.svelte`, `role={modal ? "dialog" : undefined}`). Browsers still expose it as a dialog (AX tree confirmed); some validators and strict AT may not. | Change the element to `<div class="inspector" role={modal ? "dialog" : "complementary"} ...>` (the pane keeps its complementary landmark as the explicit role, the CSS class selectors stay; check no stylesheet uses `aside.inspector`). One-line change plus the closing tag. |
| N2 | minor | Select All with focus on a button/checkbox highlights the entire page (see table). | In `commands.ts` `select-all`, replace the final `document.execCommand("selectAll")` with a no-op unless `el` is `body` or inside `.inspector .uf-value` etc.; optional. |
| N3 | minor | At 920 px in German (and any language whose status line is long) "Version 0.0.1" wraps onto its own line (`light-de-920-closed`): the version is hidden only below 47.5 rem. | `.statusline .version { display: none }` also under `@container content (max-width: 60rem)`, or `flex-wrap: nowrap` with `min-width: 0` on the message. |
| N4 | note | Status live region is inert while the modal inspector is open. | Accept, or move `StatusLine` out of `.content` so it is not inerted. |
| N5 | minor (200 %) | Icons (lucide `size` in px) do not scale with text. | Pass `size="1.25em"` (or rem) in Toolbar/Sidebar icon components. |
| N6 | minor (200 %) | Sheet actions can sit below the fold at 200 % and 700 px height. | `.sheet-actions { position: sticky; bottom: 0; background: var(--bg-cell) }` inside the scrolling `.sheet`. |
| N7 | polish | Dark scrim barely dims. | Scrim 0.55 in dark mode (own judgement). |
| N8 | minor | Columns popover hides the user's own team columns at the bottom; checkbox alignment 3 px high. | Put "My team" group directly after the switch, or add a visible scroll/max-height hint; `vertical-align: middle` or flex centre on `.col-row` labels. |

## 4. Needs a real device (does not block)
- VoiceOver (macOS) and NVDA (Windows): grid navigation with `aria-activedescendant`, the modal inspector dialog announcement, live regions (the status line, update notice), the Reviewed tri-state.
- Native menu: Cmd/Ctrl+A in each text field, in the grid, in the Settings window; whether the page also receives Ctrl+A on WebView2; the Window and Help menus.
- WebView2 text scaling ("Make text bigger" 200 %): the layout is verified with a root-size override in Chromium; the real setting scales through the same rem path but the sheet width (`min(24rem, 100vw)`) and the macOS WebKit text zoom should be looked at once.
- Forced colours / Windows high contrast on the new inspector focus ring.
- A real first-paint check of the logo in the packaged app (the dev server was used here).

## 5. Verification
- `npm ci` ok (0 vulnerabilities). Probes: 18 screenshot tests, 7 probe tests, 3 follow-ups, axe sweep (light and dark): all ran; axe result above.
- I did not re-run the repository suites (`npm test`, `npm run test:e2e`), the Rust build or Python: nothing in the code was touched.
- No file outside `explorer/design/reviews/G-D2-independent/` and `docs/status/G-D2-independent.md` is changed.
