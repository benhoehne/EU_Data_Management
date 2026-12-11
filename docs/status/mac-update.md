# mac-update: automatic app replacement on macOS

Branch `agent/mac-update`. macOS in-app update now replaces the bundle and restarts; the
signed-manifest pipeline (own verifier, `latest.json`, shared-folder fallback) is unchanged.

## What was done
- New `explorer-core/src/release/swap.rs` (platform-independent, tests in `swap/tests.rs`):
  `bundle_from_exe`, `check_replaceable` (translocation, read-only/unwritable parent),
  `extract_and_validate` (two-pass tar.gz: rejects `..`, absolute paths, links leaving the
  `.app`, hard links/special entries, more than one top-level entry, size > 2 GiB; then checks
  `CFBundleIdentifier` and `CFBundleShortVersionString` in the XML Info.plist), `strip_quarantine`
  (`/usr/bin/xattr -dr`, best effort, macOS only), `swap_bundles` (rename old to
  `.<name>.old-<uuid>`, rename new in, rollback on failure), `install_archive`, `cleanup_leftovers`.
- `update.rs`: macOS preflight before downloading, then download/verify (existing `stage`), install,
  detached `/bin/sh -c 'sleep 1; open -n <bundle>'`, `exit(0)`. Message "Installing - the app
  restarts in a moment." `install_update`/`InstallStarted` shape unchanged (`staged` = bundle
  path on macOS). `cleanup_after_update()` runs at startup on a thread.
- One line added to `lib.rs` setup: `update::cleanup_after_update();`.
- `SettingsWindow.svelte`: progress text while installing, buttons disabled until the app exits
  (re-enabled on error). No other UI files touched.
- Crates: `tar` (default features off, so no xattr crate) and `flate2` in explorer-core.
- Docs: `docs/windows-deployment.md` (per-OS update table and macOS preconditions).

## Tests
- `cargo test --workspace` (with python publisher): all green, 15 new swap tests (good archive,
  wrong id, wrong version, two apps/none, traversal, absolute, external links, hard link, garbage,
  swap ok, rollback, end-to-end + cleanup, bad archive keeps old app, translocation, unwritable,
  plist).
- `cargo fmt --check`, `cargo clippy --workspace --all-targets -D warnings`,
  `explorer/scripts/check_bundle_config.py`, `npm run check|test|build|test:e2e`: pass.
  Review screenshots reverted.

## Not done / open points
- **No real smoke test of a release build** (no second signed release exists to update to). The
  Windows branch of `launch()` was edited (signature only) but not compiled here (macOS host).
- Info.plist must be XML (Tauri emits XML); a binary plist is rejected with a clear message.
- Gatekeeper on the new bundle: not re-verified on a real update; the archive has no quarantine, so
  it should start without a prompt. Ad-hoc signature of the new bundle comes from the release build.
- If the process crashes between the two renames the app is missing until the user restores
  `.<name>.old-*` (extremely narrow window; same as other self-updaters without helper).
- 0.0.2/0.0.3 installs still use the Finder-reveal path; they need one manual update to a version
  with this code. Also, users who still have the app translocated or in the DMG must move it once.
- Follow-up question: `osascript` "with administrator privileges" would make `/Applications`
  installs updatable. Sensible but a separate step: it shows a password prompt per update and
  needs the swap to run as shell commands (mv) rather than Rust renames. Recommendation: not
  needed if the per-user `~/Applications` path is the documented install location (as it is).
- Localisation of the new strings is open (per task).

## Decisions for the owner
- Accept `~/Applications` (or any user-writable folder) as the supported macOS location, or
  commission the administrator-privileges follow-up.
