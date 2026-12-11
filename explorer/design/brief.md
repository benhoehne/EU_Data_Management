# EU Data Explorer – design brief (B0, final at G-D1)

Status: **approved (owner, 2026-12-11), finalized against the CD manual** (Corporate Design, Universität Heidelberg; section 10). HIG citations use `page.md › Heading` from `.design-rules/references/hig/`
(development reference only, never bundled). Statements marked *own judgement* are not Apple text.
Brand colours confirmed against the official Heidelberg CD manual (Gestaltungshandbuch, p. 10 "Haus- und Zusatzfarben"), checked 2026-12-11 (see `tokens.css`).

## 1. Product and users

EU Data Explorer is a desktop app (Windows + macOS, Tauri 2) in which a small team at Universität
Heidelberg works with EU funding data: portal proposals and projects, match suggestions between
them, and the team's own fields (e.g. PI). Data arrives as a read-only snapshot from a shared
folder; users add their own values and decisions, which are sent back as changesets.

| User | Context | Needs |
|---|---|---|
| EU-office advisers (main users) | Daily, long sessions, keyboard and mouse, 1080p laptop or external screen | Find a proposal fast, filter, check status, enter PI, decide matches |
| Research-management staff | Weekly, reporting | Filter by programme/year/status, export exactly the filtered rows |
| Occasional readers | A few times a month | Look something up without learning the tool |

## 2. Core jobs

1. **Find** – search by acronym (incl. history), title, PI, ID.
2. **Filter** – facets with counts, `(blank)` distinct from `0`, dates in Europe/Brussels.
3. **Inspect** – partners, version history, linked proposal/project, user fields.
4. **Edit** – user fields only; portal fields are read-only; add a new field.
5. **Decide** – review match suggestions (accept / reject) with evidence; resolve conflicts.
6. **Export** – XLSX/CSV of all filtered rows, with the filter documented.

The single screen job: *get from a question to a trustworthy, exportable list of rows.*

## 3. Structure

Three-column desktop layout: sidebar (collections), content (table), inspector (selected row).
Collections in the sidebar, each with a count: **Proposals, Projects, Match suggestions,
Conflicts**. Match review and field editing are sheets over the content. Settings is a separate
window (⌘/Ctrl+,). Every command is also in the native menu bar (plan B0 item 8).

Commands: search ⌘/Ctrl+F, export ⌘/Ctrl+E, settings ⌘/Ctrl+,, reload ⌘/Ctrl+R, edit Enter,
cancel Esc.
Proposed with B6 / B6a (pending owner approval; all also in the menu bar): send changes ⌘/Ctrl+S, add field ⌘/Ctrl+Shift+N, set PI for
the selected rows ⌘/Ctrl+Shift+P, match with… ⌘/Ctrl+Shift+M, edit value F2 (as Enter), tick a row Space,
select all rows of the filter ⌘/Ctrl+A. Unsent changes and PI missing are menu items without a shortcut.

Platform: Apple design language inside the window; Windows keeps native title bar/controls
(optional Mica) and Ctrl shortcuts; macOS gets traffic lights, ⌘ and app menu (plan D4).

## 4. Wireframes

### Wide (window ≥ 1100 px): sidebar | table | inspector

```
+-----------------------------------------------------------------------------------------+
| (native title bar)                                                                      |
+----------------+----------------------------------------------+-------------------------+
| EU Data        | [Search proposals...      ] [Filters v] [Cols v]  [Export v]            |
| Explorer       +----------------------------------------------+-------------------------+
|                | Filter summary: Programme = Horizon Europe · Year >= 2024 · PI blank    |
| Collections    |   1 284 of 5 902 rows                                 (also export head)|
|  > Proposals   +----------------------------------------------+-------------------------+
|    5 902       | Acronym   Title            Status    PI    ^  | ACRONYM-X               |
|  Projects  311 |------------------------------------------   | Proposal · seq 42       |
|  Matches    18 | ACRONYM-X Long title...    Submitted Müller  |                         |
|  Conflicts   2 | FOO       Another...       Rejected  (blank) | Status   Submitted      |
|                | ...                                          | PI       Müller   [Edit]|
| Filters        | (virtualised, ~2 000 rows smooth)            |                         |
|  Programme     |                                              | Partners (7)            |
|  Year          |                                              | Version history         |
|  Status        |                                              | Linked project          |
|                +----------------------------------------------+ User fields             |
| (!) Snapshot   | 2 pending edits · Snapshot 10 Dec 08:12      |                         |
|  10 Dec 08:12  |                                              |                         |
+----------------+----------------------------------------------+-------------------------+
```

### Narrow (window < 1100 px): inspector becomes a modal sheet; below 760 px the sidebar collapses too

```
+-----------------------------------+
| [=] Proposals        [Search][Exp]|
+-----------------------------------+
| Programme = HE · Year >= 2024     |
| 1 284 of 5 902                    |
+-----------------------------------+
| ACRONYM-X      Submitted   Müller |
| FOO            Rejected    (blank)|
| ...                               |
+-----------------------------------+
| 2 pending · Snapshot 10 Dec 08:12 |
+-----------------------------------+
 row selected -> inspector as modal sheet (Esc closes, focus returns to the row, content behind is inert)
 [=] -> sidebar as overlay
```

Layout is keyed to available width (size classes → CSS container queries in `rem`, so larger text switches
earlier; 1100 px = 68.75 rem, 760 px = 47.5 rem at 16 px), not device type. The default window is 920 px wide, so
it opens the inspector as a sheet and the toolbar (Send, Export) stays whole. References:
`cross-platform.md › Vocabulary`, `split-views.md › Desktop (macOS)` (hide a pane, give several ways
to restore it, thin divider, sensible min/max pane sizes).

## 5. Signature element: the filter summary that is also the export header

A one-line, human-readable summary of the active filters and the row count sits directly above the
table. It is the same text, plus snapshot `seq`/date and time zone, that becomes the `Filter` sheet
in XLSX and the companion `.txt` for CSV. Why it belongs here: the team's recurring pain is
trusting an exported list; the summary makes "what you see is what you export" visible and
auditable. Each chip is removable; the summary is selectable text (copy into an e-mail).
*Own judgement* – no HIG page prescribes it.

## 6. Motion

One moment: the inspector slides in/out over `--dur-base` with `--ease-sheet` (`motion.md ›
Best practices`: motion should be purposeful, optional and not the only way to get information).
Everything else is instant. All motion is removed under `prefers-reduced-motion` (tokens set
durations to 0).

## 7. Visual direction and tokens

- Semantic tokens from the skill (`--label`, `--bg-grouped`, `--accent`, …); brand layer on top:
  Heidelberg red `#C61826` as accent (selection, focus, links, active sidebar item, primary
  button), red-brown `#590D08` only for pressed/header rule, sand `#F4F1EA` for grouped and
  inspector backgrounds (`color.md › Best practices`; `dark-mode.md › Dark Mode colors`).
- Dark mode follows the OS (no in-app switch). Dark accent text uses the derived `#ED6974`;
  `#C61826` stays fill-only with white text (2.88:1 as text on `#1C1C1E` fails).
- Red is the brand, not an error signal: errors, conflicts and warnings carry text + icon.
  Status is never conveyed by colour alone (`accessibility.md › Vision`).
- Fonts: system stack only; the CD typeface Trade Gothic is licensed and not embedded; no SF
  files or SF Symbols; one free icon set (e.g. Lucide) matched to text weight.
- Solid surfaces on both platforms; no glass/blur or vibrancy (owner decision 2026-12-11, replaces the earlier
  "glass on sidebar and toolbar" promise; nothing in the app was ever translucent). Reduced-transparency
  preferences therefore need no special case beyond the flat `--fill` tokens in `tokens.css`.
- Logo bundled, seal as app icon (owner decision 2026-12-11); usage rules in section 10.

## 8. Component map

| Function | Pattern | HIG citation |
|---|---|---|
| Proposals / Projects / Match suggestions / Conflicts | Sidebar with counts | `sidebars.md › Best practices`, `› Desktop (macOS)` |
| Match review (pair side by side, evidence, Accept / Reject) | Split view + sheet | `split-views.md › Desktop (macOS)`; `sheets.md › Best practices`, `› Desktop (macOS)` |
| PI entry with autocomplete | Text field with suggestions | `text-fields.md › Best practices`; `combo-boxes.md › Best practices` |
| Search, filter, columns, export | Toolbar + search field | `toolbars.md › Actions`, `› Item groupings`; `search-fields.md › Tablet and desktop (iPadOS, macOS)` |
| Record table | Table, sortable columns, row context menu | `lists-and-tables.md › Desktop (macOS)`; `context-menus.md › Desktop (macOS)` |
| Facet filters | Sidebar section / popover | `sidebars.md › Best practices`; `popovers.md › Desktop (macOS)` |
| Record detail | Inspector pane (right) | `split-views.md › Desktop (macOS)` (no dedicated HIG "inspector" page; also mentioned in `toolbars.md`, `windows.md`) |
| Edit value / add field | Sheet, typed inputs | `sheets.md › Best practices`; `text-fields.md › Best practices` |
| Settings (shared folder path, name, CSV separator) | Settings window, ⌘/Ctrl+, | `settings.md › Desktop (macOS)` |
| Native menu bar, command map | Menu bar | `the-menu-bar.md › Best practices` |
| Status (snapshot age, pending edits, update available) | Text + icon, never colour only | `accessibility.md › Vision`; `color.md › Inclusive color` |

Heading anchors were taken from the page headings in the pinned skill commit; the exact
sub-bullet within each section is to be cited per UI PR (plan B5).

## 9. G-D1 points (closed 2026-12-11)

1. Brief, wireframes, tokens: approved by the owner on condition of finalization against the CD manual (done, section 10).
2. Heidelberg colours confirmed (`#C61826` Pantone 1805 C, `#590D08` Pantone 175 C, sand `#F4F1EA`; manual p. 10).
3. Seal/logo: bundled in the app, seal as app icon (owner decision). Assets and notice in `explorer/design/brand/`.
4. Status colours (`--success/--warning/--danger/--info`) are own choices tuned for contrast, not from the CD.
5. Negative logo for dark grounds (manual p. 6): not among the local files, so derived (white wordmark/separator, seal unchanged), owner-approved 2026-12-11; see 10.2. App icon: squircle plate approved the same day; see 10.4.

## 10. Corporate design (manual pages cited as "CD p. n")

### 10.1 Rules that apply (CD pp. 5-9)
Logo = seal + separator + wordmark with claim, used only in this fixed combination (CD p. 5). Never recoloured,
distorted, cropped or re-typeset. **Screens use the "geöffnetes Siegel"** (simplified: quatrefoils removed; CD p. 8,
"Bildschirm ... um ein Verschwimmen zu vermeiden"); our derived PNGs come from the `small` source files, which are
that version (checked: no quatrefoils in the gothic architecture). Colour version for all coloured media; b/w version
only where colour is not possible (CD p. 6).

### 10.2 Where the logo appears (and where not)
HIG `branding.md › Best practices`: do not repeat the logo throughout the app; branding defers to content. So:

| Place | Asset | Size | Notes |
|---|---|---|---|
| About window / first-run welcome | `logo-color-240w@1x/@2x.png` | seal a = 126 px, logo 240x126 px | Protection unit c = a/14 = 9 px; margin d = 2c = 18 px on all sides |
| Sidebar header (wide layout), above "EU Data Explorer" | `logo-color-120w@1x/@2x.png` | seal a = 63 px, logo 120x63 px (`--logo-seal-size: 64px`) | c = 4.5 px (`--logo-clear`); nothing within c of the artwork |
| Window title bar, table, inspector, sheets, narrow layout | none | - | content first; app name as text |
| App icon (Dock, taskbar, installer) | seal only, `explorer/src-tauri/icons/*` | 1024 master | see 10.4 |

Protection zone (CD p. 7): c = a/14 (check: CD p. 9 table, A4 a 35 mm / c 2.5 mm, A5 24.7 / 1.75 = 1:14); the zone is
c around the logo's outer edge, margin d = 2c. The PNGs are trimmed to the artwork (no built-in margin), so the shell
adds the margin with CSS (`padding: var(--logo-clear)` or more), never by editing the image. Min size: the CD states a
minimum only in mm for print (a = 24.7 mm below A4 ~ 93 px at 96 dpi); for screens (own judgement) do not go below
a = 56 px, where the wordmark cap height is still ~ 8 px.

Light vs dark (decision 2026-12-11): in dark mode use the **negative logo** (`logo-negative-{120w,240w}@1x/@2x.png`)
directly on the app's dark background (`--bg` #1c1c1e / `--bg-elevated`), **no plate**. Per CD p. 6 the seal stays as in
the colour logo; only separator and wordmark are white. The manual's own ground is #1A171B, practically the same as
our dark `--bg`. Light mode keeps `logo-color-*`. The CD limits the negative version to "Ausnahmefälle" on dark grounds;
a dark-mode UI is such a ground (own judgement). The protection zone (c = a/14) is unchanged and is kept free by CSS
padding on the plain background. The b/w files stay unused in the UI (reserved for print/exports).

The negative files are derived, not delivered by the university (none was available): made from the colour "small"
source by setting the RGB of the wordmark and separator (x >= 1000 px of the 1890 px source, alpha channel untouched,
so edges keep their anti-aliasing) to white; the seal pixels are byte-identical to the colour logo. Recorded in
`brand/NOTICE.md`; ask Kommunikation und Marketing for the official file when convenient and swap it in.

Shell instructions for B1/B5 (not implemented here, `explorer/ui/` belongs to B1): `<img>` with `srcset`
(`@1x 1x, @2x 2x`), `width`/`height` attributes set to the CSS size, `alt="Universität Heidelberg"` in About and
`alt=""` (decorative, adjacent text "EU Data Explorer") in the sidebar; no `filter`, `opacity`, `object-fit: cover`
or CSS transforms on the image; switch colour/negative with `<picture>` and `prefers-color-scheme` (no plate). Import assets from `explorer/design/brand/` through Vite
(copy at build time; the folder is not moved).

### 10.3 Typography (CD p. 11)
CD: Trade Gothic LT Std Bold + Light; headlines in capitals with Bold/Light contrast; Light for sublines; running
text Light in print, headings Bold. Trade Gothic is a licensed font and **not embedded** (system stack stays, plan B0
item 6). Mapping (own judgement, checked against HIG):

- HIG `typography.md › Ensuring legibility`: "avoid light font weights" -> the CD's Light is **not** used; the contrast
  is expressed as Bold (`--brand-headline-weight: 700`) against Regular body text.
- Capitals: only for brand surfaces (About title, welcome/empty-state headline), via
  `--brand-headline-transform: uppercase`, never for table headers, sidebar items, buttons or data (legibility,
  German compounds, and `typography.md › Conveying hierarchy` expects weight/size, not case, for hierarchy).
- HIG `branding.md › Best practices` ("custom font for headlines, system fonts for body") would permit Trade Gothic for
  headlines; we do not, for licensing. If the university provides a webfont licence later, only `--font` for
  headline surfaces changes.
- Dynamic type/text sizes stay as in the token scale.

### 10.4 App icon
Seal only (round "Bildzeichen", geöffnete version, unaltered, colour) on a **rounded-square plate** (owner decision
2026-12-11). HIG `app-icons.md › Icon shape` says the system masks square layers on macOS; Tauri's `.icns` is a
pre-composed raster (no Icon Composer layers), so the plate is part of the file (own judgement: a lone circle would
look undersized next to the rounded-square neighbours in Dock and Finder).

- Plate colour: **sand `#F4F1EA`** (CD palette, manual p. 10). Reasons (own judgement): `app-icons.md › Design` asks for
  "a simple background, such as a solid color" that "emphasizes foreground content"; sand is warmer than the white
  of windows and Finder, so the plate stays visible, and the brand red and the dark rim stand out clearly
  against it (brand red on sand: contrast not separately checked; the plate is decorative, the seal is not text). Pure white would merge with light surfaces.
- Shape: squircle (superellipse, exponent 5, close to the Apple icon curve), not a plain rounded rectangle.
- macOS (`icon.icns`, `icon.png`, `32x32`, `64x64`, `128x128*.png`): plate 824 px on the 1024 canvas (macOS template
  proportion, 100 px margin), seal 76 % of the plate, soft shadow (offset 10 px, blur 14 px, 28 %) as in the
  standard template; no gloss or other effects.
- Windows (`icon.ico`, `Square*Logo.png`, `StoreLogo.png`): plate 960 px (32 px margin), seal 80 % of the plate, no
  shadow. Windows draws no system shadow, and the 16/24/32 px taskbar sizes gain pixels from the larger plate and
  seal. At 16 px the seal reads as a red disc with a dark rim, as before; the plate edge is faint on white
  taskbars (sand vs white), which is acceptable because the seal carries the recognition.
- Reproduce: `python3 explorer/design/brand/make_icon_master.py <dir>` writes both 1024 masters; run
  `cargo tauri icon <master> -o <dir>` (v2) for each, take the macOS output for `icns`/`png` files and the Windows
  output for `ico`/`Square*`/`StoreLogo`; do not copy `android/` or `ios/`.

## 11. Languages (i18n, owner decision 2026-12-11)

- Default language **English**; **Deutsch, Français and Español** are built in. Settings > General > Language:
  System (the OS language if it is de/fr/es, else English), English, Deutsch, Français, Español. The names of the
  languages are always shown in their own language. The choice is stored in `preferences.json` (`language`) and applies
  to all windows at once (`settings-changed`) and to the native menu (rebuilt by the shell, accelerators unchanged).
- All UI text lives in `ui/src/lib/i18n/` (`en.ts` is the source of truth; a test fails on a missing or extra key or a
  different placeholder set). Plurals use `{n, plural, one {...} other {...}}`. Use the portal's terms
  (DE Antrag/Projekt/Koordinator, FR proposition/projet/coordinateur, ES propuesta/proyecto/coordinador).
- **Data is never translated**: user-defined field labels, portal values (role, status codes, funding schemes) and text
  that comes from the Rust side. Core column labels stay English in the core (parity cases); the UI and the
  XLSX/CSV headers translate them **by column key** and fall back to the core label.
- Numbers, money and dates use `Intl` with the app language (English stays en-GB). Number input accepts `1.234,56` and
  `1,234.56` in every language and refuses `1.234` as ambiguous. CSV separators stay the Settings choice.
- Layout: copy in German, French and Spanish is longer; the toolbar labels give way to icons earlier in those languages
  (`:lang()` container queries in `app.css`). Test at 700 px and at 780-1400 px.
