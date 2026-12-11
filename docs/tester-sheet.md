# EU Data Explorer – tester sheet (version 0.0.6)

Thank you for testing. This page is all you need to get started. Details are in the user guide
(`docs/user-guide.md`).

## 1. Install (about 5 minutes, no admin rights needed)

Download from the **Releases** page (link in the invitation e-mail): use the newest version.

**Windows** – `EU-Data-Explorer_0.0.6_x64-setup.exe`
1. Double-click the file. If Windows shows "Windows protected your PC", click **More info**
   ("Weitere Informationen"), then **Run anyway** ("Trotzdem ausführen").
2. The setup installs for your account only. If there is no **Run anyway** button, your device
   blocks unsigned apps: tell us (see section 4).

**macOS** – `EU-Data-Explorer_0.0.6_universal.dmg`
1. Open the `.dmg` and drag **EU Data Explorer** into your **Applications** folder. Do not start it
   from the disk image or from Downloads (updates would fail).
2. Start it. macOS refuses the first time. Open **System Settings › Privacy & Security**, scroll down
   and click **Open Anyway** next to "EU Data Explorer"; confirm with password or Touch ID.
3. Start it again. From now on it opens normally.

**Updates** install themselves: when a notice says "Update available", click **Install…**. The app
replaces itself and restarts.

## 2. First start

1. Make sure the shared OneDrive folder (shared with you by the project) is on your computer and set to
   **Always keep on this device** (right-click the folder in File Explorer / Control-click in Finder).
2. In the app, click **Open Settings…** (later: **⌘,** / **Ctrl+,**).
3. **Shared folder › Choose folder…**: pick the folder that **contains** `EU-Data-Explorer` (not the
   folder itself). The app confirms "EU-Data-Explorer found with a manifest."
4. **Your name**: pick your name from the list (it shows your team). If it is not listed, type it
   under **Other…** exactly as given in the invitation e-mail. Use the same name every time – it
   decides which team and personal fields you can change.
5. Close Settings. The lists fill.

## 3. What to try

Please try what you would do in your daily work, and in particular:

- **Find:** search, filters (also ranges for amounts and dates), sort, show/hide columns, drag a column
  header to reorder, drag a column edge to resize, drag the inspector's left edge.
- **Copy:** select a cell and press **⌘C** / **Ctrl+C**; right-click a cell › **Filter by this value**.
- **Export** the current list to Excel and CSV and open both.
- **Edit** a field in the inspector (right-hand panel), then **Send** (**⌘S** / **Ctrl+S**).
  Your change reaches everyone with the operator's next update run (usually within a week);
  until then it shows as pending.
- **PI:** enter the PI for a few proposals; later, look at **Match suggestions** and
  accept or reject one you know.
- **Language:** Settings › General › Language (English, Deutsch, Français, Español).

Nothing you do can damage the data: the app writes only to your own `inbox` folder, and every change
is checked before it is applied. If two people change the same value differently, the operator
decides.

## 4. Feedback

Send feedback to the contact in the invitation e-mail. For each point, please give:

1. **What you did** (steps), **what you expected**, **what happened**.
2. A **screenshot** if it is about the screen. Send screenshots **by e-mail only** – never post them
   on GitHub or other public sites, because they show project data.
3. Your **system** (Windows 11 / macOS version) and the **app version** (shown in the status bar at the bottom of the window).
4. How important it is to you: *blocks my work* / *annoying* / *idea*.

Also welcome: texts that are unclear or badly translated, and anything you looked for and did not find.
