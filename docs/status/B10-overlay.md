# B10-overlay: peer overlay in the app (D19 point 1)

Branch `agent/B10-overlay`. App side only; `sync/`, `contracts/` and `explorer-core/src/reconcile.rs` are untouched.

## What was done
- **Core `explorer-core/src/peer.rs`** (new): `PeerScanner::refresh` reads `inbox/*/*.json` of the other users (read only),
  skips the own inbox folder, dot files, non-JSON, files over 1 MiB, more than 2000 files, files named after an id the
  snapshot lists in `applied_changesets` (not even opened), damaged/schema-violating files (parsed with
  `Changeset::parse`, remembered by `(path, mtime, size)`), duplicate ids (OneDrive `...-PCNAME.json` copies count once)
  and unreadable (online-only / syncing) files (retried next scan, no error). Author = the `author` field, as ingest.
  `predict` overlays only `set_value` on fields that exist in the snapshot, with the same refusals as the guards for the
  author (not a user field, archived, other entity type, team / personal-field guard via `teams::edit_refusal`, unknown
  record, invalid value for the type; merged records are followed to the survivor). Per (record, field), in ingest order:
  equal value = noop; `base_value_version` != current version = **held** (clash, shown "waiting for the operator");
  else applied and the version advances. Result per cell: newest applied value + list of held values.
- **Display** (`editing_view.rs`): `overlay_peers` puts the applied value into the cells of a list (never over the user's
  own live pending change) and adds `peer` marks to `QueryAnswer`; `attach_peers` adds `peer` to `EditField` for the
  inspector. Sorting, filtering, facets and export are untouched (published values). `EntityType` got `Hash`.
- **Shell** (`src-tauri`): `AppState.peer`; command `refresh_peers(force)` on a worker thread (scans a copy, so reads of
  online-only files never block list/inspector); `run_query` and `edit_state` lay the last result over the answer when it
  belongs to the loaded snapshot. App still writes only to its own `inbox/<user>/`.
- **UI**: table cell = italic, dotted underline, people icon (warning icon for a clash), tooltip and screen-reader text
  ("Sent by {author}, {time}: not yet published. Sorting, filtering and export use the published values." /
  "Conflict: waiting for the operator"); inspector line "Sent by {author}, {time} – not yet published", "published value:",
  "Conflict – waiting for the operator" and the competing values; status-bar note "N changes by others not yet published,
  M conflicts waiting for the operator" (tooltip lists the authors). Rescan on snapshot load, on window focus and every
  2 minutes (the existing poll), after a user-name change; a changed result refreshes list and inspector, an unchanged one
  does nothing; errors are swallowed (last result stays). New keys in en/de/fr/es; no existing German term changed
  ("Operator" kept). Mock backend: `peerSim`, `refresh_peers`, `peer` in `run_query`/`edit_state`.
- Docs: `docs/user-guide.md` section "Changes by others before the weekly update".

## Tests
- Rust: 11 unit tests in `peer.rs` (overlay with author/time, own file skipped, applied ids skipped, conflict copy counted
  once, peer-vs-peer clash, later peer who saw the earlier value, stale base vs published value, guards/unknown/portal/
  archived/invalid/unknown record/non-set_value, merged record, damaged/oversized/hidden/non-JSON files, file-count cap,
  new file / new snapshot, 200-file performance) and `tests/peer_overlay.rs` (list + inspector, own pending wins).
  `cargo test -q --workspace` (with the Python publisher) green; `cargo fmt --check`, `clippy -D warnings`,
  `check_bundle_config.py`, `design/contrast.py` green. IPC shape test extended (`QueryAnswer.peer`, `PeerStatus`).
- UI: `npm run check` 0 errors; Vitest 178 passed (new `src/peer.test.ts`, i18n key test); `npm run build`; Playwright
  (`PORT=5198`) 102 passed, 27 skipped (the existing skips), new `e2e/peer-overlay.spec.ts` incl. axe light/dark at 1280/700.
  Review screenshots were not committed.

## Performance (debug build, laptop, tmpfs-like local disk)
200 peer files of one inbox: first scan about 20 ms (parse + predict), unchanged rescan about 1.2 ms (directory listing and
`stat` only). On OneDrive the cost is dominated by the file system (online-only files are read once, then cached by mtime/size).
Not measured on a real OneDrive folder (forbidden here).

## Open points / alignment with the `held` branch
1. **Naming**: the app already says "held" in its API (`PeerCell.held`, `PeerMark.held`). Ingest today still reports such a
   case as `conflict`; after the other branch merges (status `held`, contract v1.5) check that the prediction rule in the module
   docs of `peer.rs` equals ingest, and add the contract parity cases (`contracts/fixtures/`) from the app side (D19 point 4).
   `reconcile.rs` must learn the `held` result ("waiting for the operator" for the author's own sent entry); this branch does
   not touch it.
2. **Order**: the task text says "files sorted by path"; the actual ingest code sorts parsed changesets by
   `(created_at, changeset_id)` (paths only fix the read order). The app follows the code. Worth fixing in the contract text.
3. Own changesets are skipped by inbox folder name; a file of the same user from another PC (other folder name) is not
   skipped by folder but by author: `predict` also drops changesets whose author equals the current user (own edits from a
   second device are not shown as "by others"). Decision for the owner if they should be.
4. Only `set_value` is overlaid. A peer's `define_field`/`add_choices` is not shown, so a peer value for a field defined in a
   not-yet-published changeset is ignored (field unknown in the snapshot) - as decided.
5. The mark covers visible columns only; the count in the status bar counts cells over the whole snapshot, not rows in the
   current filter. The optional "click the status note to filter" was not built.
6. Compatibility (D19.5): nothing in the app's wire format changed (no changeset field), so 0.0.6 vs this build needs no
   `min_app_version` change from this branch.
