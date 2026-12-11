# Operator runbook (EU Data Sync, plan A6/A8)

For the person who runs `portal-sync`. Everything is started by hand (D9); nothing is scheduled.
Commands run from `sync/` (or anywhere, if `portal-sync` is on the path). Local data lives in the
git-ignored `sync/runtime/`. No real path, key or record ever goes into Git.

For the end users of the app (install, first start, editing, PIs, matches), point them to
[`docs/user-guide.md`](user-guide.md). Edits they send reach everyone only after your next run.

## One-time setup (per machine)

1. `sync/runtime/config.toml`: add the shared folder (see `sync/config.example.toml`):
   ```toml
   [shared]
   root = "<path to the linked OneDrive/Teams folder>"   # D10; the app uses the same root
   subfolder = "EU-Data-Explorer"
   keep_snapshots = 5
   signing_key = "runtime/keys/minisign.key"
   changeset_quarantine_hours = 24
   ```
2. Signing key: `runtime/keys/minisign.key` must exist (unencrypted minisign key, owner-only
   permissions). Never copy it into the shared folder, Git, mail or chat. Back it up offline once;
   losing it means every installed app must be reinstalled (it only trusts this key).
3. `portal-sync db upgrade` once after every update of the tool (applies migrations, incl. `0006`).
4. Paths: umlauts, spaces and more than 260 characters are handled (D16). SQLite never opens a file
   in the shared folder: the snapshot is built locally and copied.

## Weekly routine: `portal-sync cycle --fetch`

1. Optional rehearsal: `portal-sync cycle --fetch --dry-run` (browser still opens; nothing is
   written to the master or the shared folder, the guards still run).
2. `portal-sync cycle --fetch`: log in when the browser opens and press the export buttons as in
   `fetch`. Phases: 0 preflight (lock, shared folder reachable, signed manifest equals the last
   publish, backup in `runtime/backup/`), 1 ingest `inbox/**/*.json`, 2 fetch + import, 3 matching
   (hook, no-op until step A3 is merged), 4 Lists (not enabled), 5 build, 6 guards, 7 publish,
   8 tidy (processed changesets go to `runtime/changesets/`).
3. Read the report (also saved to `runtime/reports/`): new/changed records, ingested changesets,
   conflicts, rejected files, guard results. If the fetch failed, the run still publishes the
   ingested edits and exits with the fetch error code.
4. `portal-sync status` for the overview. It starts with the operator role: `active`, or
   `HANDED OVER at <time> (by host <name>)` when this master was handed over (writing commands refuse
   here), followed by the last published seq of this master next to the seq of the manifest in the
   shared folder and a one-line verdict (in step / this master is behind / ahead / unverifiable).

   In the run report, detail lines (rejected changesets under phase 1, one `guard ...` line per guard
   under phase 6) are indented directly below their phase, for example:

   ```
     phase 5 build      ok       120 records, 14 user values, 90112 bytes
     phase 6 guards     ok       6 guards passed
         guard 4 integrity: ok - integrity ok, user_version matches
         guard 6 size: ok - 90112 bytes vs previous 90000 (allowed 45000..135000)
     phase 7 publish    ok       published seq 4 (explorer-4.sqlite3)
   ```
   A failed guard shows its `FAILED` line under phase 6, which is marked `failed`.

## Ad hoc: `portal-sync cycle`

No fetch, no login. Use it whenever edits or match decisions should reach everyone (for example
after a meeting where PIs were entered). `portal-sync publish` is the short form that only builds
and publishes the current master (no ingest). `--until <phase>` stops after a phase (0-8 or
name); `--dry-run` works on a temporary copy.

If nothing changed since the last publication, nothing is published ("nothing changed").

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
- conflicts (stale value, archived field, same key with another type, undecided match ...) are
  recorded per operation in `applied_changesets.results_json` and shown to the author in the app;
  other operations of the same changeset still apply (status `partial`),
- two users defining the same field key and type become one definition; same key but another type
  is a conflict for the operator: decide which definition stays and tell both users,
- `add_choices` (contract v1.2) appends values to a `choice` field; known values are ignored; it
  conflicts if the field is unknown, archived or not a choice field,
- match operations (`decide_match`, `create_match`, `undo_merge`) need the matching module (A3);
  until it exists, such changesets stay in `inbox/` as "pending".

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

## Teams: `portal-sync teams apply` (contract v1.3)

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
  *reported*; `--remove-missing` removes them. A field of another team is refused unless you pass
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

`cycle`, `publish`, `fields apply` and `teams apply` check the master's Alembic revision first and
stop with exit 2 and one line, without migrating anything:
`database schema is behind; run `portal-sync db upgrade``. Run `portal-sync db upgrade` (take a
`db backup` first), then repeat the command. A master that is *newer* than the code stops with
"update portal-sync on this machine".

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

| Code | Meaning |
|---|---|
| 0 | ok |
| 2 | configuration (incl. missing `[shared]`, bad `--until`, database schema behind/newer than the code) |
| 10 / 11 | portal login required / access denied |
| 20-23 | portal export: schema changed / incomplete / unavailable / validation |
| 30 | shared folder preflight problem (see above) |
| 31 | a publish guard failed, nothing published |
| 32 | publish failed (checksum mismatch after writing; old manifest untouched) |
| 33 | another run holds the lock |
| 34 | recovery refused or failed |
| 35 | stale master: the shared folder is ahead of this master (nothing was touched) |
| 36 | this master was handed over to another machine (writing commands refuse) |
| 37 | `handover export/import` refused (nothing was changed) |
| 38 | `release mirror` refused: download, signature or checksum problem (nothing was written) |

A fetch error code is returned after a run that still published.
