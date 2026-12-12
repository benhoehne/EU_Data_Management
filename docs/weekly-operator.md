# Weekly run: one script, one page

For the operator. Run the script **at least once a week**, and **once before and once after a
submission deadline** (so that everybody sees the latest edits and portal data). Details of every
command are in [`operator-runbook.md`](operator-runbook.md); this page is the short version.

## What the script does

It runs these steps and **stops at the first problem** with one line saying what the error code
means. Everything it prints is also saved to `sync/runtime/reports/weekly-<date-time>.log`.

1. (only with `--pull`) fetch the newest software (`git pull`). Refuses if you changed files.
2. `doctor`: is the configuration fine and the database up to date? If the database is **behind the
   software** it shows "old version -> new version" and **asks** "Apply database update now? [y/N]".
   Default is no. Before updating it saves a copy of the database in `sync/runtime/backup/`.
3. `status`: shows the overview.
4. `cycle --fetch --auto`: a browser opens. **Log in to EU Login, then press Enter in the terminal
   window.** The tool then downloads the portal data, takes in everybody's edits and publishes.
5. Lists **held conflicts** (two people changed the same value). It never decides them for you.
6. `identity-report` (counts only, needed for decision D1); the result is appended to
   `sync/runtime/reports/identity-report-<date>.txt`.
7. Prints a summary: published number (seq), result of taking in edits, held conflicts, log file.

## How to run it

**Mac** (Terminal, from anywhere):

```
sync/scripts/weekly.sh            # normal weekly run
sync/scripts/weekly.sh --pull     # first get the newest software
sync/scripts/weekly.sh --no-fetch # no browser: only take in edits and publish
sync/scripts/weekly.sh --yes      # answer "yes" to a database update in advance
```

**Windows** (PowerShell, no admin rights needed; the option applies to this one run only):

```
powershell -ExecutionPolicy Bypass -File sync\scripts\weekly.ps1
powershell -ExecutionPolicy Bypass -File sync\scripts\weekly.ps1 -Pull
powershell -ExecutionPolicy Bypass -File sync\scripts\weekly.ps1 -NoFetch -Yes
```

Both use the environment in `.venv` and your own `sync/runtime/config.toml` (or `sync/config.toml`).
`--config <file>` (`-Config <file>` on Windows) uses another config file. Do not run two machines
at the same time: only one machine is the operator (see "Hand over" in the runbook).

## If it stops

| What you see | What it means | What to do |
|---|---|---|
| **Apply database update now? [y/N]** | The software is newer than your database (usually after `--pull`). | Answer `y`. A backup is made first. Afterwards, **only if the release notes say so**, run `portal-sync db rebuild-partners` once. If you answer `n` nothing changes and the script ends (code 66). |
| code **35** stale master | The shared folder is **ahead** of this machine: someone else published. | Do not run a cycle here. Get a fresh copy of the master from the machine that published last (runbook, "Hand over") or ask the owner. |
| code **36** handed over | This master was handed over to the other machine. | Run the script on the other machine. Nothing was changed here. |
| code **33** lock | Another run is active (or a window is still open). | Finish or close the other run, then run again. If none is running, tell the developer. |
| code **10 / 11** login | EU Login did not complete or access was denied. | Run again and finish the login in the browser, then press Enter. Note: edits from the inbox were still published; only the portal data is missing. |
| code **20-23** fetch | The portal export changed, was incomplete or unavailable. | Run again later. If it repeats, tell the developer (the portal may have changed). Inbox edits were still published. |
| code **30** shared folder | The shared folder is not reachable or OneDrive has not finished syncing. | Wait for OneDrive, run again. If it persists, someone changed files in the folder: tell the developer. |
| code **31 / 32** guard / publish | A safety check failed; nothing (31) or nothing valid (32) was published. | Do not retry in a loop. Send the log file to the developer. |
| code **2** | Configuration or database problem. | Read the line above the "STOPPED". Typical: config missing, database behind (the script asks), a database from a newer software (update the software with `--pull`). |
| code **64 / 65 / 66** | Script's own: wrong option / local problem (no `.venv`, no config, changed files with `--pull`, backup failed) / you answered no. | Read the message. |

Anything not in the table: send the log file `sync/runtime/reports/weekly-....log` to the developer.

## After an update that brings a database change

1. `sync/scripts/weekly.sh --pull` (the script asks before changing the database).
2. Answer `y`. The script backs up, runs `portal-sync db upgrade` and checks again.
3. If the release notes say "rebuild partners": `portal-sync db rebuild-partners` once, then run the
   weekly script again.

## Held conflicts

When the summary says "N held conflicts", two people changed the same value and the later change
waits for you. Look at them:

```
portal-sync conflicts list
```

Decide each one by its number (`#3` in the list):

```
portal-sync conflicts resolve 3 --keep held      # use the new (held) value
portal-sync conflicts resolve 3 --keep current   # keep the value that is in the master now
portal-sync conflicts resolve 3 --value "text"   # write another value
portal-sync conflicts resolve 3 --clear          # write an empty value
```

Then run the script again (or `portal-sync cycle`) so that the decisions are published. Nothing is
ever deleted; tell the people involved if the result is not what they expected.
