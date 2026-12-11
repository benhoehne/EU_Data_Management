# ops-backlog (sync-ops)

## Done
- `portal-sync release mirror <version> [--from DIR] [--repo owner/name] [--public-key FILE] [--dry-run]`
  (`sync/src/portal_sync/ops/release_mirror.py`). Plain `github.com/<repo>/releases/download/v<version>/<file>`
  URLs, no token, no API. Verifies the `latest.json` signature against the app's embedded public key and
  sha256 + size of every listed installer, in local staging, before the first shared write. Writes
  `releases/<installers>`, then `latest.json`, then `latest.json.minisig` (atomic each), the layout read by
  `explorer-core/src/release.rs`. Refuses (exit 38, nothing written) on any mismatch, wrong version,
  unsafe file name, downgrade of an existing `releases/latest.json`. Guards: handed-over (36), stale master (35),
  cycle lock. New config value `[shared].releases_repo` (default `benhoehne/EU_Data_Management`).
- `portal-sync status` starts with operator role (active / handed over at ... by host ...) and last published seq
  vs shared manifest seq plus verdict.
- Cycle report: details are indented under their phase (guard lines under phase 6); exit codes unchanged.
- Runbook updated (status, report sample, release mirror, exit code 38).

## Tests
`tests/test_ops_release_mirror.py` (synthetic keys/installers, `--from`, local HTTP server, tamper matrix,
downgrade, handed-over/stale, CLI), additions in `tests/test_ops_handover.py` (status, report layout).

## Open points
- The handover log records the exporting host, not the target machine, so status says "by host", not "to".
- `release mirror` needs `[shared].signing_key` only for the stale-master comparison.
- The public key default is resolved relative to the repo checkout (`explorer/src-tauri/pubkey/minisign.pub`);
  a machine without the checkout passes `--public-key`.
- Real-network download is untested (no network in tests).
