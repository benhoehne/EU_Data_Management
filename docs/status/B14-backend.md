# B14-backend: team of a proposal or project (contract v1.8, migration 0013)

Branch `agent/B14-backend` (based on main with B13 / 0012). Backend and core only; no Svelte, no i18n,
no `docs/user-guide.md`.

## What was done
- **Migration 0013** `record_teams(entity_type, entity_id, team_key NULL, version, updated_by, updated_at,
  changeset_id)`, PK (entity_type, entity_id), no FK. Optional published table. Upgrade/downgrade tested
  on a scratch DB (`sync/tests/test_assign_team.py`).
- **Contract v1.8** (additive, `format_version` stays 1): op `assign_team {entity_type, entity_id, team_key|null,
  base_version}` in `changeset.schema.json`, `contracts/schema.md` (section "Contract v1.8" with the numbered
  prediction rule), example changeset, parity fixture `contracts/fixtures/assign_team_cases.json` (31 cases).
- **Python ingest** (`ops/changesets.py`, `services/record_teams.py`): applied / noop / held / conflict, `edit_log`
  rows, merged records redirect to the survivor; merge moves a team to a survivor without one, undo restores it
  (only if unchanged since). Held assignments reuse `held_operations` with `field_id='__team__'`;
  `conflicts list|resolve` handle them (`--keep current|held`, `--value <team>`, `--clear`).
- **`portal-sync teams assign <proposal|project> <record> <team>|--none [--dry-run]`**, write guards 36/2/35 and
  cycle lock (via `run_on_master`); new publish guard "1b team assignments".
- **Derived columns** `assigned_team` (visible by default, Enum, multi-filter incl. `(blank)` = unassigned, sortable,
  exported), `assigned_team_label`, `assigned_team_inherited` (hidden by default) in Python explore and
  Rust `query.rs`; 10 new cases in `query_cases.json`; fixture DB extended (invented data).
- **Rust core**: `Operation::AssignTeam`, `record_team.rs` (`TeamWorld`, the single implementation of the rule for
  peer overlay and own edits), `Editor::assign_teams` (bulk, one save; refused rows reported), peer overlay
  (`PeerOverlay.team_cells`), `reconcile` (stale check, held, conflict re-apply), `record_team_infos` (what the UI
  needs: effective team, inherited, may_change/reason, claim_only, allowed_teams, can_release, pending/peer
  marks), list overlays (`QueryAnswer.team_pending/team_peer`), `EditState.team`. Tauri commands
  `assign_team(entity, ids, team_key)` and `record_team_info(entity, ids)`.
- **Minimal UI type change**: new `explorer/ui/src/lib/record-team.ts` (types + `recordTeamApi`), optional fields
  in `types.ts`, `"assign_team"` in `ConflictKind`; `ipc-shapes.json` got an `_optional` entry (`EditState.team`),
  and `registry.test.ts` lists the two commands as "not yet called via api.ts" (the UI step wires them into
  `api.ts` and the mock and removes them from that list). New fields on existing IPC shapes are
  `skip_serializing_if` empty so the mock shapes stay valid.
- **Runbook**: `docs/operator-runbook.md` (command table + section "Team of a proposal or project").

## Tests (all run in the worktree)
- `sync/`: `ruff check .` clean; `pytest -q -rfE -p no:cacheprovider` exit 0.
- `explorer/`: `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings` clean;
  `cargo test -q --workspace` (with `REQUIRE_PYTHON_PUBLISHER=1`) all green, including the new
  `tests/assign_team.rs` (shared-case parity with Python, end-to-end against the real ingest: bulk claim,
  separate files, held + operator decision, refusal as conflict, older snapshot without the tables);
  `scripts/check_bundle_config.py` OK; `ui/`: `npm ci`, `npm run check` (0 errors), `npm test` (187 passed).

## Version skew (verified, tag v0.0.7 core in a scratch worktree, removed afterwards)
- v0.0.7 on a v1.8 snapshot (with `record_teams`): queries, record views, `reconcile` work; no team columns shown.
- **Peer overlay:** a v0.0.7 app cannot parse a peer changeset file that contains `assign_team` (strict enum,
  `deny_unknown_fields`) and skips the whole file, counted as `skipped` (tested with a pure `assign_team` file and
  with a file mixing it with `set_value`: both skipped; a plain `set_value` file of the same author still counted).
  Mitigation implemented: `PendingQueue::stage` writes runs of `assign_team` ops into their own changeset files,
  ids in queue order, so a value edit is never hidden. `applied_changesets.results_json` is parsed generically
  by the old app and is not affected.
- No `v0.0.8` tag exists in the repo, so 0.0.8 could not be tested (same parser as 0.0.7 expected).
- An ingest older than v1.8 rejects a changeset with `assign_team` (schema `oneOf`).
- The new core on older snapshots (no `record_teams` / `teams`): everybody unassigned, a peer assignment is
  predicted as conflict (unknown team), nothing errors (query test and `assign_team.rs`).
- `min_app_version` not touched; proposal: no raise needed.

## Decisions taken (please confirm)
1. A release keeps the row (`team_key` NULL, version + 1), so the base-version counter never resets.
2. No FK; an unknown team key in the data counts as unassigned everywhere (an unknown own key on a project
   falls back to inheritance).
3. A project release = "no own assignment" (falls back to the inherited team). There is no explicit "none"
   while the proposal has a team.
4. Permission is judged on the effective team (an inherited team counts as assigned); noop and base version on
   the own row. Order: noop, claim rule, base (held), permission. So a user who is not in the record's team and
   has a stale base gets `held`, not `conflict`, which the operator then decides.
5. Held assignments reuse `held_operations` (marker `__team__`) and `conflicts resolve`.
6. Bulk assign is partial: refused rows are skipped and listed, the rest is queued.
7. Export column "Team" shows the team key; the label is in the hidden column "Team name".
8. `assign_team` ops go into their own changeset file (old-app compatibility, see above).

## Open points
- The UI step must wire `assign_team` / `record_team_info` into `api.ts` and the mock backend and remove the
  two names from the exclusion list in `ui/src/registry.test.ts`; i18n strings for refusal reasons come from
  Rust in English (`RecordTeamInfo.reason`, `TeamRefusal.reason`).
- `docs/user-guide.md` not updated (owned by the UI agent).
- 0.0.8 skew not testable (no tag).
