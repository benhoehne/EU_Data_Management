# Steps for the Mac (admin machine)

Two development machines: **Windows** (no admin rights: no `gh`, no installers that need elevation)
and **Mac** (admin). This list collects what has to be done on the Mac. Tick items and add new ones
as they come up; agents append here instead of editing `progress.md`.

## 1. Activate the automated release (blocks the first release)

- [ ] `brew install gh`, then `gh auth login` (browser login, scope `repo`).
- [ ] Clone/pull the repo: `git pull` (needs commit `24d0b2d` or later).
- [ ] Create the environment `release` (GitHub › Settings › Environments) with yourself as
      required reviewer; restrict deployment to `main` and tags `v*`:
      `gh api -X PUT repos/benhoehne/EU_Data_Management/environments/release -f 'deployment_branch_policy[protected_branches]=false' -f 'deployment_branch_policy[custom_branch_policies]=true'`
      (or in the web UI; the CLI call does not add the reviewer, do that in the UI).
- [ ] Store the signing key as environment secret `MINISIGN_KEY`. The key file is on the
      Windows machine (`sync/runtime/keys/minisign.key`) and is to be on both machines (owner
      moves it by hand, see `docs/local-files.md`). Set the secret from either machine:
      `gh secret set MINISIGN_KEY --env release < sync/runtime/keys/minisign.key` (Mac), or paste
      it in the web UI (Settings › Environments › release › Add secret; works on Windows too).
- [ ] Back up `minisign.key` in the password manager; enable 2FA on the GitHub account.
- [ ] Run the workflow *release* manually with version `0.0.2`, publish off (dry run), check the
      signed artifact.
- [ ] Then `git tag v0.0.2 && git push origin v0.0.2`, approve in Actions.

## 2. P0.3 pilot checks on macOS (plan §5, `docs/windows-deployment.md` §4)

- [ ] Install the `.dmg` from the CI artifact / release: drag to `~/Applications`.
- [ ] Gatekeeper: *Open Anyway* path; screenshot.
- [ ] Shared folder path pattern (`~/Library/CloudStorage/OneDrive-…`), manifest + snapshot read.
- [ ] Update 0.0.1 → 0.0.2 from GitHub Releases (macOS: stage + reveal in Finder in P0).
- [ ] Record the results in `docs/windows-deployment.md` §4.

## 3. Mac development setup (needed from B1 on)

- [ ] Rust via `rustup`, Node 18+ (`brew install node`), Xcode command line tools.
- [ ] Python 3.11 venv: `python3.11 -m venv .venv && .venv/bin/pip install -e "sync[dev,browser]" cryptography`.
- [ ] `sync/runtime/` is machine-local: nothing to copy unless you also run `portal-sync` here
      (the master database has exactly one writer, see `docs/local-files.md`).

## Which machine does what

| Task | Machine |
|---|---|
| `portal-sync cycle --fetch` (portal login, master DB, publish) | Windows (operator) until decided otherwise |
| Release (tag, approval) | any machine with `git`; approval in the browser |
| `gh` based admin tasks | Mac |
| macOS builds/tests | CI; manual P0.3/G8 checks on the Mac |
