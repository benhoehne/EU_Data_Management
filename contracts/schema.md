# Contract schema (version 1, minor 1.4) - FROZEN v1 (G3, 2026-12-11)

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
bookkeeping), `0010` (personal fields, v1.4) on top of `0001`-`0004`. The deterministic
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
(label update, `detail_json` = `{old, new}`). Readers ignore `op` values they do not know.

### `applied_changesets`
`changeset_id` PK, `status` (`applied` \| `partial` \| `conflict` \| `rejected`), `reason`,
`applied_at`, `author`, `results_json` (array of `{op_index, status, reason?}` per operation),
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
