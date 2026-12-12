# Operator runbook (EU Data Sync, plan A6/A8)

For the person who runs `portal-sync`. Everything is started by hand (D9); nothing is scheduled.
Commands run from `sync/` (or anywhere, if `portal-sync` is on the path). Local data lives in the
git-ignored `sync/runtime/`. No real path, key or record ever goes into Git.

For the end users of the app (install, first start, editing, PIs, matches), point them to
[`docs/user-guide.md`](user-guide.md). Edits they send reach everyone only after your next run.

**Weekly routine:** `sync/scripts/weekly.sh` (Windows: `weekly.ps1`) runs doctor, a confirmed
`db upgrade` if needed, `cycle --fetch --auto`, the held-conflict list and the identity report in one
go. One-page guide: [`docs/weekly-operator.md`](weekly-operator.md).

## Command overview

Run `portal-sync <command> --help` for every option. `--config/-c <file>` exists on every command
(default: `sync/runtime/config.toml`, then `sync/config.toml`).

| Command | Use | Writes to |
|---|---|---|
| `doctor` | Print the config, check that the database opens read-only and its schema is current, list optional dependencies. Exit 2 if the database is missing, unreadable or behind (it says what to do). Run it first when something is odd | nothing |
| `db upgrade` | Create or upgrade the master's schema (run after every `git pull` that brings a migration); prints `upgraded schema from X to Y` or `schema already current (Y)`. This is the only place (besides `handover import` and `recover`, see below) where a schema is migrated | master |
| `db backup <file>` / `backup <file>` | Online backup of the master (same thing) | the file |
| `db restore <file>` | Copy a backup over the configured master path. Refuses a handed-over master (36) and a damaged or missing file (integrity check, master untouched); the replaced master is kept as `<name>.before-restore-<time>` next to it. Does not migrate: if the backup is older, run `db upgrade` | master |
| `db rebuild-partners` | (guards 36, 2, 35) Re-derive partner rows from retained raw payloads (needs `retain_raw_exports = true` at import time) | master |
| `auth login` | Open the persistent browser profile to log in to EU Login (once per machine) | browser profile |
| `auth discover` | Developer tool: record portal clicks to build UI automation; not part of the routine | `runtime/discovery/` |
| `fetch [--entity proposals\|projects\|all] [--dry-run] [--auto]` | (guards 36, 2, 35, checked before the browser opens) Capture the portal export(s) in a browser and import them into the master **without publishing**. `--auto` drives *Download > Download Json* after you log in (falls back to manual). The weekly routine uses `cycle --fetch` instead | master |
| `import-json --entity proposals\|projects --file <json> [--dry-run]` | (guards 36, 2, 35) Import an offline portal export file | master |
| `cycle [--fetch [--auto]] [--dry-run] [--until <phase>]` | The weekly run: preflight, ingest inbox, optional fetch (`--auto` as for `fetch`: the tool clicks the exports after you log in, falls back to manual), matching, build, guards, publish, tidy | master, shared folder, `runtime/` |
| `publish [--dry-run]` | Short form: preflight, build, guards, publish; no inbox, no fetch | master log, shared folder |
| `status` | Read-only overview: operator role, last fetch/publish, inbox, conflicts, suggestions, PI coverage | nothing |
| `conflicts list [--all]` / `conflicts resolve <id> --keep current\|held \| --value <v> \| --clear [--dry-run]` | Value clashes held for you (section below). `list` runs guards 36, 2 and opens the master read-only; `resolve` runs 36, 2, 35, takes the cycle lock and writes in one transaction | master |
| `fields apply <file> [--dry-run]` | Predefine fields and dropdown values (section below) | master |
| `teams apply <file> [--dry-run] [--remove-missing] [--move-fields]` | Teams, members, field assignments (section below) | master |
| `teams assign <proposal\|project> <record> <team> \| --none [--dry-run]` | Assign a record to a team or release it (section below). Runs guards 36, 2, 35, takes the cycle lock | master |
| `matches list\|show\|accept\|reject\|undo\|merges\|generate` | `accept`/`reject`/`undo`/`generate` run guards 36, 2, 35; `list`/`show`/`merges` run 36, 2 and open the master read-only. Operator-side match decisions (`accept`/`reject`/`undo` take `--by`, default `operator`). `generate` creates automatic number links and refreshes suggestions; it merges nothing. Nothing merges without `accept` | master |
| `handover export <file>` / `handover import <file> [--replace-local]` | `export` needs a current schema (2, no silent migration); `import` may bring an older file to head and prints `upgraded schema from X to Y`. Move the operator role to the other machine (section below) | master, the file |
| `recover --from-snapshot <file> [--force]` | Rebuild (creates a new database at the current schema and says `upgraded schema from a new database to Y`) a lost master from a published snapshot (section below) | master |
| `release mirror <version> [--from <dir>] [--repo owner/name] [--public-key <file>] [--dry-run]` | Copy a verified GitHub release into the shared folder's `releases/` (section below) | shared folder |
| `identity-report` | Counts-only analysis of proposal identities over retained raw exports (decision D1); exit 3 if none retained | nothing |
| `changes <run_id>` | List the change events of an import run | nothing |
| `export excel <file> [--profile standard] [--mode snapshot\|delta]` | Excel export of the master (guards 36, 2, 35: it records its export state in the master) | the file, master |
| `ui [--port N] [--no-open]` | Local read-only explorer on 127.0.0.1 (needs `pip install -e '.[ui]'`, else exit 2). Opens the master read-only; refuses a handed-over master (36) and a schema that is behind (2), never migrates | nothing |
| `sync lists` | Microsoft Lists sync: scaffold only, not implemented | nothing |

Every command that **writes the master** (`cycle`, `publish`, `fields apply`, `teams apply`,
`fetch`, `import-json`, `export excel`, `db rebuild-partners`, `matches accept|reject|undo|generate`, `conflicts resolve`, `teams assign`,
`handover export`) runs the same guards, in this order, before it touches anything:
handed over (36), schema current (2: `portal-sync db upgrade`), shared folder not ahead of this master
(35). Nothing migrates a database as a side effect. If `[shared]` or the signing key is not
configured, the stale check (35) cannot run: one line `note: stale-master check skipped (...)` goes
to stderr and the command goes on (`cycle` and `publish` need `[shared]` anyway). Read-only commands
(`ui`, `matches list|show|merges`, `conflicts list`) run 36 and 2 and open the database read-only. `db restore` checks
36 and the integrity of the file. The only commands that bring a database to the current schema are
`db upgrade`, `handover import` (the file comes from the other machine, possibly one revision
older) and `recover` (builds a new database from a snapshot); each prints `upgraded schema from X to Y`.

## One-time setup (per machine)

1. `sync/runtime/config.toml`: add the shared folder (see `sync/config.example.toml`):
   ```toml
   [shared]
   root = "<path to the linked OneDrive/Teams folder>"   # D10; the app uses the same root
   subfolder = "EU-Data-Explorer"       # must be exactly this (or omitted), see below
   keep_snapshots = 5                   # newest snapshots kept in snapshots/ (minimum 2)
   signing_key = "runtime/keys/minisign.key"
   changeset_quarantine_hours = 24
   # min_app_version = "0.0.2"          # optional, see "min_app_version" below
   # releases_repo = "<owner>/<name>"   # optional, source of `release mirror`
   # size_tolerance = 0.5               # optional, guard 6 (+-50 %)
   ```
   `subfolder` must be `EU-Data-Explorer`: the app always reads `<root>/EU-Data-Explorer`, so any
   other name would publish where no app looks. The config is rejected otherwise ("`[shared] subfolder
   must be 'EU-Data-Explorer'`", exit 2). Create the folder (or let the first `cycle` do it) inside
   the linked library, and rename an existing folder with a different name.
2. Signing key: `runtime/keys/minisign.key` must exist (unencrypted minisign key, owner-only
   permissions). Never copy it into the shared folder, Git, mail or chat. Back it up offline once;
   losing it means every installed app must be reinstalled (it only trusts this key).
3. `portal-sync db upgrade` once on a new machine and **after every `git pull` that brings a
   migration** (see "Schema behind the code"). `cycle`, `publish`, `fields apply` and `teams apply`
   never migrate on their own. Then `portal-sync doctor` to check.
4. Paths: umlauts, spaces and more than 260 characters are handled (D16). SQLite never opens a file
   in the shared folder: the snapshot is built locally and copied.

## Weekly routine: `portal-sync cycle --fetch`

0. Once after a `git pull`: `portal-sync db upgrade` (a no-op if there is no new migration).
   `portal-sync status` first tells you whether this machine is the active operator.
1. Optional rehearsal: `portal-sync cycle --fetch --dry-run` (browser still opens; nothing is
   written to the master or the shared folder, the guards still run).
2. `portal-sync cycle --fetch`: log in when the browser opens and press the export buttons as in
   `fetch`. Phases: 0 preflight (lock, shared folder reachable, signed manifest equals the last
   publish, backup in `runtime/backup/`), 1 ingest `inbox/**/*.json`, 2 fetch + import, 3 matching
   (refreshes match suggestions; merges nothing), 4 Lists (not enabled), 5 build, 6 guards, 7 publish,
   8 tidy (processed changesets go to `runtime/changesets/`).
3. Read the report (also saved to `runtime/reports/`): new/changed records, ingested changesets,
   conflicts, rejected files, guard results. If the fetch failed, the run still publishes the
   ingested edits and exits with the fetch error code (10, 11, 20-23).
4. `portal-sync status` for the overview. It starts with the operator role: `active`, or
   `HANDED OVER at <time> (by host <name>)` when this master was handed over (writing commands refuse
   here), followed by the last published seq of this master next to the seq of the manifest in the
   shared folder and a one-line verdict (in step / this master is behind / ahead / unverifiable).

   **Run report layout.** The report ends with `exit code: N`. Detail lines (rejected changesets under phase 1, one `guard ...` line per guard
   under phase 6) are indented directly below their phase, for example:

   ```
     phase 5 build      ok       120 records, 14 user values, 90112 bytes
     phase 6 guards     ok       6 guards passed
         guard 4 integrity: ok - integrity ok, user_version matches
         guard 6 size: ok - 90112 bytes vs previous 90000 (allowed 45000..135000)
     phase 7 publish    ok       published seq 4 (explorer-4.sqlite3)
   ```
   A failed guard shows its `FAILED` line under phase 6, which is marked `failed`; the error
  message names the failed guards (see "What the guards stop"). Phase 2 (fetch) failing is shown as
  `warning` and the run goes on with an ingest-only publish. Phase 7 reads `skipped  nothing changed
  since seq N` when neither content nor `min_app_version` changed. `--dry-run` reports `DRY RUN`,
  skips phase 7 and 8 and saves nothing to `runtime/reports/`.

## Ad hoc: `portal-sync cycle`

No fetch, no login. Use it whenever edits or match decisions should reach everyone (for example
after a meeting where PIs were entered). `portal-sync publish` is the short form that only builds
and publishes the current master (no ingest). `--until <phase>` stops after a phase (0-8 or
name); `--dry-run` works on a temporary copy.

If nothing changed since the last publication, nothing is published ("nothing changed").

## `min_app_version` (force an app update)

Every manifest carries `min_app_version`: apps older than this show "Please update" and keep their
cache. It comes from `[shared] min_app_version` (default `0.0.2`, the first release that reads
contract v1 and trusts the production key). Raise it only when a new snapshot needs a newer app (a
contract change). To roll it out: edit the value in `config.toml`, run `portal-sync cycle`; the run
republishes **even if nothing else changed** (the "nothing changed" check also compares
`min_app_version` with the published manifest) and the new seq carries the new value. Lowering it
republishes the same way. Check the result with `portal-sync status` and the app.

**Contract v1.5 (held value clashes).** Recommendation: raise `min_app_version` to the first release
whose app understands `held` (the B10 app release) once the pilot users have updated. Until then an
installed 0.0.6 treats a held edit as cleared and shows the current value, which can look like a silently
lost edit (the author is not told that you decide). Nothing is lost on the data side. The snapshot stays
readable by every app (`schema_version` 1), so the bump is a policy choice, not a technical need.

**Contract v1.6 (self-service team).** No raise of `min_app_version` is needed. An installed app that
predates it never sends `set_team` (nothing happens) and shows a snapshot with self-joined members as the
plain member list; it only cannot offer the team choice, so its users keep being added by you with
`teams apply`. The operator side must be upgraded **before** a new app sends `set_team`: an older ingest
rejects such a changeset (schema), and the author sees it as rejected.

## What the guards stop (phase 6) and what to do

| Guard | Message starts with | Typical cause / action |
|---|---|---|
| 1 user values | `1 user values` | A user value is missing or differs from the previous snapshot without a changeset behind it. Do not publish; restore the master from `runtime/backup/`, investigate |
| 2 field definitions | `2 field definitions` | A definition disappeared (archiving must keep it). Restore backup |
| 3 record counts | `3 record counts` | Shrank below `[import].shrink_ratio`; check the last import (quarantine) |
| 4 integrity | `4 integrity` | `integrity_check` failed or `user_version` is not the contract version |
| 5 whitelist | `5 whitelist` | Raw columns or tables outside the whitelist in the build |
| 6 size | `6 size` | Size changed by more than `size_tolerance` (default +-50 %); if the change is legitimate raise it for one run |

A failed guard publishes nothing and leaves the old manifest in place. Changesets ingested in that
run stay committed in the master; their files stay in `inbox/` until a run succeeds.

## Preflight stops (exit code 30)

The run stops before touching anything when:
- the root is not reachable (library not synced),
- the manifest is missing/unsigned/edited, or its snapshot has not arrived/finished syncing:
  wait for OneDrive and run again; if it persists, someone changed files in the folder,
- `snapshots/` contains a foreign file or a snapshot newer than the manifest: check it, then
  remove it by hand (never edit files in place),
- the manifest differs from the last publish recorded here (someone else published, or this master
  is older than the shared folder) or was not published by this master: see Recovery.

An interrupted publish (power loss, closed laptop) is completed or aborted automatically by the
next `cycle`/`publish`: `publish_log` holds a `pending` row and the preflight finishes the
manifest/signature pair or marks it aborted.

Write order of a publication: snapshot, `manifest.json`, `manifest.json.minisig`. The last two
cannot be switched atomically; for a moment a reader sees the new manifest with the old signature,
fails verification and keeps its cache. That is expected and heals on the next poll.

## Changesets from users

Files arrive in `inbox/<user>/`. Rules (details in `docs/entwicklungsplan_v2.md`, A6):
- same `changeset_id` again (duplicate, OneDrive conflict copy `... -PC-NAME.json`): no-op,
- unparseable file: left for the next run; older than 24 h (`changeset_quarantine_hours`) it is
  moved to `inbox-rejected/` with a `.reason.txt`; a copy is kept in `runtime/changesets/`,
- unknown `format_version`: rejected with "update the app" (recorded, the author sees it),
- conflicts (archived field, invalid value, team/personal guard, same key with another type, undecided
  match ...) are recorded per operation in `applied_changesets.results_json` and shown to the author in
  the app; other operations of the same changeset still apply (status `partial`),
- a value clash (the user edited a value that someone else changed meanwhile, and the values differ) is
  **held for you**, not a conflict for the user: see "Held value clashes" below. Identical values are a
  no-op,
- two users defining the same field key and type become one definition; same key but another type
  is a conflict for the operator: decide which definition stays and tell both users,
- `add_choices` (contract v1.2) appends values to a `choice` field; known values are ignored; it
  conflicts if the field is unknown, archived or not a choice field,
- match operations (`decide_match`, `create_match`, `undo_merge`) are applied by the matching
  module; a changeset with such an operation stays in `inbox/` as "pending" only if that module
  cannot be loaded (not the case in a normal install).

## Held value clashes: `portal-sync conflicts` (contract v1.5)

When two users change the same value (the second one edited an older version) and the values differ,
the ingest changes nothing, records a **hold** and marks the operation `held` (changeset status
`partial`). The author's app shows "waiting for the operator"; everything else in the changeset applies.
`cycle` prints `held: N open (run `portal-sync conflicts list`)` under phase 1 when holds are open, and
`status` shows the same count.

```
portal-sync conflicts list [--all]          # open holds (--all: also resolved ones)
portal-sync conflicts resolve 3 --keep held     # apply the held (second) value
portal-sync conflicts resolve 3 --keep current  # keep what is in the master, drop the held value
portal-sync conflicts resolve 3 --value "text"  # write another value (typed like the field)
portal-sync conflicts resolve 3 --clear         # write an empty value
```

`list` shows, per hold, the held value and author, the value in the master now (and its version, plus the
version at hold time if it moved since) and the changeset it came from. `resolve` takes exactly one of
`--keep`, `--value`, `--clear`; `--dry-run` validates and prints without writing. It writes the chosen
value with a new `value_version` and an `edit_log` row (`op` `resolve_held`, author `operator`), marks the
hold `resolved` and **never deletes** the hold. `updated_by` of the cell is the held author for
`--keep held` (it is their edit) and `operator` for `--value`/`--clear`. Run `cycle` (or `publish`) afterwards:
the author's app then clears its entry and shows the decision. Exit codes: 0 ok; 3 unknown or already
resolved hold, invalid value for the field (nothing written); 33 another run holds the lock; 35 / 36 / 2
guards. A hold on a field that was archived since can only be resolved with `--keep current`.
Tell the people involved when the decision is not the one they expected; nothing notifies them except the
app. Holds are published in the snapshot table `held_operations`.

Users on the old app (0.0.6) see a held edit as cleared (their pending entry disappears and the current
value shows) until you decide; no data is lost. See the `min_app_version` section.

## Predefining fields and dropdown values: `portal-sync fields apply`

Everyone may create fields in the app (plan D13). To predefine fields yourself, or to add dropdown
values later, keep a local definitions file at `sync/runtime/fields.toml` (git-ignored; start from
`sync/fields.example.toml`):

```toml
[[field]]
key = "status"                       # ^[a-z][a-z0-9_]{0,63}$
label = "Status"
type = "choice"                      # text | number | date | bool | choice | user
entity_types = ["proposal", "project"]
choices = ["A", "B"]                 # required for choice, forbidden otherwise
# personal_for = "Person 1"          # optional (contract v1.4): a personal field of this user
```

```
portal-sync fields apply runtime/fields.toml --dry-run   # print the plan, write nothing
portal-sync fields apply runtime/fields.toml             # apply to the master
```

- One output line per field and entity type: `defined`, `choices +N` (plus `label 'old' -> 'new'` if
  the label changed) or `unchanged`. Run `portal-sync cycle` afterwards to publish; users see the
  fields with the next snapshot.
- Idempotent: a missing key is defined (id is a UUIDv5 of `entity_type:key`, the same on every
  machine); an existing key of the same type gets its missing choices appended and its label
  updated. It never removes, renames or archives anything and never touches values.
- A type mismatch, an archived field, a key that is a portal column, or an invalid file is an
  error (one line, exit code 2) and **nothing is written** (all or nothing).
- Same rules as the changeset ingest (`define_field` / `add_choices` share their service code);
  `created_by` is `operator`, rows appear in the edit log. It takes the cycle lock and is refused on
  a handed-over master (exit 36) like `cycle`.
- Dropdown values can also be added by every user in the app (`add_choices`); this command is for the
  values you want in place from the start. Removing or renaming a value is not supported.
- **Personal fields (v1.4):** `personal_for = "<name>"` defines the field as a personal field of that
  user (the name as the user types it in Settings; stored reduced to ASCII like the author name,
  `Person 1` becomes `Person_1`). Only that user can then change its values, add dropdown values or
  archive it; the ingest answers everybody else with a conflict. Not privacy: everybody can read the
  snapshot. The owner of an existing field is never changed by this command; a file that disagrees
  with the stored owner (other name, missing or added `personal_for`) is an error, nothing written.
  `teams apply` refuses to assign a personal field to a team. Users create their own personal fields
  in the app (nothing for you to do; they appear in the snapshot like any field).
- **System fields** (`created_by = 'system'`, e.g. `pi`) are never changed by the file: they are
  reported as `system field, unchanged` (no label, choice or type check). `teams apply` refuses to
  assign one to a team (error, nothing written).
- **Stale master:** `fields apply` and `teams apply` run the same cheap check as `cycle` (this
  master's last published seq against the shared `manifest.json`, the comparison `status` shows)
  and refuse with exit 35 if the shared folder is ahead; it needs the public key from `[shared]`
  to verify the manifest, not a signature. If `[shared]` or the key is not configured, or the folder
  is unreachable, the check is skipped (a note on stderr) and `cycle` still refuses later.

## Teams: `portal-sync teams apply` (contract v1.3, self-service membership v1.6)

**Who does what (since v1.6, plan D18/B11).** The operator **creates teams** and assigns fields to them
(`teams apply`; a file with teams and no `members` is fine). **Users join and leave themselves** in the
app (Settings > Team): a `set_team` operation in their changeset, applied by `cycle` in file order before
the later operations of the same changeset. One team at a time: joining removes the person from any other
team. Every change is written to `edit_log` as `set_member_team` (author, time, from -> to). An unknown
team is a conflict for the author. `teams apply` stays for creating teams, assigning fields and
corrections.

Teams organise fields (plan D18/B9): a field can belong to a team, and only the members of that
team can change it. Fields without a team (for example `pi`) stay open to everybody. **This is a
guard against mistakes, not security**: there are no logins, the app only knows the self-declared
user name, and everybody can read the whole snapshot. Keep a local file at `sync/runtime/teams.toml`
(git-ignored, it holds names; start from `sync/teams.example.toml`):

```toml
[[team]]
key = "team_a"                       # ^[a-z][a-z0-9_]{0,63}$
label = "Team A"
members = ["Person 1", "Person 2"]   # the names as users enter them in Settings
fields = ["status", "notes"]         # existing field keys (both entity types) of this team
```

```
portal-sync teams apply runtime/teams.toml --dry-run   # print the plan, write nothing
portal-sync teams apply runtime/teams.toml             # apply to the master
portal-sync teams apply runtime/teams.toml --remove-missing   # also drop members the file lacks
portal-sync teams apply runtime/teams.toml --move-fields      # allow moving a field between teams
```

- The fields must exist already (`fields apply`, or created in the app); a missing key is an error.
- Idempotent. A team is created (or its label updated), members of the file are added, listed fields
  get `team_key`. One output line per change; `unchanged` lines for what was already as in the file.
- **Nothing is removed silently.** Members that the database has but the file lacks are only
  *reported*; `--remove-missing` removes them. **This is what keeps `teams apply` from undoing
  self-service choices:** a person who joined, switched or left a team in the app (an `edit_log` row
  `set_member_team` by that name) is **not added again** by the file; a line says
  `member '...' not added: they chose their team in the app` . A person who joined a team in the app is
  not in your file, so without `--remove-missing` they stay; with `--remove-missing` **the file wins**: it
  removes members the file lacks *and* adds people who chose themselves (use it only for a deliberate
  clean-up or correction). Everyone else is added as before. The file only adds: a person listed under
  team B who is in team A by the operator's own earlier file is added to B as well (a note line says so);
  their next `set_team` makes it one team again. Names are compared as the app writes them
  (`Person 1` = `Person_1`), so a self-joined member is not added a second time. A field of another team is refused unless you pass
  `--move-fields`. A field that is in the team but missing from the file is reported and stays. No
  team, field or value is ever deleted.
- Refused: portal fields, archived fields, match keys (`pi` stays global). Any error stops the whole
  run before anything is written (exit code 2, one line). Takes the cycle lock; refused on a
  handed-over master (exit 36); `--dry-run` works on a throw-away copy.
- **Names:** the app writes the user name from Settings reduced to ASCII (`Person 1` becomes the
  author `Person_1`, `Jürgen` becomes `J_rgen`). Membership therefore compares names that way
  (case-insensitive, every character outside `A-Z a-z 0-9 _ -` counts as `_`), so `Person 1` in the
  file matches a user who typed `Person 1` or `person_1`. Two different names that reduce to the
  same string cannot be told apart.
- At ingest, a `set_value`, `add_choices` or `archive_field` on a team field by a non-member is a
  **conflict** ("only members of Team A can change this field"), and so is a `define_field` that
  names a team the author is not in. The author sees it in the app's Conflicts view. An app that
  predates teams (0.0.3/0.0.4) shows the field as editable; its edits come back as such conflicts.
- Run `portal-sync cycle` afterwards to publish; users see teams and assignments with the next
  snapshot. The real file is machine-local (`docs/local-files.md`); it is not needed to recover
  (teams and members are published in the snapshot and restored by `recover`).

## Team of a proposal or project: `portal-sync teams assign` (contract v1.8)

Users assign records to a team in the app (a record has at most one team). Since 2026-12-12 (step B14a) **any user who is in a team may assign,
reassign or release any record to or from any team**; the target team need not be their own. The only
refusal left is a user in no team ("join a team first"), besides an unknown record or team. When two users
change the same record from the same snapshot to different teams, the second change is held for you (below).
You may always do it from the operator machine:

```
portal-sync teams assign proposal SYN-100001 team_a      # reference: id, portal number or source key
portal-sync teams assign project  <id> --none            # release
portal-sync teams assign project  <id> team_b --dry-run # validate and print, write nothing
```

No membership check and no base-version check apply to you. The change bumps `record_teams.version`,
writes an `edit_log` row (`op` `assign_team`, author `operator`) and reaches the users with the next
`cycle`/`publish`. A merged record resolves to its survivor (the command says so). Exit codes: 0 ok;
3 unknown or ambiguous record, unknown team; 33 lock held; 35 / 36 / 2 guards. Guard "1b team
assignments" in the publish run stops a snapshot whose `record_teams` is broken.

- A **project without its own team inherits** the team of its linked proposal (non-merged, latest
  submission date, then lowest id). Releasing a project (`--none`) means "no own assignment": it falls
  back to the inherited team. To keep a project unassigned while its proposal has a team, there is no
  option today; tell the owner if you need one.
- A team key in the data that is not in `teams` counts as unassigned everywhere.
- Merging two proposals: the survivor keeps its own team; without one it takes the absorbed record's
  (recorded in `merge_log`). `matches undo` restores the earlier team if nobody changed it since.

**Held assignments.** When two users change the team of the same record from the same snapshot and the
teams differ, the second assignment is held like a value clash (same `held_operations` table, field
marker `__team__`). `conflicts list` shows the held team key as value; resolve it with the same command:
`conflicts resolve <id> --keep held` (apply the held team), `--keep current`, `--value <team key>` (any
existing team) or `--clear` (release). Refusals (a user in no team, unknown team or record) are
not held: they come back to the author as a conflict in the app.

## Moving the operator role to the other machine

The operator role (master database, `cycle [--fetch]`, publish) may run on the owner's Mac **or**
the Windows machine (owner decision 2026-12-11), **never in parallel**: exactly one machine is the
writer, and the writer can move. The same steps work in both directions (Windows -> Mac and back).

**Before the first move, once per machine:** `config.toml` with the machine's *own* `[shared] root`
(the path differs per machine) and `runtime/keys/minisign.key` (already on both machines; never
copy it via the shared folder, Git, mail or chat).

**Old machine (current writer)**
1. Finish the work: `portal-sync cycle` (or `publish`) so that everything is published and no
   interrupted publish is pending. Make sure no other run is active (export refuses while the cycle
   lock is held).
2. `portal-sync handover export <file>`: online backup with integrity check into `<file>`, plus an
   entry in the master's `handover_log` (who, when, host, last published seq). Afterwards this master
   is marked **handed over**: `cycle`, `publish`, `import-json`, `fetch` and `matches ...` refuse
   with exit code 36. Nothing is deleted. The file must not exist yet and must not lie in the shared
   folder.
3. Carry `<file>` to the new machine by **USB stick or a private folder**. Never put it in the
   shared folder or in Git: it holds the business data.

**New machine (becomes the writer)**
4. `portal-sync auth login` (the browser profile is never copied; log in to EU Login once). Only
   needed for `cycle --fetch`.
5. `portal-sync handover import <file>`: checks the file (integrity, schema revision known to this
   tool, then `db upgrade` if it is older), installs it atomically as this machine's master, clears
   the handed-over mark (appends an `import` row) and compares its last published seq with the
   shared folder's manifest:
   - equal: you are in step, continue;
   - shared folder **ahead** (exit 35): the file is older than the last publication, someone published
     in between. Do not run a cycle; get a fresh export from the machine that published last;
   - shared root not configured/unreachable: imported anyway, with a warning; the guard checks on the
     first cycle.
   If a local master already exists, import refuses unless it is itself marked handed over or you pass
   `--replace-local`; either way the old file is kept next to the master as
   `portal.sqlite3.before-import-<timestamp>` (delete it by hand later, never automatically).
6. `portal-sync cycle` (and `cycle --fetch` when it is time for the portal export).

**The stale-master guard.** `cycle` and `publish` start by comparing the master's last published seq
(`publish_log`) with the seq of the manifest in the shared folder, before the inbox or the master
are touched. Shared folder ahead -> exit 35 "this master is behind ... take over with `portal-sync
handover import`". Equal -> go on. First run (empty `publish_log`, no manifest) -> go on. Master
ahead of the shared folder, manifest missing after a publication, or a manifest this master never
published -> the existing preflight refuses (exit 30, see above and Recovery); decide by hand, a
restored shared folder is never silently overwritten.

**Never both.** If both machines ran a cycle on their own copy, the second publish is refused by the
guard, but unpublished inbox/fetch work on the stale side would still have to be redone. When in
doubt, export on the machine that published last and import on the other.

**If the old machine is gone** (never exported): `portal-sync recover --from-snapshot <newest
snapshot>` on the new machine (section below); unpublished master-only data (e.g. not yet fetched
portal data) is re-fetched.

## Recovery: master lost or damaged

1. Find the newest published snapshot (`<root>/EU-Data-Explorer/snapshots/explorer-<seq>.sqlite3`,
   the one `manifest.json` names).
2. `portal-sync recover --from-snapshot <that file>` (add `--force` to replace an existing master;
   the old file is kept in a `backup/` folder next to it). The manifest signature and checksum are
   verified when the manifest sits next to the snapshot; a loose copy is restored with a warning.
3. `portal-sync cycle`: re-ingests the inbox (already applied changesets are no-ops) and
   publishes. Then `portal-sync cycle --fetch` restores the portal data.
4. The snapshot keeps `source_hash`, so the first fetch after a recovery sees unchanged records
   as unchanged (no version bump). Raw payloads are not published and are refilled record by
   record when the portal changes them. Only a snapshot published before G3 (no `source_hash`)
   makes the first fetch bump every record once.
5. Rehearse this once before relying on it (gateway G7).
6. The "nothing changed, skip publish" decision compares the **content** of the built snapshot
   with the published one (a hash over user_version, columns and all rows of the published tables),
   not the file bytes. A recovered master therefore does not republish an identical snapshot (no
   new seq); a changed `min_app_version` still republishes.

## Schema behind the code (after updating portal-sync)

Every master-writing command (see the command overview) and `ui`, `doctor`, `matches list|show|merges`
check the master's Alembic revision first and stop with exit 2 and one line, without migrating anything:
`database schema is behind; run `portal-sync db upgrade``. Run `portal-sync db upgrade` (take a
`db backup` first), then repeat the command. A master that is *newer* than the code stops with
"update portal-sync on this machine".

## Contact person of a proposal (contract v1.7, migration 0012): one-time backfill

After pulling the version with migration 0012 the contact columns exist but are empty, and a normal
fetch/import does **not** fill them: the portal records are unchanged, so the importer skips them (and
does not touch their partner rows). Do this once, in this order:

1. `portal-sync db backup <file>`, then `portal-sync db upgrade` (adds `contact_email`, `contact_name`,
   `contact_role` to `proposal_partners`).
2. `portal-sync db rebuild-partners` re-derives all partner rows from the retained raw payloads
   (`proposals.source_payload_json`), which now includes the contact. It changes no business value, version
   or change event.
3. `portal-sync cycle` (or `publish`) to publish the snapshot with the new columns.

A proposal **without a retained payload** is skipped by `rebuild-partners` (the command reports the count as
"skipped (no retained payload)"): its contact columns stay empty until the record changes in the portal
(the next import that sees a changed record rewrites its partner rows). `normalizer_version` is not bumped
on purpose: the record hash does not include it, so a bump would not make the importer refresh anything,
and changing the hash instead would mark every record as changed (new versions, change events).
Projects need no backfill: their contact is read from the linked proposal.

Apps keep working at every point: an installed app older than v1.7 (0.0.7 checked) ignores the new columns,
a newer app shows empty contact cells for a snapshot published before this step.

## Release routine

Releases are built, signed and published by `.github/workflows/release.yml` on a `v<x.y.z>` tag
after approval in the `release` environment. Do not sign locally with the production key.
The shared-folder fallback channel (`releases/` with a signed `latest.json`, used by the app only
when GitHub is unreachable) is filled by **`portal-sync release mirror <version>`**:

1. The owner approves the GitHub release (workflow `release` environment) and it is published.
2. Afterwards, on the operator machine: `portal-sync release mirror 0.0.2` (`--dry-run` first if you
   like). It downloads `latest.json`, `latest.json.minisig` and the installers from
   `https://github.com/<repo>/releases/download/v0.0.2/` (repo: `[shared].releases_repo`, no token,
   no API), verifies the signature of `latest.json` against the public key embedded in the app
   (`explorer/src-tauri/pubkey/minisign.pub`, or `--public-key <file>`) and sha256 + size of every
   installer, and only then writes into `<root>/EU-Data-Explorer/releases/` (installers first, the
   signed list last, each atomically). Any mismatch refuses with exit 38 and writes nothing.
3. Without internet or for a workflow artifact: `--from <folder with the release files>`.
4. It refuses on a handed-over master (36) and on a stale master (35), like `publish`, and never
   downgrades `releases/` (a newer `latest.json` already there). Re-running is harmless.

## Exit codes

One table for all commands (`portal-sync <cmd>; echo $?`).

| Code | Meaning | Where |
|---|---|---|
| 0 | ok | all |
| 1 | generic error: invalid `--entity`, unexpected failure | `fetch`, `import-json`, others |
| 2 | configuration: no/invalid config, missing `[shared]`, wrong `subfolder`, missing master or key, bad `--until`, invalid fields/teams file, **database schema behind or newer than the code**, `ui` extra not installed, `doctor` cannot open the database, `db restore` with a damaged or missing file, `cycle --auto` without `--fetch` | all |
| 3 | `identity-report`: no retained raw exports; `matches accept/reject/undo`: conflict; `conflicts resolve`: unknown/already resolved hold or invalid value | those |
| 10 / 11 | portal login required / access denied | `fetch`, `cycle --fetch`, `auth login` |
| 20 / 21 / 22 / 23 | portal export: schema changed / incomplete / unavailable / validation failed. | `fetch`, `cycle --fetch` |
| 30 | shared folder preflight problem (see below) | `cycle`, `publish` |
| 31 | a publish guard failed, nothing published | `cycle`, `publish` |
| 32 | publish failed (checksum mismatch after writing; old manifest untouched) | `cycle`, `publish` |
| 33 | another run holds `runtime/cycle.lock` | `cycle`, `publish`, `recover`, `fields/teams apply`, `conflicts resolve`, `handover` |
| 34 | recovery refused or failed | `recover` |
| 35 | stale master: the shared folder is ahead of this master (nothing was touched) | every master-writing command, `handover import` |
| 36 | this master was handed over to another machine (writing commands refuse) | every master-writing command, `ui`, `matches list/show/merges`, `db restore`, `release mirror`, `handover export` |
| 37 | `handover export/import` refused (nothing was changed) | `handover` |
| 38 | `release mirror` refused: download, signature or checksum problem (nothing was written) | `release mirror` |

A fetch error code is returned after a run that still published (`cycle --fetch`). Per-command
usage errors (missing argument) use the exit code 2 of the CLI parser.

## Troubleshooting

Messages as printed (`error [CODE]: ...` on stderr; the run report shows them on the failed phase).

| Message (start) | What to do |
|---|---|
| `database schema is behind; run portal-sync db upgrade` (2) | `portal-sync db backup <file>`, `portal-sync db upgrade`, repeat |
| `database schema is newer than this portal-sync ... update portal-sync on this machine` (2) | `git pull` and reinstall (`pip install -e "sync[dev]"`) on this machine; do not downgrade the master |
| `[shared] section missing in the config` (2) | add `[shared]` to `runtime/config.toml` (see setup) |
| `[shared] subfolder must be 'EU-Data-Explorer'` (2) | remove the setting or set that exact name; rename the folder |
| `master database not found: ...` (2) | wrong `[database] path`, or a new machine: `handover import` or `recover` (or `db upgrade` to start an empty one) |
| `backup is not a usable database, master untouched` (2) | the file is damaged or not a SQLite database; pick another backup, the master was not changed |
| `note: stale-master check skipped (...)` (stderr, not an error) | `[shared]` or the signing key is not configured on this machine; the command went on without checking the shared folder |
| `the secret key is password-encrypted` (2) | use an unencrypted minisign key (`minisign -G -W`) |
| `contracts/ folder not found next to sync/` (2) | run `portal-sync` from a checkout of the monorepo |
| `held operation N is already resolved (...)` / `unknown held operation N` (3) | `conflicts list --all` shows the decision; nothing was changed |
| `invalid value: ...` / `'x' is not a number` (3) | the value must fit the field (choice from its list, number, `YYYY-MM-DD`, true/false); nothing was written |
| `another portal-sync run holds the lock` (33) | wait for the other run to finish; the lock is an OS lock released when the process ends, so an empty leftover `cycle.lock` file is harmless |
| `shared.root is not reachable` (30) | the OneDrive/Teams library is not synced or linked on this machine; fix and rerun |
| `current manifest cannot be verified (...)` (30) | sync delay: wait and rerun; if it stays, someone edited or placed files in the folder |
| `foreign file in snapshots/` / `snapshots/... is newer than the current manifest` (30) | inspect the file; remove it by hand (never edit in place), rerun |
| `manifest.json is missing in the shared folder although publication N was made` (30) | not synced yet, or deleted: wait; if gone, decide (Recovery); nothing is overwritten |
| `the manifest in the shared folder (seq N) differs from the one recorded at the last publish` (30) | someone else published, or this master is older: see "Moving the operator role" |
| `the manifest in the shared folder was not published by this master` (30) | this master is not the publisher: `handover import` from the real operator machine, or `recover` |
| `interrupted publish N: ... does not match the recorded checksum` (30) | remove the named snapshot file after checking it, rerun |
| `an interrupted publish (seq N) is pending; run portal-sync publish ...` (30) | `portal-sync publish` (not `--dry-run`) completes it |
| `publish guards failed, nothing was published: [..]` (31) | see "What the guards stop" |
| `this master is behind: the shared folder has seq N ...` (35) | someone published since: `handover import` a fresh file from that machine; do not run a cycle |
| `this master was handed over to another machine (...)` (36) | work on the other machine, or `handover import` a newer file here |
| `a local master exists at ... and is not marked handed over` (37) | check it is not the current one, then `handover import --replace-local` |
| `<file> already exists; choose a new file name` / `must not be written into the shared folder` (37) | pick a new path on a USB stick or private folder |
| `hand-over file is at schema revision X, unknown to this version` (37) | update `portal-sync` (git pull, reinstall) and import again |
| `an interrupted publish (seq N) is pending; run portal-sync publish first, then export` (37) | `portal-sync publish`, then export |
| `master database exists ...; use --force to replace it` (34) | only if you mean it: `recover ... --force` (old file kept in `backup/`) |
| `manifest signature invalid` / `snapshot does not match the checksum in the signed manifest` (34) | wrong or damaged snapshot; use the one the signed manifest names |
| `latest.json signature is NOT valid` / `size/sha256 do not match` (38) | nothing was written; rerun later, check the release assets, or use `--from <folder>` |
| `releases/ already offers X, newer than Y; not downgrading` (38) | expected; nothing to do |
| `fields not applied, nothing written: ...` / `teams not applied, nothing written: ...` (2) | fix the named entries in the file (type mismatch, archived field, portal column, unknown field key); rerun |
| `fields file invalid` / `teams file invalid` / `not valid TOML` (2) | fix the file; start from the `.example.toml` |
| `error [SOURCE_SCHEMA_CHANGED]: ...` (20) | the portal export changed; the structure printout (keys and types only) is for the developer; nothing was imported for that entity |
