# Contract schema (version 1, minor 1.8) - FROZEN v1 (G3, 2026-12-11)

**Status: frozen v1 (G3, 2026-12-11).** This file, `changeset.schema.json`, `manifest.schema.json`
and `field_ownership.md` form contract v1. Change policy:
- **Additive change = minor version** (new nullable column, new table, new optional key in a
  changeset operation, new manifest key, new enum value that readers can ignore). `PRAGMA
  user_version` and `format_version` stay 1; the change is described here and in the schema files
  and must not break an installed app. Readers ignore unknown columns, tables and manifest keys.
- **Breaking change = new major version** (rename/remove/retype a column or table, change the
  meaning of a value, tighten a rule an existing app relies on, change a required key): bump
  `user_version` / `schema_version` / `format_version`, ship an Alembic migration, and give the
  old version a refusal message ("update the app"). Needs an owner decision (gateway).
- Every change goes through the contract agent; nothing here is edited by other steps.

What the Explorer app may read from a published snapshot. The snapshot is a SQLite file made
by the operator's `portal-sync` (never modified after publishing); the app opens it read-only.
`PRAGMA user_version` equals the contract schema version and is copied to `schema_version` in
`manifest.json`. A snapshot with a higher version than the app knows is refused with a hint to
update (verified by the publisher guard on the built snapshot, which is byte-identical to the
published copy); additive changes (new nullable columns, new tables) do not bump it, anything
else does.

Source of truth for the DDL: the Alembic migrations (`sync/src/portal_sync/persistence/
migrations/versions/`): `0005` (user fields, edit log, applied changesets, match candidates,
merge log), `0006` (`applied_changesets.app_version`/`base_snapshot_seq`; `publish_log` is master
only), `0007` (link provenance, `proposal_links`), `0009` (teams, v1.3; `0008` is operator-only
bookkeeping), `0010` (personal fields, v1.4), `0011` (held operations, v1.5; v1.6 needs no migration), `0012` (contact person of a proposal, v1.7), `0013` (team of a record, v1.8) on top of `0001`-`0004`. The deterministic
test database is built by `contracts/fixtures/build_fixture_db.py`.

Conventions: ids are TEXT UUIDs; timestamps are ISO-8601 UTC strings; money is decimal TEXT;
booleans are 0/1 integers; JSON columns hold JSON text. The app must ignore unknown columns
and tables.

## Portal data (read-only in the app)

### `proposals`, `projects`
Common columns: `id` PK, `organisation_key`, `source_number` (portal number), `business_identifier`,
`internal_id`, `acronym`, `title`, `status_code`, `phase`, `program_code`, `funding_scheme`,
`call_identifier`, `topic`, `start_date`, `end_date`, `requested_ec_contribution`, `total_cost`,
`duration`, `number_of_partners`, `record_version`, `first_imported_at`, `source_changed_at`,
**`merged_into`** (nullable id of the surviving record of the same table).

- `proposals` adds `submission_date`, `call_closure_date`.
- `projects` adds `effective_closure_date`, `summary`, `keywords`, `free_keywords`,
  `activity_codes`, `project_tags`.
- **Hiding merged records:** the default list view shows `WHERE merged_into IS NULL`. An old id
  of a merged record resolves by following `merged_into` (chain length >= 1; follow until NULL;
  `merge_log` explains why).
- **Snapshot content (what the publisher strips and what it keeps).** Stripped: the raw portal
  payload `source_payload_json` (proposals, projects), `data_json` of the partner tables, and all
  sync/import bookkeeping tables (see "Not in the contract"). **Kept on purpose:** `source_key`
  (the Rust layer needs it, also for partners), the partner PIC (`source_key` of the partner
  rows) and `source_hash`. `source_hash` is a hash of the portal payload and contains no business
  data; it is published so that `portal-sync recover --from-snapshot` can restore change
  detection and the first fetch after a recovery bumps no version. `normalizer_version` is kept.
  The app may read `source_key`/PIC but must not depend on `source_hash`.

### `proposal_partners`, `project_partners`
`id` PK, `proposal_id` / `project_id` FK, `name`, `role`, `partner_status`, `country`,
`total_cost`, `requested_ec_contribution`, `source_key` (the partner PIC; kept in the snapshot).
**v1.7:** `proposal_partners` also has the nullable text columns `contact_email`, `contact_name`,
`contact_role` (contact person of the partner entry, see "Contract v1.7"); `project_partners` has none.
(`data_json` is stripped.)

### `proposal_project_links`
`id` PK, `proposal_id`, `project_id`, `verified_at`, `note`, and (migration `0007`, additive)
`link_source` (`number` = automatic link on exact portal number, `candidate` = accepted match,
NULL = older/manual), `candidate_id`, `created_at`.

### `proposal_links` (migration `0007`, additive)
Resubmission links between two proposals that stay separate records: `id` PK, `left_id`,
`right_id` (proposals, stored with `left_id < right_id`), `link_kind` (`resubmission`),
`candidate_id`, `created_by`, `created_at`, `note`.

## User data

### `field_definitions`
| column | notes |
|---|---|
| `id` | PK, UUID (client-chosen for `define_field`; seeded fields use fixed UUIDv5) |
| `entity_type` | `proposal` \| `project` |
| `key` | machine key, unique per `entity_type` (`^[a-z][a-z0-9_]{0,63}$`) |
| `label` | display name |
| `type` | `text` \| `number` \| `date` \| `bool` \| `choice` \| `user` |
| `is_match_key` | 1 = used by the matcher; `pi` is predefined for both entity types |
| `choices_json` | JSON array of strings for `choice`, else NULL |
| `owner` | `user` (editable in the app) \| `portal` (reserved, read-only) |
| `created_by`, `created_at` | author and time (`system` for seeded rows) |
| `archived_at` | non-NULL = archived: hidden by default, values kept |
| `team_key` | v1.3, nullable: key of the owning team (`teams.key`); NULL = global field (editable by everyone, e.g. `pi`). Readers that do not know the column ignore it |
| `owner_user` | v1.4, nullable: the (sanitised) name of the creator of a **personal field**; NULL = not personal. Mutually exclusive with `team_key`. Readers that do not know the column ignore it |

### `entity_field_values`
PK `(entity_type, entity_id, field_id)`; `value` (TEXT, NULL = cleared), `value_version`
(starts at 1, +1 per applied change; the `base_value_version` of `set_value` refers to it;
absence of a row = version 0), `updated_by`, `updated_at`. Value encoding in `value`: text and
choice/user as is, number as decimal text, bool as `true`/`false`, date as `YYYY-MM-DD`.

### `edit_log` (append-only; UPDATE/DELETE are blocked by triggers)
`id`, `changeset_id`, `op_index`, `op`, `author`, `at`, `entity_type`, `entity_id`, `field_id`,
`old_value`, `new_value`, `detail_json`. The app may show history from it. `op` is a changeset
operation name; rows written by the operator command `portal-sync fields apply` have
`changeset_id` NULL, `author` `operator` and `op` `define_field`, `add_choices` or `set_label`
(label update, `detail_json` = `{old, new}`). Since v1.6 a membership change by the author has
`op` `set_member_team` (`old_value` = the team keys left, comma separated, `new_value` = the team
joined or NULL, `detail_json` `{user, from: [keys], to: key|null}`, `at` = the changeset's `created_at`).
Readers ignore `op` values they do not know.

### `applied_changesets`
`changeset_id` PK, `status` (`applied` \| `partial` \| `conflict` \| `rejected`), `reason`,
`applied_at`, `author`, `results_json` (array of `{op_index, status, reason?}` per operation; `status`
is `applied` \| `noop` \| `conflict` \| `held`, the last since v1.5),
`app_version`, `base_snapshot_seq` (copied from the changeset; may be NULL).
After each new snapshot the app clears its pending queue for every changeset listed here and
shows conflicts from `partial` / `conflict` / `rejected` rows.

## Matching (read-only for the app; changed only through changesets)

### `match_candidates`
`id` PK, `kind` (`same_proposal` \| `duplicate` \| `resubmission` \| `proposal_project`),
`left_id`, `right_id` (record ids; for `proposal_project` left = proposal, right = project),
`score` (0..1), `evidence_json`, `status` (`open` \| `accepted` \| `rejected` \|
`superseded`), `created_at`, `decided_by`, `decided_at`, `decision_changeset_id`.
`decide_match.base_status` is always `open` (schema `const`); ingest answers `conflict` when
the candidate is no longer `open` ("already accepted/rejected by x"; the first ingested decision
wins). `create_match` inserts a candidate (`score` 1, evidence `created_by_user`) and accepts it
at once as the **author's own decision**; no second user is needed.

### `merge_log`
`id` PK, `entity_type`, `survivor_id`, `merged_id`, `candidate_id` (nullable), `merged_by`,
`merged_at`, `undone_at`, `undone_by` (non-NULL = merge reversed; `merged_into` is cleared
again), `detail_json`. `undo_merge.merge_id` refers to `id`.

## Acronym history (v1.1, additive, 2026-12-11)
`acronym_history` (migration `0004`: `entity_type` (plural), `entity_id`, `acronym`, first/last seen)
keeps every acronym a record has carried. Published when present; the app's search also matches
earlier acronyms through it and skips that part when the table is missing (older snapshots).

## Contract v1.2 (additive, 2026-12-11): changeset operation `add_choices`
`{op: "add_choices", field_id, choices[1..]}` appends values to an existing `choice` field
(`field_definitions.choices_json`), in the given order after the existing ones. It never removes
or renames a value. `format_version` stays 1 and there is no migration: only the operator ingest
(and the app that writes it) learns the operation; the snapshot layout is unchanged.
- Items follow the `define_field.choices` rules (1-100 characters, unique within the operation).
- **Conflict** if the field is unknown, archived, not owned by `user`, or not of type `choice`.
  The field may be defined by an earlier operation of the same changeset (or be an alias of a
  definition merged into another one, as for `set_value`).
- Values that already exist are ignored (idempotent). If all of them exist the result is
  `applied` with no change and no `edit_log` row; otherwise one `edit_log` row (`op` =
  `add_choices`, `detail_json` = `{"added": [...]}`) is written.
- `set_value` on a `choice` field is validated against the current choices at ingest (a value
  that is not a choice is a conflict), so an `add_choices` must precede the `set_value` that uses
  the new value (same changeset is fine).
- Compatibility: a reader that does not know the operation must treat it like any other
  operation it has no special handling for. `applied_changesets.results_json` holds only
  `{op_index, status, reason?}`, never the operation itself, so snapshots with such results are
  readable by every app version. An ingest older than v1.2 rejects a changeset containing the
  operation (schema `oneOf`) with a reason shown to the author.
- The operator may also predefine fields and choices without a changeset:
  `portal-sync fields apply <file.toml>` (same service functions, `created_by` = `operator`).

## Contract v1.3 (additive, 2026-12-11): teams (plan D18, step B9)
Teams organise fields and limit who may change a team's fields. **It is a guard against mistakes,
not security**: there are no logins, a changeset's `author` is a self-declared name, and the whole
snapshot (all teams' fields and values) stays readable by every user. `format_version` and
`user_version` stay 1; migration `0009` adds the tables and the column, existing fields stay
global (`team_key` NULL), no value is touched.

**Published tables** (listed with the other optional tables; absent in older snapshots, which
means "no teams, every field global"):
- `teams`: `key` PK (`^[a-z][a-z0-9_]{0,63}$`), `label` (display name, 1-100 characters).
- `team_members`: `(team_key, user)` PK; `team_key` refers to `teams.key`; `user` is a name under
  the changeset-author rules (1-40 characters, none of `\ / : * ? " < > |` or control characters).
  A user may be in several teams.
- `field_definitions.team_key` (see above).

The operator maintains them with `portal-sync teams apply <file>` (adds teams and members, assigns
fields; nothing is removed unless asked; each assignment writes an `edit_log` row with `op`
`set_team`, `author` `operator`, `detail_json` `{"team", "old_team"}`). Readers ignore `op` values they
do not know.

**Membership test.** The app writes the *sanitised* settings name as `author` (every character
outside `[A-Za-z0-9_-]` becomes `_`, 40 characters at most, surrounding `_` removed, empty gives
`user`). Both the ingest (`user_fields.user_key`) and the app (`teams::user_key`) therefore compare
`user_key(name)` = that reduction in ASCII lower case. The member `Person 1` matches the author
`Person_1`; names that reduce to the same string are the same member.

**Changeset rules** (`changeset.schema.json`):
- `define_field` takes an optional `team` (key, same pattern as `key`). The team must exist and the
  author must be a member, otherwise the operation is a **conflict** (`unknown team 'x'` /
  `only members of <team label> can define fields for it`). A definition that finds an existing
  field of the same key but another team (or none) does not merge: conflict, the operator decides.
- `set_value`, `add_choices` and `archive_field` on a field with `team_key` by an author who is
  not a member of that team are a **conflict** with the reason `only members of <team label> can
  change this field`. Global fields are unchanged. The check runs before the value check; the app checks the same rule locally and
  refuses to queue such an edit.
- Operator commands (`fields apply`, `teams apply`) are not guarded; their author is `operator`.

**Compatibility.** An app or operator that predates v1.3 ignores the new tables and column (the
Rust reader selects explicit columns). It shows team fields as editable; its edits are conflicts at
ingest, with the reason above, visible to the author in the Conflicts view. An ingest that predates
v1.3 rejects a `define_field` with `team` (schema `additionalProperties`), shown to the author.
The manifest needs no change (no new key; `schema_version` stays 1).

**Column attribute.** User-field columns of the query layer carry `team_key` (Python
`explore.Column.team_key`, Rust `query::Column::team_key`; absent for all other columns) so the UI
can group or hide a team's columns. Golden values: `column_team_keys` in
`contracts/fixtures/query_cases.json`, checked by both sides.

## Contract v1.4 (additive, 2026-12-11): personal fields (plan D18, step B9a)
Every user can create **personal fields**: only the creator can set their values, add dropdown
values or archive them. Others do not see them by default and can show them read-only (a UI
matter), like another team's fields. They travel through changesets, the operator and the snapshot
like every other field, so they are backed up. **Like teams, this is a guard against mistakes, not
privacy or access control**: the author is a self-declared name and the snapshot stays readable by
every user. A user who is in no team still cannot create *team* fields (v1.3), but can create
personal ones. `format_version` and `user_version` stay 1; migration `0010` adds one nullable
column, existing fields keep NULL, no value is touched.

- `field_definitions.owner_user` (see above): the name of the creator, **sanitised** the way the app
  writes it as changeset `author`. Names are compared with `user_key` (ASCII lower case of the
  reduction), exactly like team membership (v1.3): owner `Person_1` is author `person_1`.
- `define_field` takes an optional boolean `personal` (default false). `true` makes it a personal
  field whose owner is the **changeset author**; there is no free-text owner in the format.
  `personal: true` excludes `team` and `is_match_key: true` (schema violation). A definition that
  finds an existing field of the same key merges only if type, choices, team and owner are equal;
  otherwise it is a **conflict** (`key 'x' already exists as a personal field of <owner>` / `as a
  shared field` / `as a team field`), the operator decides.
- `set_value`, `add_choices` and `archive_field` on a field with `owner_user` by another author are a
  **conflict** with the reason `only <owner_user> can change this personal field` (the stored name).
  A member of the owner's team has no extra right. The check runs after the archived/entity checks
  and before the value check, like the team check; the app checks the same rule locally and refuses
  to queue such an edit.
- Operator commands are not guarded (author `operator`). `fields apply` may define personal fields
  for a named user (`personal_for = "<name>"` in a `[[field]]` table; the stored owner is the
  sanitised name); it never changes the owner of an existing field and refuses a file that disagrees
  with the stored owner. `teams apply` refuses to assign a personal field to a team.
- The snapshot publishes `field_definitions.owner_user` with the rest of the table (no whitelist
  change: `field_definitions` is already published as a whole).

**Compatibility.** An app that predates v1.4 (0.0.4) ignores the column (explicit column lists) and
shows personal fields as ordinary shared fields; its edits are conflicts at ingest with the reason
above, visible in the Conflicts view. An ingest that predates v1.4 rejects a `define_field` with
`personal` (schema `additionalProperties`), shown to the author; it would also not enforce the
owner. The manifest needs no change (`schema_version` stays 1, `min_app_version` need not rise; same
reasoning as v1.3).

**Column attribute.** User-field columns of the query layer carry `owner_user` next to `team_key`
(Python `explore.Column.owner_user`, Rust `query::Column::owner_user`; absent for all other
columns) so the UI can hide other users' personal columns. Golden values: `column_owner_users` in
`contracts/fixtures/query_cases.json`, checked by both sides.

## Contract v1.5 (additive, 2026-12-12): held operations (plan D19, step B10)
A `set_value` that clashes with another user's change is no longer the author's conflict: the
operator decides. `format_version` and `user_version` stay 1; migration `0011` adds one table, no
existing table or value is touched.

**New per-operation result status `held`** (in `applied_changesets.results_json`, array entries
`{op_index, status: "held", reason}`). Applies only to `set_value` (see the rule below). Every other
refusal (unknown/archived/portal field, wrong entity type, team or personal-field guard, invalid
value, unknown entity, key clash, stale match decision ...) stays `conflict` for the author.
A held operation changes **no value**; it waits in `held_operations`.

**Changeset-level status.** No new value: `applied_changesets.status` has a CHECK constraint that
installed readers rely on, so a changeset with at least one `held` operation is `partial` (`conflict`
only if every operation conflicted; `applied` only if every operation is `applied` or `noop`). `reason`
reads e.g. `1 held for the operator` (with `; ` after the conflict count if both occur). Readers must
use the per-operation results, as before.

**`held_operations`** (published; optional table, absent in older snapshots). One row per held
operation; rows are never deleted, a decision turns `status` to `resolved`:
`id` INTEGER PK (the number the operator types), `changeset_id`, `op_index` (UNIQUE together; the key
the author's app uses to find its entry), `author`, `entity_type`, `entity_id` (the surviving record
after `merged_into` redirects), `field_id`, `held_value` (stored text encoding, NULL = clear),
`base_value_version`, `current_value` / `current_version` (the cell at hold time), `created_at`
(time of ingest), `status` (`open` \| `resolved`), `decision` (`keep_held` \| `keep_current` \|
`value`), `resolved_value` (the cell's value after the decision), `decided_by`, `decided_at`.
All rows are published (the table stays small), so the author's app can show the outcome.

**Operator decision** (`portal-sync conflicts resolve <id> --keep current|held | --value <v> | --clear`),
published by the next `cycle`: `keep_held` writes the held value, `value`/`clear` write the operator's
value, each with `value_version` +1 and an `edit_log` row (`op` `resolve_held`, `changeset_id` NULL,
author `operator`, `detail_json` `{held_id, decision, held_author, held_changeset, held_op_index}`);
`keep_current` writes nothing. `entity_field_values.updated_by` is the **held author** for `keep_held`
(it is their edit) and `operator` for an operator-chosen value. `applied_changesets` is not rewritten:
the per-operation `held` result stays; the outcome is in `held_operations`.

**What the app does with an entry whose operation is `held`** (reconcile): it is neither cleared
nor a conflict; show "waiting for the operator" while the `held_operations` row (by `changeset_id`,
`op_index`) is `open` or the table/row is missing; clear the entry when it is `resolved` and tell the
author the decision (`keep_held` = your value was applied, `keep_current` = the operator kept the
other value, `value` = the operator set another value; `resolved_value` is what is in the cell now).

### Prediction rule for `set_value` (apps and ingest implement it identically)
Used by the peer overlay of the app (changeset files of other users in `inbox/*/` that are not yet in
`applied_changesets`) and checked by the shared cases in `contracts/fixtures/set_value_cases.json`.
1. **Order.** Take all changesets (after the validity checks of ingest: schema, size, author), drop
   those whose `changeset_id` is listed in `applied_changesets`, sort the rest by
   **(`created_at`, `changeset_id`)** as plain string comparison (this is what ingest does; the file
   path is *not* the sort key), apply operations in order. State is per cell
   `(entity_type, entity_id, field_id)`: `(value, version)`; no row = `(NULL, 0)`.
2. **Per `set_value` op**, first matching rule wins:
   a. field unknown, not `owner = user`, archived, or of another entity type -> `conflict`;
   b. the author fails the team (v1.3) or personal-field (v1.4) guard -> `conflict`;
   c. the target record is unknown -> `conflict` (follow `merged_into` first; the cell is the survivor's);
   d. the value is not valid for the field type or choices -> `conflict` (the stored encoding is
      compared below);
   e. `new` (encoded as stored text; NULL for a clear) equals the cell's stored value (an absent row
      equals only NULL) -> `noop` (whatever the base; the cell and its version stay);
   f. `base_value_version` equals the cell's version -> `applied`: cell becomes `(new, version + 1)`
      (a missing row is created with version 1);
   g. otherwise -> `held` (the cell does not change).
3. A `held` or `conflict` or `noop` operation never changes the simulated state; later operations and
   changesets see the state the earlier *applied* ones left (fixture cases
   `ops_in_order_within_changeset`, `changesets_in_created_at_order`).
4. Encoding for the comparison in (e): text/choice/user/date as the string, number as the decimal
   text of the JSON number (`2.5` -> `2.5`, `3` -> `3`), bool as `true`/`false`. Comparison is on the
   stored text, so `2.50` and `2.5` are different values.
The overlay only *predicts*; the ingest result in `applied_changesets` is authoritative.

**Fixtures.** `contracts/fixtures/set_value_cases.json`: shared field definitions, teams, entities
and `cases`; each case has initial cell values, changesets (in arbitrary file order) and the expected
per-operation status (in ingest order) and the cells that exist afterwards. Python runs them through
the real ingest (`sync/tests/test_held_conflicts.py`); the app's predictor must reproduce the same
statuses and values.

**Compatibility.** A reader that does not know `held` must treat the operation as it treats any
unknown status. The installed app 0.0.6 clears the entry (it handles only `conflict` specially) and
the author then sees the current value, not their own, until the operator decides; no data is lost.
An ingest older than v1.5 still answers `conflict`. `schema_version` stays 1; `min_app_version`
policy: see `docs/operator-runbook.md`.

## Contract v1.6 (additive, 2026-12-12): self-service team membership (plan D18, step B11)
People join a team themselves. **Still a guard against mistakes, not security** (self-declared
names, the whole snapshot stays readable). `format_version` and `user_version` stay 1; no new table
and no migration: `team_members` (v1.3) is simply written by one more route.

**New changeset operation `set_team`** `{op: "set_team", team_key: <key> | null}`
(`changeset.schema.json`). `team_key` is the key of an existing team (the operator creates teams with
`portal-sync teams apply`); `null` = leave every team. The operation always concerns the changeset's
`author`.
- **One team at a time.** Joining removes the author from every other team (a membership the operator
  gave through `teams apply` is removed as well); leaving removes all. Names are compared with
  `user_key` (see v1.3): the member `Person 1` is the author `Person_1`. The member row that is
  written is the author string as sent.
- **Results.** `applied`; `noop` if the author already is in exactly that team (or leaves without
  being in one); **`conflict` for the author** if the team does not exist (`unknown team 'x'`).
  No `held`.
- **Order.** Ingest applies changesets sorted by (`created_at`, `changeset_id`) and operations in
  order, so a join is in effect for every later operation of the same author, in the same changeset or a
  later one (the member guard of v1.3 `set_value` / `add_choices` / `archive_field` / `define_field`
  sees it). An edit *before* the join in the same changeset is judged with the old membership. A later
  `set_team` by the same author wins.
- **Log.** Every applied change writes an `edit_log` row `op` `set_member_team` (who = `author`,
  when = the changeset's `created_at`, from -> to in `old_value` / `new_value` and `detail_json`).
- **Operator.** `teams apply` keeps working. A person who has a `set_member_team` row in `edit_log`
  (joined, switched or left in the app) is **not added again** by the file, and the file never removes or
  moves anyone, unless `--remove-missing` is given: then the file wins (it removes members it lacks and
  adds people who chose themselves). It compares names with `user_key` (no second row for `Person_1` vs
  `Person 1`) and reports a member it adds who is already in another team ("adds, does not move"). A file
  can therefore put a person in two teams; the next `set_team` of that person makes it one again.

**Prediction (app).** An app treats its own queued `set_team` (not in conflict) as the author's
membership for its own edits, and a peer's `set_team` in `inbox/*/` (not yet in `applied_changesets`)
as that peer's membership for the peer's later `set_value` operations, in ingest order; an unknown team
changes nothing. Fixtures: `contracts/fixtures/set_team_cases.json` (statuses, resulting
`team_members`, resulting cells); Python runs them through the real ingest
(`sync/tests/test_set_team.py`), Rust through the peer predictor.

**Known names (no contract change).** The app builds the list of names for Settings from the snapshot:
`team_members.user` and `applied_changesets.author` (status `applied`, `partial` or `conflict`),
de-duplicated with `user_key` (the operator's spelling wins). Both tables are already published.

**Compatibility.** An ingest older than v1.6 rejects a changeset with `set_team` (schema
`oneOf`, shown to the author as rejected). An app older than v1.6 never sends it and reads a snapshot
with self-joined members as before (`team_members` rows, its member guard simply sees them). A snapshot
reader that does not know `set_member_team` ignores those `edit_log` rows. `min_app_version` does not
need to change.

## Contract v1.7 (additive, 2026-12-12): contact person of a proposal (step B13-backend)
`user_version` and `format_version` stay 1. Migration `0012` adds three nullable text columns to
`proposal_partners`, next to `role`: `contact_email`, `contact_name`, `contact_role`. They come from the
portal's `contactInfo` of the partner entry (`email`, `firstName` + `lastName`, `contactRole`); every value
is whitespace-stripped, empty or missing becomes NULL, `contact_name` is `"First Last"` (either part may be
missing, NULL if both are blank), `contact_role` is the portal text as is (e.g. `Participant Representative`).
`contactInfo` may be null. The columns are portal data like the others: published in the snapshot (the
whitelist, guard 5, works per table and strips only `data_json`, so nothing changed there), visible to every
app user, **display/search/filter only**; they never feed match candidates, PI autofill or identity logic.
Existing rows stay NULL until `portal-sync db upgrade` + `db rebuild-partners` (runbook) or until the record
changes in the portal.

**Derived columns** (read side, `services/explore.py` = `explorer-core/src/query.rs`, golden cases
`contracts/fixtures/query_cases.json`): `contact_email` ("Contact e-mail", contains filter), `contact_name`
("Contact name", contains filter), `contact_role` ("Contact role", multi-select). Free-text search looks
into all three. Visible by default in the proposal list, hidden by default in projects.
- **Proposal:** the three columns of its own partner row (same row rule as `own_role`: `source_key` equals
  the record's `organisation_key`, smallest partner `id`).
- **Project:** the same values of the own partner row of **one linked proposal**, chosen so that the result is
  deterministic: among the proposals linked through `proposal_project_links`, only those with
  `merged_into IS NULL` (a merge re-points links to the survivor; a link to an absorbed proposal is ignored,
  its contact is never shown), then the **latest `submission_date`** (compared as an integer, missing last),
  then the **lowest proposal `id`**. The proposal is chosen first; if it has no own row or no contact the
  project's contact is empty (no fallback to another proposal). A project without such a proposal is empty.
- Nothing is copied or stored: when links, merges or the proposal's contact change, the project's contact
  changes with the next snapshot.

**Compatibility.** An app older than v1.7 (0.0.7 verified) reads partner rows only with explicit column lists
and ignores the new columns; it simply does not show the contact. An app that knows v1.7 and opens a snapshot
without the columns (published before `0012`) feature-detects them (`PRAGMA table_info`) and shows empty
values instead of failing. `min_app_version` does not need to change.

## Contract v1.8 (additive, 2026-12-12): team of a record (plan B14, step B14-backend)
A proposal or a project belongs to **at most one team** (or none). Like v1.3 / v1.6 this is a guard
against mistakes, not security: names are self-declared. `format_version` and `user_version` stay 1;
migration `0013` adds one table; no existing table, column or value is touched.

**`record_teams`** (published; optional table, absent in older snapshots = "nobody has a team").
One row per record that was ever assigned: `entity_type` (`proposal` \| `project`), `entity_id` (the
record, never a merged one; no foreign key), `team_key` (a key of `teams`, **NULL = released**),
`version` INTEGER (starts at 1, +1 on every change, the base check of `assign_team`; an absent row is
version 0), `updated_by`, `updated_at`, `changeset_id` (NULL for an operator change); PK
`(entity_type, entity_id)`. A release **keeps the row** (`team_key` NULL, version +1): deleting it would
reset the version and let a stale base-0 claim apply after a claim and a release. There is no foreign
key, so a `team_key` that no longer exists in `teams` is possible; every reader treats it as **not
assigned** (see below).

**Effective team** of a record (the "team" everybody sees; apps and `services/explore.py` compute it
identically, nothing is stored):
1. the record's own row `team_key`, if the row exists, the key is not NULL **and exists in `teams`**;
2. for a **project** only: otherwise the effective *own* team of its linked proposal, chosen like the
   contact person (v1.7): among the linked proposals only those with `merged_into IS NULL`, the latest
   `submission_date` first (integer, NULL last), then the lowest proposal id; the proposal is chosen
   first, no fallback to another one (a merge re-points the links to the survivor). The inheritance
   does not go further (a proposal has no parent). `inherited` is true exactly in this case;
3. otherwise none (unassigned).
A project's **explicit release** is therefore "no own assignment": it falls back to inheritance (it can
not be made "explicitly none" while its proposal has a team). A proposal's release means none.
Merged records are hidden, as everywhere.

**New changeset operation `assign_team`**
`{op: "assign_team", entity_type, entity_id, team_key: <key> | null, base_version}`
(`changeset.schema.json`; `entity_id` is the same record reference `set_value` uses, `team_key` null =
release, `base_version` the `record_teams.version` of the **own row** the author saw, 0 = no row).
Owner rule (**rule changed 2026-12-12, B14a; the op shape is unchanged, so no version bump**): **any member
of any team may assign, reassign or release any record to or from any team** (the target team need not be the
author's own); the operator can always do it with `portal-sync teams assign`. The only permission refusal is an
author who is **in no team** (and unknown records / team keys). Concurrent different changes are held for the
operator as before (v1.5). "In a team" is membership of v1.3/v1.6 (`user_key` comparison of `team_members`
rows whose team exists; the author's own `set_team` earlier in ingest order counts). Before B14a the rule was:
anyone could claim an unassigned record for their own team, afterwards only members of the assigned team
could reassign or release it.

### Prediction rule for `assign_team` (apps and ingest implement it identically)
Changesets in the order of the `set_value` rule (`created_at`, `changeset_id`), operations in order, state per
record `(own team_key, version)` (no row = `(NULL, 0)`); `E` = the effective team of the record at that
moment (above; a proposal assigned earlier in the same run counts; since B14a `E` is only informative). First matching rule wins:
1. the record is unknown -> `conflict` (follow `merged_into` first: the assignment is for the survivor);
2. `team_key` is not NULL and not a team -> `conflict` (`unknown team 'x'`);
3. `team_key` equals the own row's `team_key` (an absent row equals only NULL) -> `noop` (whatever the base;
   nothing changes, the version stays). A project "released" while it has no own team is a `noop`, also when
   it inherits;
4. **no-team guard (rule changed 2026-12-12, B14a):** the author is **not a member of any existing team** ->
   `conflict` (`join a team first: only members of a team can assign records`). Nothing else is checked about
   the author: neither the target team nor the record's current team has to be the author's own. Evaluated
   **before** the base check, so a stale operation of a user in no team is a `conflict`, not `held`;
5. `base_version` differs from the own row's version -> **`held`** (contract v1.5 mechanism: a clash the
   operator decides; nothing changes). Two teams assigning the same unassigned record from base 0 therefore
   give `applied` for the first and `held` for the second author;
6. otherwise `applied`: the own row becomes `(team_key, version + 1)` (a missing row is created with version 1).
   (Rule 6 of the first v1.8 text, "only members of the current team may reassign or release", is gone.)
A `held`, `conflict` or `noop` operation never changes the simulated state. The effective team `E` no longer
influences the decision (it only matters for what everybody sees). The overlay only *predicts*;
`applied_changesets` is authoritative.

**Results.** Per-operation `applied` / `noop` / `conflict` (for the author) / `held` (for the operator).
**Held assignments** use `held_operations` (v1.5) with `field_id` = `__team__` (a fixed marker, not a field),
`held_value` = the wanted `team_key` (NULL = release), `current_value` / `current_version` = the own row at hold
time, `base_value_version` = the `base_version`. `conflicts resolve <id>` decides them (`--keep current|held`,
`--value <team key>`, `--clear` = release); the decision writes `record_teams` (`updated_by` = the held author
for `--keep held`, `operator` otherwise) with version +1 and an `edit_log` row `resolve_held`; an app finds
its entry by `(changeset_id, op_index)` as for `set_value`.

**Log.** Every applied assignment writes `edit_log` `op` `assign_team` (`entity_type`, `entity_id`, `field_id`
NULL, `old_value` / `new_value` = the own team keys, `detail_json` `{"redirected_from": <id>}` when the record
was merged away).

**Merges.** An assignment sent for an absorbed record is applied to the survivor (rule 1). A merge keeps the
survivor's own assignment; if the survivor has **no own team** (no row, NULL or an unknown key) and the absorbed
record has a known one, the survivor takes it (version +1, `updated_by` = the merge's author; recorded in
`merge_log.detail_json` as `team_filled`). The absorbed record's row stays untouched. `undo_merge` restores the
survivor's previous team if its row was not changed since the merge (same version), as a **new** version
(+1, never reusing a number); otherwise it keeps the later change. Merge logs written before v1.8 have no
`team_filled` key and are undone as before.

**Fixtures.** `contracts/fixtures/assign_team_cases.json`: teams with members, records (proposals with
`submission_date`, projects, links), initial `record_teams` rows, changesets and the expected status per
operation and the rows afterwards. Python runs them through the real ingest
(`sync/tests/test_assign_team.py`), Rust through `peer::predict_traced` and the Editor
(`explorer-core/tests/assign_team.rs`). The derived columns (below) have golden cases in `query_cases.json`.

**Derived columns** (read side, `services/explore.py` and `explorer-core/src/query.rs`, identical): `assigned_team`
(key of the effective team; blank = unassigned; multi-select filter, the "(blank)" option is the app's
"Unassigned"; sortable; exported), `assigned_team_label` (`teams.label` of it, text), `assigned_team_inherited`
(`yes` / `no`, multi-select). `assigned_team` is visible by default in both views, the other two are hidden by
default. A snapshot without `record_teams` or `teams` shows everybody as unassigned.

**Compatibility (version skew, verified, see `docs/status/B14-backend.md`).** An ingest older than v1.8 rejects a
changeset with `assign_team` (schema `oneOf`; shown to the author as rejected). Apps older than this
version never send it and ignore the table and the columns of a v1.8 snapshot (verified with the release
tag v0.0.7 core on the v1.8 fixture: queries, record views and `reconcile` work unchanged; no 0.0.8 tag
existed when this was verified). **Rule change B14a (2026-12-12), version skew:** the op shape is unchanged, so every app version can send
and parse it; only the *prediction* differs. An app built with the old rule (v0.0.8, verified by running its
core against the new shared cases: it predicts `conflict` for an assignment of an unassigned record to a team
the author is not in, for a reassignment or release of another team's record) greys out those choices and
shows such a peer assignment as refused until the next published snapshot; the ingest (authoritative) applies
it. Nothing is lost or mis-written. See `docs/status/B14a.md`.
**Peer overlay:** an app that does not know
`assign_team` cannot parse a changeset file of another user that contains it (strict operation enum) and
skips the *whole file* (counted as `skipped` in the peer summary, no crash; verified with v0.0.7 for a
file with only `assign_team` and for a file mixing it with `set_value`: both skipped, a plain `set_value`
file of the same user still counted); the app therefore writes `assign_team` operations
into **their own changeset file**, separate from `set_value` operations, so no value edit is hidden from old
apps. `min_app_version` does not need to change.

## Aliases (published when present, not relied on by the app)
`entity_aliases` (migration `0004`: older portal keys of a record) is copied into the snapshot so
that `recover` restores identity resolution. It is not part of the app contract.

## Not in the contract
Sync/import bookkeeping (`import_*`, `staging_records`, `record_*`, `change_events`,
`sync_*`, `publish_log`, `export_runs`, `excel_export_states`, `alembic_version`): the
publisher strips them (whitelist, guard 5); the app must not depend on them.

## Manifest compatibility
`manifest.schema.json` is strict (`additionalProperties: false`): the publisher never writes a
key that is not in the schema, and adding a key needs a schema revision (additive = minor). The
Rust reader (`explorer-core/src/manifest.rs`) is **deliberately lenient**: it ignores unknown
keys, because a strict reader would lock out every installed app as soon as a later minor
version adds a key. It checks `format_version` first, so a breaking manifest gives the message
"update the app" instead of a parse error. Required keys and all value rules stay enforced.

## Derived columns and carry-over of user fields (app/query behaviour, 2026-12-11)
No schema change: these are rules of the read side, implemented identically in
`services/explore.py` and `explorer-core/src/query.rs` (shared golden cases in
`contracts/fixtures/query_cases.json`).

**Own organisation, per row.** The *own partner row* of a proposal/project is the partner row whose
`source_key` (partner PIC) equals the record's own `organisation_key`. There is no global setting
and no hardcoded PIC; if several rows qualify, the one with the smallest partner `id` is used.
Read-only derived columns:
- `own_role` ("Rolle"): `role` of the own row, upper-cased as in the portal (`COORDINATOR`,
  `BENEFICIARY`, `ASSOCIATED`); multi-select filter and facet.
- `own_total_cost`, `own_requested_ec` ("Requested EU contribution (own)"): `total_cost` /
  `requested_ec_contribution` of the own row; range filter.
- `granted_ec` ("Granted EU contribution (own)"): on projects `requested_ec_contribution` of the
  project's own row; on proposals the same value of the project linked through
  `proposal_project_links`, only if the proposal has **exactly one** link, otherwise NULL.
- `call_year` ("Call year"): the first `-20YY` group (ASCII digits) in the abbreviation of
  `call_identifier` (JSON object -> `abbreviation`, plain text -> the text itself), e.g.
  `ERC-2026-STG` -> 2026, `HORIZON-CL4-2024-...` -> 2024; NULL without a match. Integer, range filter.

**Carry-over of user fields from proposal to project.** User fields exist on both entity types
under the same `key` (separate `field_definitions` rows). The *effective value* of the user field
with key K on a project is
1. the project's own value, if it has a non-blank one; otherwise
2. the value of the proposal linked through `proposal_project_links`, **only if** the project has
   exactly one link, that proposal is not merged (`merged_into IS NULL`), and the proposal has a
   non-archived field with the same key **and the same type** holding a non-blank value;
3. otherwise no value. Several links mean no carry-over at all.

Sort, filters (contains/range/multi), facets and export use the effective value. Free-text search
looks at own values only. Nothing is copied or stored: when the link, the merge state or the
proposal's value changes, the effective value changes with the next snapshot. A cleared own value
(NULL or blank) falls back to the inherited one again. The inspector (`query::detail`) marks an
inherited value with `inherited_from: <proposal id>` so the UI can show it greyed out. Edits on a
project row always target the project's own field (`set_value` with `entity_type: project` and
the project's `base_value_version`, 0 if it has no own row yet); the proposal is never written.
Proposals never inherit from projects.

## Computed fields
Never stored in the snapshot; computed locally by the app (see `field_ownership.md`).
