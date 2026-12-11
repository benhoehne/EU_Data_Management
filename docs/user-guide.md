# EU Data Explorer – user guide

For research-funding staff who use the EU Data Explorer app. No technical knowledge is needed.

Labels are written as they appear in the app (English). Shortcuts are given as **⌘** (macOS) / **Ctrl** (Windows).
Labels may change while the translations are added.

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

<!-- screenshot: main window with sidebar, table and inspector -->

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

<!-- screenshot: SmartScreen "More info" and "Run anyway" -->

If there is no "Run anyway" button, the device blocks unsigned apps. Use a university-managed
device or ask the operator.

### macOS

1. Open the downloaded `.dmg` file.
2. Drag **EU Data Explorer** into your own **Applications** folder (`~/Applications`). Putting it in
   the main `/Applications` folder also works, but automatic updates then need the folder to be
   writable by you (see [11](#11-troubleshooting)).
3. Start the app from there. macOS says it cannot verify the app, and the app does not open.
4. Open **System Settings › Privacy & Security**, scroll down to the message about
   "EU Data Explorer" and click **Open Anyway**. Confirm with your password or Touch ID.
5. Start the app again. From now on it opens normally.

<!-- screenshot: Privacy & Security "Open Anyway" -->

Do not run the app straight from the disk image; copy it first.

### Updates

When a new version is available, the status bar shows "Update … available (Settings)".

1. Open **Settings…** (**⌘,** / **Ctrl+,**).
2. Under **Update**, click **Check for update**, then **Install update**.
3. The app closes, updates itself and starts again.

Updates installed this way show **no further warnings**: the first-start confirmation above is a
one-time step. (On Windows, a manual download of a new setup file would show the blue warning again.)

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

- Windows: right-click the shared folder <!-- verify label: OneDrive wording --> › **Always keep on this device**.
- macOS: Control-click the folder in Finder › **Always Keep on This Device** (or **Download Now**).

<!-- screenshot: OneDrive "Always keep on this device" -->
<!-- screenshot: first start, Settings, Choose folder -->

The app asks no further questions. Each week, **Reload Snapshot** (**⌘R** / **Ctrl+R**) picks up
the new data; the status bar shows "New snapshot … available" with a **Reload** link when one is there.

## 4. Find and filter

Use the sidebar to switch collections:

| Collection | Shortcut | Shows |
|---|---|---|
| **Proposals** | ⌘1 / Ctrl+1 | all proposals |
| **Projects** | ⌘2 / Ctrl+2 | funded projects |
| **Match suggestions** | ⌘3 / Ctrl+3 | possible duplicates and links to review ([9](#9-review-match-suggestions)) |
| **Conflicts** | ⌘4 / Ctrl+4 | your changes that could not be applied ([7](#7-conflicts)) |

The number next to each name is a count.

### Search
Type in the search box ("Search acronym, title, PI, ID") or press **⌘F** / **Ctrl+F**. The list
narrows while you type.

### Filters
1. Click **Filters** (**⌘⇧F** / **Ctrl+Shift+F**).
2. Open a column in the panel:
   - lists of values: tick one or more values (the number is how many rows have it);
   - text columns: type a word into "contains…";
   - number and date columns: enter **From** and/or **To** to filter a range. Either can stay empty.
3. Active filters appear as chips above the table. Click the **x** on a chip to remove one, or
   **Clear all** in the panel.

The line above the table shows "N of M rows". **PI missing** in the toolbar shows only rows without a PI.

<!-- screenshot: filters panel with a range filter -->

### Columns and sorting
- **Columns** (**⌘⇧C** / **Ctrl+Shift+C**): tick the columns you want to see. At least one stays on.
- Click a column heading to sort; click again to reverse.
- Fields of other teams are listed only after **Show other teams' fields** is ticked; see [Teams](#teams).

### Inspector
Click a row to see everything about it in the inspector on the right (hide or show it with
**⌘⌥I** / **Ctrl+Alt+I**). It shows the portal **Details**, your **User fields**, **Partners**,
**Linked records** (click a name to jump to it), **Version history** and **Acronym history**.

### Selecting rows
- Arrow keys, Page Up/Down, Home and End move through the list.
- **Space** ticks a row; **⌘/Ctrl-click** adds a row; **Shift-click** selects a range;
  **⌘A** / **Ctrl+A** selects all rows of the current filter. **Esc** clears the selection.
- Right-click a row (or press Shift+F10) for **Edit…**, **Set PI…**, **Match with…**, **Copy ID**,
  **Copy row**, **Show inspector**.

## 5. Export

1. Set the filters, columns and sorting you want.
2. Click **Export** (**⌘E** / **Ctrl+E**).
3. Choose the format:
   - **Excel workbook (.xlsx)**: real numbers and dates; the filter is documented on a second sheet.
   - **CSV (.csv)**: plain text. The filter is written to a companion `.txt` file.
4. Click **Export…**, choose where to save.

The export contains **all rows of the filter** (not only those on screen) and the columns that are visible.

**CSV separators:** open **Settings…** › **CSV export** and set **Field separator** (Semicolon,
Comma, Tab or Bar) and **Decimal separator** (Comma or Point). The default (semicolon and decimal comma) suits a German
Excel. If your Excel puts everything into one column or shows numbers as text, change these two
settings. Excel (.xlsx) files are not affected.

Export is switched off while **PI missing** is on (it would export all rows); turn it off first.

<!-- screenshot: export sheet -->

## 6. Edit

### What you can edit
Portal data (title, budget, dates from the portal) cannot be changed. You edit **User fields**.

1. Click a row, or select it and press **Enter** or **F2**.
2. In the inspector under **User fields**, change a field:
   - **dropdown**: pick a value, or "(blank)" to clear it. The **+** button adds a new value ([below](#add-a-dropdown-value));
   - **text**: type; the change is taken when you leave the field or press Enter;
   - **number**: type a number (decimal comma or point both work) <!-- verify label: number input rules -->;
   - **date**: type a date;
   - **yes / no**: tick the box; **Clear** resets it to "Not set";
   - **person**: type a name; earlier names are suggested.
3. If the entry is not valid, a message appears below the field; fix it and try again.

### Unsent changes and Send
A change is first only **local**. A marker "Unsent" appears at the field and in the table cell, and
the status bar reads "N unsent".

- **Send changes** (**⌘S** / **Ctrl+S**) in the toolbar sends all of them at once. This writes one
  file into your own folder in the shared folder.
- **Unsent changes…** (File menu, or click the status bar entry) lists everything. **Discard**
  removes a change you do not want to send.

After sending, the field says "Sent, waiting for the operator". The change becomes visible for
everyone, including you, **after the operator's next run** and your next **Reload Snapshot**. Nothing is lost if you
close the app before sending: unsent changes are still there next time.

### Working offline
You can edit without a connection. Changes stay unsent. Press **Send** when the shared folder is
available again (connected and synced by OneDrive). The data you see is the last good local copy; the status bar says
"Warning: last good local copy" if the folder could not be read.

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
   exactly one team it is preselected; otherwise the field is shared. See [Teams](#teams).
5. Tick **Proposals** and/or **Projects**, then **Add field**.
6. Send your changes. The field is active for everybody after the operator's next run.

Fields cannot be deleted in the app. Ask the operator to archive one.

### Add a dropdown value
1. Click the **+** next to the dropdown.
2. Enter the new value(s), one per line, and click **Add choice**.
3. Send. Everyone sees the new value after the operator's next run. Values cannot be renamed or removed.

### Teams
Teams organise the fields. The operator keeps the list of teams and their members; the app shows it from
the snapshot. A field belongs either to **one team** or to nobody in particular (a **shared** field such
as PI, which everyone can change).

- In the inspector, **My team: …** comes first (one section for each team you are in), then **Shared
  fields**, then **Other team: …**. The sections of other teams are folded; open one to read it. Their
  fields are shown as plain text with the note "Only members of <team> can change this field."
- In **Columns**, the columns of your teams are listed in groups. The columns of other teams are hidden;
  tick **Show other teams' fields** to list them. The choice stays on your computer, nothing is deleted
  or unticked, and the export contains the columns you see.
- Choose who you are in **Settings** under **Your name**: pick yourself from the member list, or
  **Other…** to type a name if you are in no team. The name is also how others see your edits.
- There are **no logins**. The check protects against mistakes, not against someone who types another
  member's name. If an edit of a team field still reaches the operator from a non-member (for example from an
  older app version), it appears under **Conflicts** with the reason and can only be discarded.

If you are missing from your team's member list, ask the operator.

<!-- screenshot: inspector with user fields -->

## 7. Conflicts

A conflict happens when you changed something that someone else changed first (for example, you and a
colleague both edited the same field from the same snapshot). The operator then cannot apply your
change. **Nothing is lost.**

The sidebar shows the number next to **Conflicts**, and the status bar says "N not applied".

1. Open **Conflicts** (**⌘4** / **Ctrl+4**).
2. Each entry shows **Why** it was not applied. For a field you see three values: **Base** (what you saw),
   **Yours** and **Current**.
3. Choose:
   - **Re-apply on current**: your value is put on top of the current one. Use this if you still want it.
   - **Discard my change**: drop yours and keep the current value.
4. If the status bar then shows unsent changes, send them. <!-- verify: does Re-apply queue a new unsent change? -->

If only **Discard my change** is offered, discard it and decide again on the current state if needed.

<!-- screenshot: conflicts view -->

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

<!-- screenshot: Set PI sheet for several rows -->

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

<!-- screenshot: match suggestion with overlap warning -->

## 10. Language and settings

Open **Settings…** with **⌘,** / **Ctrl+,**. On macOS it is in the **EU Data Explorer** menu, on Windows
in the **File** menu.

- **Shared folder** and **Your name**: see [3](#3-first-start). With teams, **Your name** is a list of
  the published members (plus **Other…**) and shows your team(s); see [Teams](#teams).
- **CSV export**: see [5](#5-export).
- **Snapshot**: **Reload snapshot**, and details of the data you are looking at.
- **Update**: see [2](#updates).
- **Language** <!-- verify label -->: English is the default. You can switch to Deutsch, Français or
  Español <!-- verify label -->. The app translates its menus, buttons and messages; data from the
  portal and your own entries are not translated. Some parts may still appear in English while the
  translations are being completed.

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
**EU Data Explorer** to `~/Applications`, start it from there once, then update again.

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
| Edit selected row | Enter or F2 | Enter or F2 |
| Tick row / select all | Space / ⌘A | Space / Ctrl+A |
