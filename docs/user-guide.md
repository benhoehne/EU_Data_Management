# EU Data Explorer – user guide

For research-funding staff who use the EU Data Explorer app. No technical knowledge is needed.

Labels are written as they appear in the app in English. The app can also be switched to Deutsch,
Français or Español (see [10](#10-language-and-settings)); the labels there are translations of
these. Shortcuts are given as **⌘** (macOS) / **Ctrl** (Windows). The screenshots show the English app in
light mode with made-up sample data.

## Contents

1. [What the app is](#1-what-the-app-is)
2. [Install](#2-install)
3. [First start](#3-first-start)
4. [Find and filter](#4-find-and-filter)
5. [Export](#5-export)
6. [Edit](#6-edit)
7. [Conflicts](#7-conflicts)
8. [Enter PIs](#8-enter-pis)
9. [Review match suggestions](#9-review-match-suggestions)
10. [Language and settings](#10-language-and-settings)
11. [Troubleshooting](#11-troubleshooting)
12. [Keyboard shortcuts](#12-keyboard-shortcuts)

## 1. What the app is

EU Data Explorer shows the university's EU proposals and projects from the EU Funding & Tenders
Portal. You can search, filter, sort and export them, and add your own information.

- The data is a **snapshot**: a copy that the operator (the colleague who runs the weekly update)
  publishes once a week. The status bar at the bottom shows which snapshot you are looking at and
  when it was published.
- The portal data itself is **read-only**. You add your own information in *user fields* (for
  example a status or a comment), you enter the **PI** (principal investigator) of proposals, and
  you decide on match suggestions.
- Your edits are **not visible to others at once**. They stay on your computer until you send
  them, and then they reach everyone with the operator's next run (see [6](#6-edit)).

![Main window: sidebar with Proposals, Projects, Match suggestions and Conflicts; toolbar with search, Filters, Columns, PI missing, Send changes and Export; the table; the inspector on the right; the status bar at the bottom.](images/user-guide/main-window.png)

## 2. Install

You need no administrator rights. The app is not signed with a paid developer certificate, so
your computer asks for confirmation **once** on the first start. This is expected.

Download the installer for your system from the **GitHub Releases page** of the project (the
operator gives you the link).

### Windows

1. Download `EU-Data-Explorer_<version>_x64-setup.exe` and double-click it.
2. A blue window "Windows protected your PC" (German: "Der Computer wurde durch Windows geschützt")
   appears. Click **More info** ("Weitere Informationen").
3. Click **Run anyway** ("Trotzdem ausführen").
4. Finish the setup. The app is installed for your user only; no password prompt appears.

If there is no "Run anyway" button, the device blocks unsigned apps. Use a university-managed
device or ask the operator.

### macOS

1. Open the downloaded `.dmg` file.
2. Drag **EU Data Explorer** into your own **Applications** folder (`~/Applications`). The app **must
   live in Applications** (or another folder you own) and not run from the disk image or the
   Downloads folder: otherwise the in-app update cannot replace it. The main `/Applications` folder
   also works only if your account may write to it (see [11](#11-troubleshooting)).
3. Start the app from there. macOS says it cannot verify the app, and the app does not open.
4. Open **System Settings › Privacy & Security**, scroll down to the message about
   "EU Data Explorer" and click **Open Anyway**. Confirm with your password or Touch ID.
5. Start the app again. From now on it opens normally.

Do not run the app straight from the disk image; copy it first.

### Updates

The app checks for a new version by itself when it starts and then once a day while it is running.
You do not have to do anything for that. When a version is available, a notice appears: "Update
available: version … of EU Data Explorer." with **Install…** and **Later**, and the status bar shows
"Update … available (Settings)".

1. Click **Install…** in the notice, or open **Settings…** (**⌘,** / **Ctrl+,**).
2. Under **Update**, click **Check for update** (if the notice did not already find one), then
   **Install update**.
3. The app closes, updates itself and starts again.

If you do not want the automatic check, untick **Check for updates automatically** under **Update** in
Settings. You can still use **Check for update** yourself at any time. **Later** hides the notice until the
next version or the next start.

**macOS:** the app replaces itself in place, so it must sit in Applications as described above. If it
does not, the update stops with "Move EU Data Explorer to Applications first".

Updates installed this way show **no further warnings**: the first-start confirmation above is a
one-time step. (On Windows, a manual download of a new setup file would show the blue warning again.)

### Uninstall

**Windows:** remove the app under **Settings › Apps › Installed apps**. If you still have changes that
were not sent, the uninstaller asks first: **Yes** keeps them (you can send them after installing the app
again), **No** deletes them, **Cancel** stops the uninstall so you can send them first. **macOS:** drag the
app from Applications to the Trash; unsent changes stay on your computer and are still there if you install
the app again.

## 3. First start

1. At the first start the window says **Welcome** and "Choose the shared folder". Click
   **Open Settings…**.
2. Under **Shared folder** click **Choose folder…** and pick the shared OneDrive folder that the
   operator shared with you. Choose the folder that contains `EU-Data-Explorer`, not the folder inside.
   The app confirms: "EU-Data-Explorer found with a manifest."
3. Type **Your name** (used to label your changes).
4. Close Settings. The snapshot loads and the lists fill.

**Important: keep the folder on your device.** OneDrive may store files "online only" and
download them on demand, which can make the app fail or slow. In the OneDrive folder on your computer:

- Windows: in File Explorer, right-click the shared folder › **Always keep on this device**.
- macOS: Control-click the folder in Finder › **Always Keep on This Device**. (If you do not see it, **Download Now**
  fetches the files once.)

If the folder shows a cloud icon instead of a check mark, it is not yet kept on the device. The exact
wording of OneDrive's menu depends on its version and language; what matters is that the files are
stored on your computer, not only online.

![Settings window with the sections General (Language), Shared folder, CSV export, Snapshot and Update.](images/user-guide/settings.png)

The app asks no further questions. Each week, **Reload Snapshot** (**⌘R** / **Ctrl+R**) picks up
the new data; the status bar shows "New snapshot … available" with a **Reload** link when one is there.

## 4. Find and filter

Use the sidebar (or the **View** menu) to switch collections:

| Collection | Shortcut | Shows |
|---|---|---|
| **Proposals** | ⌘1 / Ctrl+1 | all proposals |
| **Projects** | ⌘2 / Ctrl+2 | funded projects |
| **Match suggestions** | ⌘3 / Ctrl+3 | possible duplicates and links to review ([9](#9-review-match-suggestions)) |
| **Conflicts** | ⌘4 / Ctrl+4 | your changes that could not be applied ([7](#7-conflicts)) |

The number next to each name is a count. The toolbar (search, **Filters**, **Columns**, **PI missing**,
**Export**) appears only on the two lists, **Proposals** and **Projects**; on **Match suggestions** and
**Conflicts** only **Send changes** stays.

### Search
Type in the search box ("Search acronym, title, PI, ID") or press **⌘F** / **Ctrl+F**. The list
narrows while you type.

### Filters
1. Click **Filters** (**⌘⇧F** / **Ctrl+Shift+F**).
2. Open a column in the panel:
   - lists of values: tick one or more values (the number is how many rows have it);
   - text columns: type a word into "contains…";
   - number and date columns: enter **From** and/or **To** to filter a range. Either can stay empty.
     Text and range entries take effect when you press **Enter** or leave the field; ticking a
     value takes effect at once.
3. Active filters appear as chips above the table. Click the **x** on a chip to remove one, or
   **Clear all** in the panel.

The line above the table shows "N of M rows". **PI missing** in the toolbar shows only rows without a PI.

If no row matches, the table says "No rows match the filter" and offers **Clear filters**, which
removes all filters and the search at once.

![The Filters panel with a ticked status value, a chip above the table and an open date range (From and To).](images/user-guide/filters.png)

### Saved filters
Keep a filter you use often. **Saved filters** in the toolbar opens the list.

- **Save current filter…** asks for a name and stores the filters, the search text and the sort order
  as they are now. It stays disabled while there is nothing to save (no filter, no search, default
  sort). The list does **not** remember which columns are shown, their widths or their order. If a saved
  filter with that name exists, the app asks whether to replace it.
- Click a name to apply it. It replaces the filters, search and sort on screen. The same list works in
  **Proposals**, **Projects** and with **PI missing**: conditions on columns that the view does not have are
  skipped, and the status line names them ("2 conditions skipped: Partners, sort by Role – not in this view").
  A condition on a custom field that no longer exists is skipped and named in the same way.
- The line above the table shows which saved filter is active, and "(modified)" once you change the filters
  afterwards. The filter in the list stays as saved until you choose **Overwrite with current filter**.
- Per entry: **Rename**, **Overwrite with current filter** and **Delete**. After a delete the status line
  offers **Undo** for a few seconds.
- **Export…** writes the whole list to a JSON file and **Import…** reads one, for example to move your
  filters to your other computer. Import adds the filters of the file; if a name already exists, the app asks
  whether to replace the existing filter. A file that is not a saved-filters file, is damaged or has an
  unknown version is refused and nothing changes.

Saved filters are personal and stay on this computer (in the app's own storage). They are never sent to the
shared folder or to the operator. Conditions are kept by the column's internal name, so they survive a change
of the app language.

### Columns and sorting
- **Columns** (**⌘⇧C** / **Ctrl+Shift+C**): tick the columns you want to see. At least one stays on.
- Click a column heading to sort; click again to reverse.
- Fields of other teams and other people's personal fields are listed only after **Show other teams' and personal fields** is ticked; see [Teams](#teams) and [Personal fields](#personal-fields).

- **Column width:** drag the right edge of a column heading to make the column wider or narrower;
  **double-click** the edge to fit the column to its content (to the rows loaded so far). With the keyboard,
  Tab to the edge of the heading you want (the heading row is one tab stop; move along it with the arrow keys),
  then **Left/Right** change the width, **Shift+Left/Right** in bigger steps, **Enter** fits it to the content and
  **Home** resets it. A column cannot get narrower than about 4 characters' worth of space (4 rem). The widths are
  remembered on this computer, for Proposals and Projects separately; **Columns → Reset columns** brings
  back the default widths and order. If the columns are wider than the window, the table scrolls sideways.
- **Column order:** drag a column heading left or right; a vertical bar shows where it will land, and
  letting go moves the column (a drag does not sort, and the edge of a heading still resizes). With the
  keyboard, focus a heading and press **Alt+Left** / **Alt+Right** to move that column one place. The order is
  remembered on this computer together with the widths, for Proposals and Projects separately, and **Export**
  writes the columns in the order you see.

### Copying values and filtering by a value
- Click a cell, or move within the row with **Left/Right** (the frame moves from the row to a cell), and press
  **⌘C** / **Ctrl+C**: the cell is copied as plain text, **as it is shown** (a number as "250,000.50" in
  English, a date in the app language), so it pastes into a spreadsheet the way you see it. With the frame on
  the row (no cell), **⌘C** copies the whole row as tab-separated text. The status line says "Copied".
- Right-click a cell: **Copy value**, **Copy row**, **Copy ID** and **Filter by this value**. The last one
  sets or adds a filter on that column for exactly this value: a list column (status, programme, …) gets the
  value ticked, a text column the text filter, a number or date column the range filter with the same value
  as From and To. The status line says "Filter added", and the chip appears above the table.
- **Note:** the **range filters accept plain numbers (`250000.5`) and ISO dates (`2026-03-15`) only**, not the
  localised display (`250,000.50`, `15 Mar 2026`). Pasting a copied number or date into a range field therefore
  does not work; use **Filter by this value** instead, which writes the right form for you. Text fields and
  the search box take pasted text as it is.
- In the inspector every field and value has a small copy button ("Copy PI", …), also for read-only fields.
- In a text field ⌘C / Ctrl+C keeps copying the selected text.

### Inspector
Click a row to see everything about it in the inspector on the right (hide or show it with
**⌘⌥I** / **Ctrl+Alt+I**). It shows the portal **Details**, your **User fields**, **Partners**,
**Linked records** (click a name to jump to it), **Version history** and **Acronym history**.

When the inspector is docked, drag its **left edge** to make it wider or narrower (the table gives up or gets the
room); with the keyboard, Tab to the edge and use **Left/Right** (**Shift** for bigger steps), **Home** resets.
**Double-click** the edge to go back to the default width. The width is remembered on this computer. The
inspector sheet in a narrow window has a fixed width.

In a **narrow window** (less than about 1100 px wide, which includes the default window size) there is no
room beside the table, so the inspector opens as a **sheet** on top of the window. While it is open the
rest of the window is dimmed and cannot be used; close it with the **x**, with **Esc** or by clicking
outside, and you are back in the table. Make the window wider and it docks to the right again.

![Main window with the inspector scrolled to the user fields (PI, amount, contact person, due date, priority, reviewed) and the folded sections of other teams.](images/user-guide/inspector.png)

![A narrow window: the inspector covers the table as a sheet.](images/user-guide/inspector-sheet.png)

### Selecting rows
- Arrow keys, Page Up/Down, Home and End move through the list.
- **Space** ticks a row; **⌘/Ctrl-click** adds a row; **Shift-click** selects a range;
  **⌘A** / **Ctrl+A** selects all rows of the current filter **when the table has the focus**
  (click into the table first). In a text field it selects the text instead. **Esc** clears the selection.
- Right-click a row (or press Shift+F10) for **Edit…**, **Set PI…**, **Match with…**, **Copy value** (on a
  cell), **Copy row**, **Copy ID**, **Filter by this value** (on a cell) and **Show inspector**.

## 5. Export

1. Set the filters, columns and sorting you want.
2. Click **Export** (**⌘E** / **Ctrl+E**).
3. Choose the format:
   - **Excel workbook (.xlsx)**: real numbers and dates; the filter is documented on a second sheet.
   - **CSV (.csv)**: plain text. The filter is written to a companion `.txt` file.
4. Click **Export…**, choose where to save.

![The Export sheet with the format choice Excel workbook or CSV.](images/user-guide/export.png)

The export contains **all rows of the filter** (not only those on screen) and the columns that are visible.
The column headings follow the language of the app. The filter description (second sheet of the Excel
file, companion `.txt` of a CSV) is always in English.

**CSV separators:** open **Settings…** › **CSV export** and set **Field separator** (Semicolon,
Comma, Tab or Bar) and **Decimal separator** (Comma or Point). The default (semicolon and decimal comma) suits a German
Excel. If your Excel puts everything into one column or shows numbers as text, change these two
settings. Excel (.xlsx) files are not affected.

Export also works while **PI missing** is on: the file then contains exactly the rows without a PI that the table shows (visible columns, current sort), and its Filter sheet (or the CSV summary) says "PI missing".

## 6. Edit

### What you can edit
Portal data (title, budget, dates from the portal) cannot be changed. You edit **User fields**.

1. Click a row, or select it and press **Enter** or **F2**.
2. In the inspector under **User fields**, change a field:
   - **dropdown**: pick a value, or "(blank)" to clear it. The **+** button adds a new value ([below](#add-a-dropdown-value));
   - **text**: type; the change is taken when you leave the field or press Enter;
   - **number**: type digits. A decimal comma or a decimal point both work (`1234,56`, `1234.56`), and
     thousands separators are understood if both marks are used (`1.234,56` or `1,234.56`). A single
     separator with exactly three digits after it, such as `1.234`, is ambiguous: the app says what it
     could mean ("could mean 1.234 or 1234") and asks you to write it unambiguously. Anything that is not
     a number is refused with a message. The field shows the number in the decimal mark of the app's language;
   - **date**: pick a date with the date picker or type it in the format your system uses;
   - **yes / no**: tick the box; **Clear** resets it to "Not set";
   - **person**: type a name; earlier names are suggested.
3. If the entry is not valid, a message appears below the field; fix it and try again.

### Unsent changes and Send
A change is first only **local**. A marker "Unsent" appears at the field and in the table cell, and
the status bar reads "N unsent".

![A PI entered in the inspector: the field is marked Unsent, the status bar says 1 unsent and Send changes is active.](images/user-guide/editing-unsent.png)

- **Send changes** (**⌘S** / **Ctrl+S**) in the toolbar sends all of them at once. This writes one
  file into your own folder in the shared folder.
- **Unsent changes…** (File menu, or click the status bar entry) lists everything. **Discard**
  removes a change you do not want to send. The row then reads "Discarded: …" with an **Undo** button for
  8 seconds; the change leaves the queue when the time is up, when you close the sheet or when you send.
  (If you quit the app within those seconds, the change is still in the queue.)

![The Unsent changes sheet listing one change with a Discard button.](images/user-guide/unsent-changes.png)

![After Send changes: the notice "Sent 1 change to the shared folder", and the field says "Sent, waiting for the operator".](images/user-guide/send.png)

After sending, the field says "Sent, waiting for the operator". The change becomes visible for
everyone, including you, **after the operator's next run** and your next **Reload Snapshot**. Nothing is lost if you
close the app before sending: unsent changes are still there next time.

### Working offline
You can edit without a connection. Changes stay unsent. Press **Send** when the shared folder is
available again (connected and synced by OneDrive). The data you see is the last good local copy; the status bar says
"Warning: last good local copy" if the folder could not be read.

### Changes by others before the weekly update
Colleagues' changes reach everyone only after the operator's next run. To avoid surprises in the meantime, the app
also reads the changes that others have **already sent** to the shared folder (read-only; it still writes only to
your own folder) and shows them on top of the published data:

- In the table such a cell shows the other person's value in italics with a dotted underline and a people icon.
  Hover over it: "Sent by {name}, {time}: not yet published".
- In the inspector the field shows the value, the line "Sent by {name}, {time} – not yet published" and the
  published value ("published value: …").
- The status bar says "N changes by others not yet published".
- If two people sent different values for the same field, the cell keeps the published value and carries a
  warning icon: "Conflict: waiting for the operator". The inspector lists the competing values. The operator decides;
  you do not need to do anything. Your own unsent changes always win on your screen.

**Sorting, filtering and export use the published values only** (exactly like your own unsent changes), so a list
and an export never contain half-published data. Changes that the operator's rules would refuse (for example a
team field of another team) are not shown. The app looks again when you switch back to the window and every two
minutes; if the shared folder is not available the last result stays and nothing is reported as an error. Only
changes of values in existing fields are shown; matches, new fields and new dropdown values appear after the update.

### "(from proposal)" on projects
A project can show a value that is marked **(from proposal)**. The project has none of its own, so it
displays the value of its linked proposal. If you type a value into the project, it gets
**its own** value and no longer follows the proposal.

### Add a field
1. Click **Add field…** in the inspector (**⌘⇧N** / **Ctrl+Shift+N**).
2. Enter a **Name**; the **Key** is filled in automatically. It is the technical name in exports and
   cannot be changed later.
3. Pick the **Type**: Text, Number, Date, Yes / no, Choice or Person. For Choice, enter the allowed
   values, one per line.
4. If your snapshot has teams, pick the **Team**: one of *your own* teams, or **Shared (all)**. With
   exactly one team it is preselected; otherwise the field is shared. Or tick **Personal (only me)**
   (then the team choice is off): only you can change that field. See [Teams](#teams) and
   [Personal fields](#personal-fields).
5. Tick **Proposals** and/or **Projects**, then **Add field**.
6. Send your changes. The field is active for everybody after the operator's next run.

Fields cannot be deleted in the app. Ask the operator to archive one.

### Add a dropdown value
1. Click the **+** next to the dropdown.
2. Enter the new value(s), one per line, and click **Add choice**.
3. Send. Everyone sees the new value after the operator's next run. Values cannot be renamed or removed.

### Teams
Teams organise the fields. The operator creates the teams; you join one yourself in Settings (below). The
app shows teams and members from the snapshot. If your snapshot has no teams, none of this appears and all fields are shared. A field belongs either to **one team** or to nobody in particular (a **shared** field such
as PI, which everyone can change).

- In the inspector, **My team: …** comes first (one section for each team you are in), then **Shared
  fields**, then **Other team: …**. The sections of other teams are folded; open one to read it. Their
  fields are shown as plain text with the note "Only members of <team> can change this field."
- In **Columns**, the columns of your teams are listed in groups. The columns of other teams are hidden;
  tick **Show other teams' fields** to list them (the label reads **Show other teams' and personal fields**
  when other people's personal fields exist too). The choice stays on your computer, nothing is deleted
  or unticked, and the export contains the columns you see.
- Choose who you are in **Settings** under **Your name**: pick yourself from the list of known names (team
  members and everyone whose changes the operator has already published; a member's entry shows the team),
  or choose **New name…** and type your name once if you are new. The name is also how others see your
  edits, and it decides which team fields you can change.
- Join a team in **Settings** under **Team**: choose one of the published teams, or **No team**. You are in
  **one team at a time**: choosing another team leaves the current one, and you can switch or leave later.
  Your choice is a change like any other: Settings shows "Pending – applies after sending", the inspector
  marks your team "pending – applies after sending", and the choice is sent with your other changes
  (**Send changes**, ⌘S / Ctrl+S). Until it is sent you can already edit the fields of the team you chose
  (they are marked pending too); once the operator has published the next snapshot, everyone sees you as
  a member. Only teams the operator has created can be chosen; if a team does not exist (any more), the
  change comes back under **Conflicts** and can be discarded. If you are in no team, all team fields are
  read-only for you, you can still change shared fields, and **Add field…** offers only **Shared (all)**.
- There are **no logins**. The check protects against mistakes, not against someone who types another
  member's name. If an edit of a team field still reaches the operator from a non-member (for example from an
  older app version), it appears under **Conflicts** with the reason and can only be discarded.

If your name or team is wrong in the list, pick the right one in Settings; the operator can also correct it.

![Inspector of a member of Team Alpha: "My team: Team Alpha", "My fields" (personal fields), "Shared fields" and the folded "Other team: Team Beta".](images/user-guide/teams-inspector.png)

![The Columns panel with the groups of your team, "My fields" and the option "Show other teams' fields".](images/user-guide/teams-columns.png)

![Settings with the name picker (known names and their teams) and the Team choice.](images/user-guide/teams-settings.png)

### Assigning records to a team
A proposal or a project can be assigned to **one team** (or to none). You see it at a glance: the **Team**
column shows the team as a coloured badge, in Proposals and in Projects. It is on by default; if you
chose your columns before, the column is added once (hide it in **Columns** if you do not want it, it stays
hidden). The badge always shows the team's name; the colour only helps you scan the list.

The rules, which the app checks for you:

- **Anyone who is in a team can assign any record to any team, move it to another team or release it.** The
  target team does not have to be your own (since 2026-12-12). You need to be in a team (Settings, see
  above); without one the menus are greyed out and say "Join a team in Settings to assign records to it."
- **If two people change the same record at the same time to different teams,** the operator decides which
  change counts; you do not have to do anything.
- **A project takes the team of its linked proposal until it has a team of its own.** This inherited team is
  shown as an **outlined, dashed badge** and the tooltip and the screen reader say "inherited from the linked
  proposal". Choosing a team for the project overrides it; **Release own team** gives it up again and the
  project falls back to the proposal's team.

**One record.** In the inspector, next to the title, the button **Team: …** opens a menu with the teams and
**No team (release)** (for a project **Release own team**). Open it with the mouse, or with Enter / Space / ↓
when the button has focus; ↑ ↓ move, Enter chooses, Esc closes the menu only. Choices you may not make stay in
the list; without a team of your own they are greyed out, with the reason below them.

**Several records.** Tick the rows (Space, Shift+arrows, Ctrl/⌘+click, or Ctrl/⌘+A for the whole filter), then
right-click and choose **Assign … rows to a team…** (or **Edit > Assign to Team…** in the menu bar). The
sheet shows how many records will be assigned, how many already are, and **which records cannot be changed
and why**. The assignment is partial: if you are in no team nothing can be changed and every record is
listed with the reason; otherwise all records are queued, except the ones that already are so. After it,
the sheet shows what the app queued and what it refused.

**Send, as everything else.** An assignment is a change like any other: the cell is marked as an unsent
change (clock icon) until you press **Send changes** (⌘S / Ctrl+S), and it is published with the operator's
next snapshot. Until then a record you just claimed still counts as "no team" in the filters and in the
sidebar views (they use the published team); the table cell and the inspector already show your choice.
Assignments by others that are not published yet show the "sent by …, not yet published" marker, as for
other values. If someone else assigned the same record at the same time, the operator decides; this is
not a conflict you have to resolve, and a refused assignment appears under **Conflicts**.

**Sidebar views.** Under the collections, **My team** and **Unassigned** filter the list on screen
(Proposals or Projects; from Matches or Conflicts they open the list you had open last). Click again to
switch the view off. **My team** needs a team: until you have joined one it is greyed out and says so. A
team you have only just joined (not yet sent) counts. The views are ordinary filters on the **Team**
column: they appear in the filter summary, can be combined with other filters and saved under **Saved
filters**, and the export contains the **Team** column (the team key; the team name is in the hidden column
**Team name**).

![The Team column with coloured badges, and the "Team: …" menu in the inspector: any team can be chosen.](images/user-guide/team-picker.png)

![The sheet "Assign 10 records to a team": how many records change and how many already are so.](images/user-guide/team-bulk.png)

### Personal fields
Every user can create **personal fields**, also users who are in no team. Only the creator can change the
values and the definition of a personal field; for everybody else it is read-only. Create one in **Add
field…** by ticking **Personal (only me)**; this replaces the team choice (a field is shared, a team's or
personal, never two of these).

- In the inspector your own personal fields are listed under **My fields**, right after **My team: …**.
  Other people's personal fields are folded, one section for each person ("Personal: <name> · read-only"),
  and show the note "Only <name> can change this field."
- In **Columns** and in the filters your own personal fields are grouped as **My fields**. Other people's
  are hidden until you tick **Show other teams' and personal fields**; then they appear per person, read-only.
  The choice stays on your computer; nothing is deleted or unticked.
- Field keys are shared by all fields. If the key you chose is already used by someone's personal field
  (which you may not see), the sheet says so; pick a different name.
- If a change to somebody else's personal field still reaches the operator (for example from an older app
  version), it appears under **Conflicts** with the reason and can only be discarded.

**Personal fields are not private.** They keep other people's edits away from your field, nothing more:
everyone who can open the snapshot can read the values, they are part of every export that includes the
column, and the creator's name is the name you typed in Settings (there are no logins). Do not put anything
in a personal field that must stay secret.


## 7. Conflicts

A conflict happens when you changed something that someone else changed first (for example, you and a
colleague both edited the same field from the same snapshot). The operator then cannot apply your
change. **Nothing is lost.**

If your change and someone else's differ, it is **not** a conflict for you: the operator decides which
value stays. Your change stays in the list as **sent**, with an hourglass icon, and the app says
"Waiting for the operator – your value clashed with {name}'s change" (inspector, table tooltip, **Unsent
changes** sheet, status bar "N of your changes clashed and waits for the operator"). In **Conflicts** these
changes are listed in a separate, read-only group **Waiting for the operator**: there is nothing to press, and
they are not counted next to **Conflicts**. Once the operator has decided and the next snapshot is loaded, the
status bar says "The operator decided on N of your changes"; open it to read the outcome ("The operator kept
your value", "kept the other value" or "set {value} instead") once, then choose **Got it** (closing the sheet
does the same). The cell then simply shows the value that is published. Everything else on this page is about
changes the operator could not apply at all.

The sidebar shows the number next to **Conflicts**, and the status bar says "N not applied".

1. Open **Conflicts** (**⌘4** / **Ctrl+4**).
2. Each entry shows **Why** it was not applied. For a field you see three values: **Base** (what you saw),
   **Yours** and **Current**.
3. Choose:
   - **Re-apply on current**: your value is put on top of the current one. Use this if you still want it.
   - **Discard my change**: drop yours and keep the current value.
   **Re-apply on current** queues a new change ("Queued again on the current value. Send changes to apply
   it."), so the status bar shows it as unsent. If the current value already is what you wanted, the app
   says so and nothing is queued.
4. Send the new change with **Send changes** (**⌘S** / **Ctrl+S**).

If only **Discard my change** is offered (for example a change to a team field you may not edit), discard it
and decide again on the current state if needed.

![The Conflicts view: one change with the reason and the values Base, Yours and Current, and the buttons Re-apply on current and Discard my change.](images/user-guide/conflicts.png)

## 8. Enter PIs

The **PI** (principal investigator) is the most important field you can fill in. The app uses it to
recognise the **same proposal entered twice**, and **resubmissions** of the same idea in another
call. Without a PI it cannot suggest those matches.

### One proposal
1. Select a row and open the inspector.
2. Type the name in **PI**. Names already used are suggested; pick one to avoid spelling variants.
3. Send.

### Many proposals at once
1. Click **PI missing** in the toolbar to list proposals without a PI.
2. Tick the rows (**Space**, **⌘/Ctrl-click**, **Shift-click**, or **⌘A** / **Ctrl+A** for all).
3. Click **Set PI…** in the bar above the table (or **⌘⇧P** / **Ctrl+Shift+P**).
4. Enter the name and click **Set PI**. Rows that already have exactly this PI are skipped.
   Leave the field empty and click **Clear PI** to remove the PI from the selected rows.
5. Send.

![The Set PI sheet for three selected rows.](images/user-guide/set-pi.png)

## 9. Review match suggestions

Open **Match suggestions** (**⌘3** / **Ctrl+3**). The app lists pairs of records that may belong
together, grouped by type:

| Type | What it means | Effect of accepting |
|---|---|---|
| **Same proposal** | probably one proposal that appears twice | Merge into one record |
| **Duplicate** | the same proposal entered twice | Merge into one record |
| **Resubmission** | the same idea submitted again | Link as resubmission (both stay) |
| **Proposal and project** | a proposal and the project that came from it | Link proposal and project |

Each suggestion shows both records side by side and **why it was suggested**.

- **Accept: …**: confirms the suggestion. For a merge, a confirmation asks "Accept this merge?";
  click **Accept and merge**.
- **Reject**: the pair is not suggested again.
- **Skip**: decide later; nothing is sent. **Show N skipped** brings them back.
- **Show proposals without a PI**: a shortcut to fill in missing PIs first, which gives better suggestions.

Your decision is queued like any other change. Send it, and it takes effect after the operator's next run.
A queued decision can still be changed until you send it.

**Overlap warning.** If other suggestions involve one of the same records, the app warns "N other
open suggestions involve one of these records". When the merge is applied, those suggestions disappear.
If you queued two accepts that touch the same record, only one can be applied; the later one ends up in **Conflicts**.

### Match with… (your own link)
If you know that two records belong together but the app did not suggest it:

1. Select one row and choose **Match with…** (right-click, or **⌘⇧M** / **Ctrl+Shift+M**).
2. Choose what the two records are to each other, search for the other record, add an optional note.
3. Click **Queue: …** and send.

### Undo a merge
At the bottom of Match suggestions, **Merge history** lists merges. Click **Undo merge…**, then
**Request undo**. The record comes back after the operator's next run, and the pair is not suggested again.
To link them again later, use **Match with…**.

![Match suggestions: a pair side by side with the reasons, the note that accepting supersedes two other suggestions, and the buttons Accept, Reject and Skip.](images/user-guide/match-review.png)

## 10. Language and settings

Open **Settings…** with **⌘,** / **Ctrl+,**. On macOS it is in the **EU Data Explorer** menu, on Windows
in the **File** menu.

Settings is a small window of its own. Its sections:

- **General › Language**: **System default** (the default) uses your computer's language if it is
  Deutsch, Français or Español, and English otherwise. You can also choose **English**, **Deutsch**,
  **Français** or **Español**. The change applies to all windows and the menus at once, and to the column
  headings of Excel and CSV exports. Data from the portal, your own entries and some technical messages
  (for example the reason text in **Conflicts**) are not translated.
- **Shared folder** and **Your name**: see [3](#3-first-start). With teams, **Your name** is a list of
  the known names (plus **New name…**) and **Team** lets you join or leave a team; see [Teams](#teams).
- **CSV export**: see [5](#5-export).
- **Snapshot**: **Reload snapshot**, and details of the data you are looking at.
- **Update**: **Check for update**, **Install update** and **Check for updates automatically**; see
  [2](#updates).
- **Advanced**: a test file for the operator's installation check. You normally never need it.

## 11. Troubleshooting

**"shared folder not found" or "this folder does not exist."**
The path saved in the app is no longer valid, or OneDrive is not synced. Check that the folder is
visible on your computer and set to "Always keep on this device", then open **Settings…** › **Choose
folder…** and pick it again. "no EU-Data-Explorer folder here" means you chose the wrong level: choose the
folder that contains `EU-Data-Explorer`. "EU-Data-Explorer exists but has no manifest yet" means the operator
has not published a first snapshot.

**"This snapshot needs app version … or newer … please update the app."**
The operator published data in a newer format than your app can read. Update the app
([2](#updates)). Until then you keep seeing your last good copy. If there is no update offered
yet, wait a day or ask the operator.

**The update cannot replace the app ("Move EU Data Explorer to Applications first").** (macOS)
The app is running from the disk image, a download folder or a location you cannot write to. Drag
**EU Data Explorer** to `~/Applications`, start it from there once, then update again. Very old
installations (0.0.2 and 0.0.3) have to be updated by hand once, with the new `.dmg`.

**No update notice appears.**
Check that **Check for updates automatically** under **Update** in Settings is ticked, or click **Check for
update**. The app checks at start and once a day, and stays silent if it cannot reach GitHub or the shared folder.
If the notice was dismissed with **Later**, it comes back with the next version or the next start.

**The inspector covers the table.**
The window is narrower than about 1100 px, so the inspector is a sheet. Close it with **Esc** or **x**, or make
the window wider.

**The Filters, Columns and Export buttons are missing.**
They appear only on **Proposals** and **Projects**. Switch back with **⌘1** / **Ctrl+1**.

**⌘A / Ctrl+A does not select all rows.**
Click once into the table first: with the focus in a text field the shortcut selects the text.

**"No rows match the filter."**
Click **Clear filters**, or check the search box and the **PI missing** toggle.

**The language is wrong.**
Open **Settings…** › **General** › **Language** and choose it. **System default** follows the computer's
language and shows English if that is not Deutsch, Français or Español.

**I cannot change a field ("Only members of … can change this field").**
It belongs to a team you are not in. Check **Your name** and **Team** in Settings (join the team there), or ask the operator.

**My change is not visible yet.**
Sent changes appear for everyone only after the operator's next run (usually weekly). Until then
the field says "Sent, waiting for the operator". After the run, **Reload Snapshot**. If a change is still "Unsent",
press **⌘S** / **Ctrl+S**.

**A change says "Not applied".**
See [Conflicts](#7-conflicts).

**The lists are empty or the status bar says "No snapshot loaded".**
Click **Try again** or **Reload Snapshot**. If it keeps failing, check the folder as above.

**Windows blocks the installer with no "Run anyway".**
Use a managed university device, or ask the operator.

If an error message appears that is not covered here, note the exact text and send it to the operator.

## 12. Keyboard shortcuts

| Action | macOS | Windows |
|---|---|---|
| Find | ⌘F | Ctrl+F |
| Export | ⌘E | Ctrl+E |
| Settings | ⌘, | Ctrl+, |
| Reload snapshot | ⌘R | Ctrl+R |
| Filters | ⌘⇧F | Ctrl+Shift+F |
| Columns | ⌘⇧C | Ctrl+Shift+C |
| Proposals / Projects | ⌘1 / ⌘2 | Ctrl+1 / Ctrl+2 |
| Match suggestions / Conflicts | ⌘3 / ⌘4 | Ctrl+3 / Ctrl+4 |
| Show or hide inspector | ⌘⌥I | Ctrl+Alt+I |
| Send changes | ⌘S | Ctrl+S |
| Add field | ⌘⇧N | Ctrl+Shift+N |
| Set PI | ⌘⇧P | Ctrl+Shift+P |
| Match with… | ⌘⇧M | Ctrl+Shift+M |
| Assign to team… (rows ticked) | menu **Edit** or right-click | menu **Edit** or right-click |
| Edit selected row | Enter or F2 | Enter or F2 |
| Tick row | Space | Space |
| Select all rows (table has focus) | ⌘A | Ctrl+A |
| Clear selection, close a sheet or the inspector sheet | Esc | Esc |
| Row actions (context menu) | Shift+F10 or right-click | Shift+F10 or right-click |
| Move in the table | Arrow keys, Page Up/Down, Home, End | Arrow keys, Page Up/Down, Home, End |
| Move between cells of the row | Left / Right | Left / Right |
| Copy the focused cell, or the row | ⌘C | Ctrl+C |
| Resize a column (edge of a heading focused) | Left / Right, Shift for bigger steps, Enter fit, Home reset | the same |
| Move a column (heading focused) | ⌥← / ⌥→ | Alt+Left / Alt+Right |
| Resize the inspector (its left edge focused) | Left / Right, Shift for bigger steps, Home reset | the same |
| Next / previous pane (sidebar, table, inspector) | F6 / Shift+F6 | F6 / Shift+F6 |

The commands without a shortcut (**Unsent changes…**, **Edit Value**, **PI missing**) are in the menus:
**File** (Send Changes, Unsent Changes…, Add Field…, Export…), **Edit** (Select All, Find, Edit Value, Set PI…,
Assign to Team…, Match with…) and **View** (collections, Filters, PI Missing, Columns, Inspector, Reload Snapshot). On macOS
**Settings…** is in the **EU Data Explorer** menu, on Windows in **File**.
