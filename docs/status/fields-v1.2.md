# fields-v1.2 - `add_choices` (contract v1.2) and `portal-sync fields apply`

Branch `agent/fields-v1.2`. Owner decisions 2026-12-11: new additive operation `add_choices`; D13 = everyone may
create fields in the app, the operator predefines fields from a local file; one definition per entity type, same key
on `proposal` and `project`.

## What was done
- **Contract v1.2** (additive, `format_version` stays 1, **no Alembic revision**: `edit_log.op` has no CHECK
  constraint, nothing in the snapshot layout changes). `contracts/changeset.schema.json`: `add_choices
  {op, field_id, choices[1..]}` (items 1-100 chars, unique, like `define_field.choices`). `contracts/schema.md`:
  section "Contract v1.2" (semantics, conflicts, idempotence, compatibility) and the operator `edit_log` rows;
  `contracts/field_ownership.md` row; sample changeset now covers 7 operations. The fixture *database* is unchanged
  (no new choice field) to avoid rippling into the Rust/UI fixtures.
- **Python**: new `sync/src/portal_sync/services/user_fields.py` (`define_field`, `add_choices`, `set_label`,
  UUIDv5 ids with the namespace of migration 0005). `ops/changesets.py` now uses it for `define_field` (behaviour and
  reason strings unchanged, existing tests green) and for the new `add_choices`: appends in order, ignores existing
  values, all-present = `applied` (reason "no new values (all already present)", no log row); conflict if the field is
  unknown, archived, not user-owned or not `choice`; works for a field defined earlier in the same changeset and
  through aliases; logs `edit_log` op `add_choices` with `{"added": [...]}`.
  **`set_value` on a choice field already validates against `choices_json`** (`encode_value`: "value is not one of the
  field's choices" -> conflict); nothing changed there. A test pins it.
- **Operator command** `portal-sync fields apply <file.toml> [--dry-run]` (`fields_cli.py`, `ops/fields_apply.py`,
  example `sync/fields.example.toml`). Whole file validated first (key regex, label, type, entity types, choices
  rules, unknown keys, duplicate keys); DB part in ONE transaction, any error rolls back (nothing written). Same
  service functions as ingest; deterministic ids `uuid5(NS, "<entity>:<key>")`; `created_by` = `operator`; edit_log rows
  with `changeset_id` NULL (`define_field`, `add_choices`, `set_label`). Idempotent: define / `choices +N` (+ label
  change reported) / `unchanged`; type mismatch, archived, portal-column key, non-user field = error. `--dry-run` runs
  the identical code on a throw-away copy of the master (also reports errors, writes nothing). Takes the cycle lock,
  `ensure_not_handed_over` (exit 36). One-line errors via `PortalSyncError` (`error [CONFIGURATION]: ...`, exit 2).
- **Rust `explorer-core`**: `Operation::AddChoices` (+ `validate`), `Editor::add_choices(field_id, &[String]) ->
  Vec<String>` (values actually queued; existing/pending/repeated values skipped, trimmed; refuses unknown, portal,
  archived, non-choice fields), `ConflictKind::AddChoices` + conflict view. Pending `add_choices` entries are folded
  into the field's choices in `lookup_field` and in the record-detail overlay, so a value added in the same queue can be
  used by `set_value` before the operator ingests it.
- Docs: `docs/operator-runbook.md` (new section + changeset rule), `docs/local-files.md` (row for
  `sync/runtime/fields.toml`).

## Compatibility of released apps (0.0.2 / 0.0.3) - answer for the min_app_version decision
**Safe, no `min_app_version` bump needed.** Checked the tags `v0.0.2` and `v0.0.3`: the strict
`#[serde(tag="op", deny_unknown_fields)]` enum exists there, but it is only used by `Changeset::parse` /
`write_to_inbox` for the app's OWN outgoing changesets. Neither tag contains any code reading `applied_changesets`,
`results_json` or `edit_log` (no reconcile/pending/overlay yet; those arrived with B6-core on main, unreleased).
Snapshots with `add_choices` results, operator `edit_log` rows (`changeset_id` NULL, `set_label`) or extended
`choices_json` are therefore harmless to them. On current main, `reconcile` reads `results_json` into a lenient
`{op_index, status, reason}` struct (no `op` key is ever stored by ingest, no deny_unknown_fields), and nothing reads
`edit_log`. The only strict parse of operations is the app's own local pending queue file: an older app opening a queue
written by a newer one containing `add_choices` would fail to load it (downgrade scenario only).
Conversely, an **ingest older than v1.2** rejects a changeset containing `add_choices` (schema `oneOf`; recorded as
`rejected`, the author sees the reason); operator and app should be updated together (the app that writes
`add_choices` is not released yet).

## Tests
- `sync/`: `pytest` all green (new `tests/test_fields_apply.py`: define, deterministic ids, re-run unchanged, add
  choices + label, existing user choice field, type mismatch / archived / portal column roll back everything, dry run,
  12 invalid-file cases, missing file, handed-over (exit 36), lock held, CLI end to end incl. exit code 2 without
  traceback, example file valid, ingest sees operator field; `tests/test_ops_changesets.py`: add_choices applied /
  idempotent / conflicts / same-changeset define+add+set / set_value validated / schema invalid; `tests/test_contract.py`:
  sample covers all 7 ops + 6 negative `add_choices` mutations). `ruff check .` clean.
- `explorer/`: `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace`
  (with `REQUIRE_PYTHON_PUBLISHER=1`) green. New: `tests/editing.rs` (validation, dedupe, pending choices usable,
  schema-valid file, conflict view), `tests/editing_python.rs` (Rust-written changeset with `add_choices`, a
  `set_value` of the new value and a `define_field`+`add_choices` ingested by the real Python ingest: field choices equal
  what the app predicted, queue cleared; archived-meanwhile conflict shown with the operator's reason).

## Open points / decisions for the owner or coordinator
1. `docs/entwicklungsplan_v2.md` D13 still says "proposed": record "decided 2026-12-11" and the `add_choices` / `fields
   apply` outcome (I did not edit the plan).
2. `fields apply` does not run `guard_not_stale` (needs the shared-folder config and key); on a master that is behind the
   shared folder the next `cycle` stops with exit 35 anyway. Say if it should also check it.
3. A label change by the file also updates `created_by = 'system'` fields (e.g. `pi`); allowed on purpose, say if
   `pi` should be protected.
4. The `set_label` edit-log op is new (operator only); unknown ops are ignored by readers, documented in schema.md.
5. UI follow-up (B5/rust-ui, not touched here): an "Add choice" action calling `Editor::add_choices`, and showing
   `ConflictKind::AddChoices` conflicts.
6. Fixture DB not extended with a second choice field/log row on purpose (would shift counts in Rust/UI fixtures).
