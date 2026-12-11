# G7-rehearsal - automated rehearsal of the end-to-end loop

Branch `agent/G7-rehearsal`. New files only: `explorer/crates/explorer-core/tests/g7_rehearsal.rs` (one
test, `g7_loop_rehearsal`, about 7 s) and `explorer/crates/explorer-core/tests/support/g7_helper.py`
(operator side). No product code, no workflow, no contract change. CI already runs
`cargo test --workspace` with `REQUIRE_PYTHON_PUBLISHER=1` (explorer.yml), so the test runs there
unchanged; without Python it skips locally and fails under that variable like the other Python-backed tests.

## How it works
Temp dir = shared folder `<tmp>/shared/EU-Data-Explorer/`; throw-away TEST minisign key pair in
`<tmp>/keys` (never the production key; nothing from `sync/runtime/` is read or written; the cycle
lock, archive, backup and work dirs are redirected into the temp dir).
- Operator (Python, real code): empty master by the real migrations, synthetic portal import
  (`sync/tests/fixtures/*.json` plus extra synthetic records), `fields apply` from a synthetic TOML,
  `run_cycle` (all phases; the weekly step uses phase 2 with a fetcher importing changed JSON),
  `recover_from_snapshot` from the published snapshot.
- App (Rust, real code): `snapshot::Loader` (signature, SHA-256, schema, one cache per user),
  `PendingQueue` per user, `Editor`, `flush` to `inbox/<user>/` (every file validated against the
  changeset schema and the app parser), `reconcile`, `conflict_views`, `resolve_conflict`,
  `answer_query` (list cells and carry-over), `query::detail::record_detail`, `list_open_candidates`,
  `list_merges`, `resolve_record`.

## G7 items
| Item | Status |
|---|---|
| A edits a choice and a text value, changeset reaches the operator | rehearsed (file in `inbox/alice/`; delivery by OneDrive replaced by the shared temp dir) |
| `cycle` ingests and publishes, B sees the value | rehearsed (seq 2, B reads the value via a verified snapshot and the list overlay) |
| conflict case (B edits on the old version) | rehearsed: A applied, B conflict with `base_value_version` reason; B sees base / yours / current; re-apply; next `cycle` applies it (version 2) |
| A enters PIs -> next `cycle` proposes a match | rehearsed (bulk PI on two proposals, same call, similar title: `duplicate` candidate; before the PIs there is none) |
| B accepts -> merge visible to everyone after the next `cycle` | rehearsed (merged record hidden in lists, old id resolves to the survivor, `merge_log` row) |
| user fields of both records preserved | rehearsed: non-colliding value moved to the survivor, collision keeps the survivor value, the discarded one stays on the absorbed record (`merge_field_conflict` logged); project linked by number shows the survivor's values (carry-over, `inherited_from`) |
| undo merge | rehearsed: both records back, user values identical to before the merge, candidate `rejected`, not suggested again after another `cycle` |
| weekly `cycle --fetch` with changed portal data | rehearsed with a synthetic fetcher (retitled proposal, new proposal, project appearing for an existing proposal number): all user values identical, new link created, rejected pair stays rejected. The real browser fetch (manual login) is not covered |
| `add_choices` | rehearsed: not usable before the `cycle` (editor refuses), usable and applied after it |
| `recover --from-snapshot` | rehearsed: fresh master equals the lost one (field definitions, values with versions, candidates, merges, links), next `cycle` gives no version bumps and the same user data |
| Real pilot devices, standard users, OneDrive sync latency, partially synced files, real portal data, UI | not possible without devices (still the owner step) |

## Observations (no bug found, nothing fixed)
1. A candidate for a pair WITHOUT PI exists already when the title is very similar (token ratio >= 0.9) in
   the same call ("PI missing - please add PI"); the test data uses a title with ratio 0.71 so that the PI
   entry is what creates the candidate. A pair where one record has a portal number and the titles are not
   similar gets no candidate even with equal PIs (`_proposal_pair`: `no_numbers` or `swapped` or similar title
   required). Real drafts that got a number at submission AND a different title would be missed; this is
   matching policy (G2), not a rehearsal finding.
2. In the conflict view the base is empty when the user had not seen a value yet (the test pins `None`).
3. After `recover --from-snapshot` the next `cycle` publishes a new seq (10) instead of "nothing changed":
   every table is content-identical to seq 9 (checked with EXCEPT on all tables), only the file bytes differ.
   No user-visible effect; if a byte-identical republish is wanted it is a build-determinism question.
4. The survivor of a merge is deterministic here because only one record has a portal number (`choose_survivor`).

## Tests
From the worktree with `PYTHONPATH=<worktree>/sync/src`, `PYTHON=<root>/.venv/bin/python`, `REQUIRE_PYTHON_PUBLISHER=1`:
- `sync/`: `pytest` all passed, `ruff check .` clean (no Python product change).
- `explorer/`: `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings` clean; `cargo test --workspace` all green
  including `g7_rehearsal` (1 test, about 7 s, below the 60 s gate threshold, so not gated beyond the existing variable).

## Decisions for the owner
None. Pilot-device G7 remains an owner step; this test covers everything that can be checked without devices.
