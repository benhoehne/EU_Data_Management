# Machine-local files (never in Git)

The repository is **public**. Everything below lives only on the machine that needs it and is
excluded by `.gitignore`. Moving it between development machines is a manual step.

| Path (relative to the repo) | What it is | Secret? | Move between machines? |
|---|---|---|---|
| `sync/runtime/config.toml` | Local configuration: organisation ID, portal URLs, shared-folder root, paths | Yes (organisation ID, local paths) | **Copy manually** (USB stick or password manager attachment, never e-mail/chat/Git), then adjust the paths. Or start from `sync/config.example.toml` and enter the organisation ID again |
| `sync/runtime/fields.toml` | Predefined user fields and dropdown values for `portal-sync fields apply` (template: `sync/fields.example.toml`) | Possibly (your own field names and values; `personal_for` holds a person's name) | Copy by hand with the config, or recreate from the example; the result lives in the master database anyway, so it is not needed to recover |
| `sync/runtime/teams.toml` | Teams, their members (names) and the fields they own, for `portal-sync teams apply` (template: `sync/teams.example.toml`) | Yes (names of people) | Copy by hand with the config, or recreate from the example; the result lives in the master database (and in every snapshot), so it is not needed to recover |
| `sync/runtime/keys/minisign.key` | **Private signing key**: signs the manifest and the release list | **Yes, the most critical file** | **Owner decision 2026-12-11: on both development machines (Windows and Mac); the owner moves it by hand** (password manager attachment or USB stick, never e-mail/chat/Git/shared folder; delete transfer copies). One backup in the password manager. The release itself is signed in CI from the secret `MINISIGN_KEY`, so the local copies are for local test signing and as backup. Never to other dev machines, the shared folder, GitHub or chat. If it is lost, every installed app must be reinstalled once. The matching *public* key (`explorer/src-tauri/pubkey/minisign.pub`) is committed on purpose and is not secret |
| `sync/runtime/database/portal.sqlite3` | The master database (business data) | Yes (business data) | **Do not copy for parallel use**: exactly one writer at a time (owner decision 2026-12-11: Mac or Windows, never both). It moves with `portal-sync handover export <file>` on the old machine (marks it handed over) and `portal-sync handover import <file>` on the new one, by USB or a private folder, never via the shared folder or Git (see `docs/operator-runbook.md`). Keep it on a local disk, never in the synced shared folder |
| `sync/runtime/backup/` | Database backups | Yes (business data) | Optional: copy to a safe location for disaster recovery |
| `sync/runtime/browser_profile/` | Persistent portal login session | **Yes** (live session) | **Never copy.** Log in again on each machine (`portal-sync auth login`) |
| `sync/runtime/export/`, `sync/runtime/discovery/`, `sync/runtime/reports/` | Generated Excel/CSV, recordings, run reports | Yes (real data) | No, regenerate |
| `sync/runtime/release-<version>/` | Output of `make_release.py`: installer copy, `latest.json`, `latest.json.minisig`, ready to attach to a GitHub Release | No (all of it becomes public) | No, regenerate; delete after publishing |
| `.venv/`, `explorer/target/`, `~/.cargo`, `~/.rustup` | Python environment, Rust build output, toolchain | No | No, rebuild: see `sync/README.md`; Rust via `rustup` (per-user) |
| `%APPDATA%\de.eudatamanagement.explorer\settings.json` (Windows), `~/Library/Application Support/…` (macOS) | The Explorer app's per-user settings (shared-folder root, user name) | No | No, set once in the app on each machine |
| `docs/hd_logo_*.png`, `docs/corporate_design-handbuch.pdf` | Universität Heidelberg logo files and the CD manual (Gestaltungshandbuch), reference for the design work | Not secret; the originals are **not ours to publish** (derived screen assets only, with notice): the logo is "ausschließlich für universitäre Zwecke" and its download is university-network only; the repo is public | Originals and manual stay local: copy by hand if needed on another machine. Committed (owner decision 2026-12-11): derived screen assets in `explorer/design/brand/` (see its `NOTICE.md`), the app icon, and the colour values (manual p. 10) in `explorer/ui/src/styles/tokens.css` |
| Shared-folder root path | Differs per machine (each user's OneDrive path) | Path may name internal sites | No, set once per machine (app and `portal-sync`) |

## Setting up another development machine

1. `git clone https://github.com/benhoehne/EU_Data_Management.git`
2. Python environment and `pip install -e "sync[dev]"` (see `sync/README.md`).
3. Copy `sync/runtime/config.toml` (or create it from `sync/config.example.toml`).
4. Only if this machine publishes: place the signing key in `sync/runtime/keys/`.
5. Only if this machine fetches from the portal: `portal-sync auth login`.
6. Rust toolchain and Node only if you work on `explorer/`.

## GitHub

No secret is needed in GitHub today: CI builds the installer but neither signs nor publishes.
The operator signs each release on their own machine (`sync/scripts/make_release.py`) and
attaches the files to a GitHub Release by hand, so a compromised GitHub account or workflow
cannot produce an update the apps accept: they trust only a `latest.json` signed with the key
that never leaves the operator machine. If release signing ever moves into CI, the private key
goes into a GitHub *Actions secret*, never into the repository, and that trade-off must be
decided explicitly (it makes the GitHub account part of the trusted base).

## What stays in Git although it looks sensitive

- `explorer/src-tauri/pubkey/minisign.pub`: public key, embedded in the app.
- Test fixtures in `sync/tests/fixtures/`: synthetic data only. Real exports must never be
  committed; `*.xlsx`, `*.csv` (outside the fixture folders), `*.sqlite*`, `*.har`, `*.key`,
  `*.pem`, `*.env`, `browser_profile/` and `portal_flow*.json` are ignored.
- Commit metadata (author name and e-mail) is public on GitHub; use GitHub's `noreply`
  address if you do not want the e-mail address visible.
