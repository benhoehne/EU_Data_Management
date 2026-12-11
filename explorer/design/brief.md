# EU Data Explorer – design brief (B0, DRAFT for gateway G-D1)

Status: draft, not approved. HIG citations use `page.md › Heading` from `.design-rules/references/hig/`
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

### Narrow (window < 760 px): sidebar collapses, inspector becomes a sheet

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
 row selected -> inspector as sheet (Esc closes)
 [=] -> sidebar as overlay
```

Layout is keyed to available width (size classes → CSS container queries), not device type:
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
- Glass/blur only on sidebar and toolbar, and none under reduced transparency (plan B5).
- Seal/logo only with communications-office approval; otherwise neutral app icon in brand red.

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

## 9. Open points for G-D1

1. Owner approval of this brief, wireframes and tokens (not yet given).
2. ~~Heidelberg values to be confirmed~~ **Done 2026-12-11:** `#C61826` (R198/G24/B38, Pantone 1805 C),
   `#590D08` (R89/G13/B8, Pantone 175 C) and sand `#F4F1EA` (R244/G241/B234, Pantone Warm Gray 1 C)
   match the CD manual p. 10. The manual's local copy is not in Git (`docs/local-files.md`).
3. Seal/logo usage approval.
4. Status colours (`--success/--warning/--danger/--info`) are own choices tuned for contrast, not
   from the CD.
