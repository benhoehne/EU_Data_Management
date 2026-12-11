# Steps for the Mac (admin machine)

Two development machines: **Windows** (no admin rights: no `gh`, no installers that need elevation)
and **Mac** (admin). This list collects what has to be done on the Mac. Tick items and add new ones
as they come up; agents append here instead of editing `progress.md`.

## 1. Activate the automated release (blocks the first release)

- [x] `gh` installed and logged in (Mac, 2026-12-11).
- [x] Repo pulled, submodule initialised.
- [x] Environment `release` created 2026-12-11 with the owner as required reviewer
      (`prevent_self_review: false`, because the owner both triggers and approves) and deployment
      policies `main` (branch) and `v*` (tag). The earlier one-line command in this file turned on
      custom policies without adding any, which would have blocked every deployment. For reference:
      ```bash
      gh api -X PUT repos/benhoehne/EU_Data_Management/environments/release --input - <<'JSON'
      {"reviewers":[{"type":"User","id":29248203}],"prevent_self_review":false,
       "deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}
      JSON
      gh api -X POST repos/benhoehne/EU_Data_Management/environments/release/deployment-branch-policies -f name=main -f type=branch
      gh api -X POST repos/benhoehne/EU_Data_Management/environments/release/deployment-branch-policies -f name='v*' -f type=tag
      ```
- [x] `minisign.key` copied to the Mac (`sync/runtime/keys/`, git-ignored).
- [ ] **Owner** stores the key as environment secret (agents never touch key material):
      `gh secret set MINISIGN_KEY --env release < sync/runtime/keys/minisign.key`.
- [ ] Back up `minisign.key` in the password manager; enable 2FA on the GitHub account.
- [ ] Dry run: `gh workflow run release.yml -f version=0.0.2` (from `main`). The sign job waits for
      approval in Actions even in a dry run. Then download the artifact `signed-release-0.0.2`
      (`gh run download <run-id> -n signed-release-0.0.2`) and verify `latest.json.minisig`
      against `explorer/src-tauri/pubkey/minisign.pub`.
- [ ] Only after asking: `git tag v0.0.2 && git push origin v0.0.2`, approve in Actions.

## 2. P0.3 pilot checks on macOS (plan §5, `docs/windows-deployment.md` §4)

- [ ] Install the `.dmg` from the CI artifact / release: drag to `~/Applications`.
- [ ] Gatekeeper: *Open Anyway* path; screenshot.
- [ ] Shared folder path pattern (`~/Library/CloudStorage/OneDrive-…`), manifest + snapshot read.
- [ ] Update 0.0.1 → 0.0.2 from GitHub Releases (macOS: stage + reveal in Finder in P0).
- [ ] Record the results in `docs/windows-deployment.md` §4.

## 3. Mac development setup (needed from B1 on)

- [x] Rust via `rustup` (stable 1.100.1, targets aarch64 + x86_64), Node 24, Xcode (2026-12-11).
- [x] Python 3.11 venv (2026-12-11): `python3.11 -m venv .venv && .venv/bin/pip install -e "sync[dev,browser]" cryptography`.
- [ ] `sync/runtime/` is machine-local: nothing to copy unless you also run `portal-sync` here
      (the master database has exactly one writer, see `docs/local-files.md`).

## Which machine does what

| Task | Machine |
|---|---|
| `portal-sync cycle --fetch` (portal login, master DB, publish) | Windows (operator) until decided otherwise |
| Release (tag, approval) | any machine with `git`; approval in the browser |
| `gh` based admin tasks | Mac |
| macOS builds/tests | CI; manual P0.3/G8 checks on the Mac |
