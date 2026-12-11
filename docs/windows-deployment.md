# Windows / macOS deployment – prototype P0 (unsigned, per user)

Status: prototype built and verified on the developer machine; **pilot matrix (P0.3) is open**.
Decision G-P0 (go / no-go for unsigned distribution) is made from the table in §4.

## 1. What the prototype is

`explorer/` is a minimal Tauri 2 app that proves four things on managed devices, before any UI
investment (plan §5):

1. choose the shared folder once (native folder dialog); works with the real operator path
   (non-ASCII `Universität`, spaces, > 260 characters),
2. read `manifest.json`, **verify its minisign signature**, copy the snapshot into a local
   cache, **verify SHA-256 and size**, open the local copy read-only, show the record counts,
3. write one test changeset to `inbox/<user>/` (temp file + rename),
4. update from the **public GitHub Releases** (signed `latest.json`, SHA-256 per installer),
   silent per-user, with the shared-folder `releases/` as fallback when GitHub is unreachable.

The app is **unsigned** (decision D8). The installer is a per-user NSIS setup
(`installMode: currentUser`, runs as the invoking user, no UAC prompt) and embeds the WebView2
bootstrapper (decision D6). Nothing is written to `Program Files` or `HKLM`.

## 2. Releasing a version (automated)

The app updates itself from the **public GitHub Releases** of this repository; first installs come
from the same page. The release is built, signed and published by `.github/workflows/release.yml`.

**To release:** merge to `main`, then

```powershell
git tag v0.0.2
git push origin v0.0.2
```

The workflow builds the Windows setup and the macOS app, then pauses at the environment *release*:
open Actions › release › *Review deployments* › approve. It then signs `latest.json` with the
production key, creates a draft release, attaches the installers, `latest.json` and
`latest.json.minisig`, and publishes it (latest, not pre-release). Release notes = the commit
subjects since the previous tag. A tag that is not on `main` is refused.

**Dry run:** Actions › release › *Run workflow* with a version: builds and signs, publishes nothing;
the signed files are a workflow artifact.

**One-time setup (owner):**
1. Install the GitHub CLI (`winget install GitHub.cli`, or the portable zip) and run `gh auth login`.
2. Settings › Environments › New environment `release`; tick *Required reviewers* and add yourself;
   restrict deployment to tags `v*`.
3. Store the production key as the environment secret (never paste it anywhere else):
   `gh secret set MINISIGN_KEY --env release < sync\runtime\keys\minisign.key`
4. Keep a copy of `minisign.key` in the password manager; protect the GitHub account with 2FA.
   The workflow fails if the key does not match `explorer/src-tauri/pubkey/minisign.pub`.

**Trust:** the app trusts only a `latest.json` signed with this key and an installer matching its
SHA-256 and size. Whoever can read the secret or approve the workflow can ship an update; that is why
the environment needs a reviewer. This is update signing, not Windows code signing (SmartScreen
warning stays, D8). Manual route (no CI): `python sync\scripts\make_release.py ...` still works.

**Fallback channel (shared folder):** if users cannot reach GitHub, the same files can be placed in
`<shared folder root>\EU-Data-Explorer\releases\` with
`python scripts\p0_publish_fixture.py "<shared folder root>" --seq <n> --release <version> --windows "<setup>"`.
The app uses it only when GitHub is unreachable.

### Testing an update before the first real release

The version of the app must be *lower* than the release you publish. Install 0.0.1 from an
earlier artifact, publish 0.0.2 as above (use a test tag such as `v0.0.2` and delete it after the
test; the app only looks at the latest non-draft, non-pre-release), then start the app.

**Never overwrite or lose `sync/runtime/keys/minisign.key`.** If it is lost, every installed app
must be reinstalled once (the embedded public key no longer matches anything the operator can
sign). Keep a copy in the password manager. The production key (id 8F30257548BD49F1) replaced the P0 test key on 2026-12-11; apps built with the
test key must be reinstalled once.

### How the in-app update installs (per OS)

| OS | What *Install update* does |
|---|---|
| Windows | runs the verified NSIS setup passively (`/S /UPDATE /R`), which closes the app, replaces the files and relaunches it |
| macOS | unpacks the verified `EU-Data-Explorer_<v>_universal.app.tar.gz` into a hidden folder next to the app, checks bundle id and version, renames the old app to `.<name>.old-<id>`, renames the new one into place (rollback if that fails), removes any quarantine flag and relaunches. The new app deletes the leftovers at startup |

macOS preconditions: the app must run from a folder the user can write to (for example
`~/Applications`). If it runs from the disk image or in a Gatekeeper-translocated location, the
update stops with "Move EU Data Explorer to Applications first". For that reason, after a first
install from the browser: move the app to `~/Applications`, start it once from there (this
clears the translocation), and later updates need no Finder work and no "Open Anyway" (the
archive is downloaded by the app, so it has no quarantine flag). Folders that need admin rights
(`/Applications` of a standard user) are not handled: the update shows the message only.

## 3. Install click-paths (to be completed from the pilot)

| OS | Steps | Notes |
|---|---|---|
| Windows 11 | download `EU-Data-Explorer_<version>_x64-setup.exe` from the **GitHub Releases page** → double-click → SmartScreen "Windows protected your PC": *Weitere Informationen* → *Trotzdem ausführen* (English: *More info* → *Run anyway*) → finish. Verified 2026-12-10: the warning can be bypassed and the install runs through | per-user, no admin prompt; the warning appears for every new version (new file hash) |
| macOS | open the `.dmg`, drag the app to `~/Applications` → first start: right-click › *Open*, or *System Settings › Privacy & Security › Open Anyway* | ad-hoc signed only |

## 4. Pilot matrix (P0.3) – to be filled in on managed devices

Each test with a **standard user without admin rights** on a **managed** device. Record the
result and attach a screenshot of every warning dialog.

The **Win 10 column is out of scope** (no Win 10 device left, Win 10 is out of support; decided
2026-12-10) - leave it blank. Only the "WebView2 installed per user if missing" row was specific
to it; Win 11 always has WebView2, so that setting is insurance that cannot be exercised.

| Check | Win 11 | Win 10 | macOS |
|---|---|---|---|
| Install without admin prompt | ☐ | ☐ | ◐ 2026-12-11: v0.0.2 `.dmg` installed by drag; done on the owner's **admin** account, standard-user run still open |
| SmartScreen when the setup is started **from the OneDrive folder** | ☐ | ☐ | – |
| SmartScreen when the setup is **downloaded via browser** | **Done 2026-12-10 (dev machine, Win 11 24H2): blue SmartScreen warning, can be bypassed, install runs through without issue** (setup taken from the GitHub Actions artifact). Still to note: exact button wording / OS language, whether *More info* had to be clicked first, screenshot | – | – |
| Smart App Control (may block unsigned apps entirely). Record the state first: `(Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy').VerifiedAndReputablePolicyState` (0 off, 1 on, 2 evaluation) | **Off (0)** on the dev machine (Win 11 24H2, build 26100); owner states all devices here are the same (fleet default). Cannot block on our fleet → **not applicable, not a "pass"**; residual risk: private / freshly reset Windows 11 devices (see G-P0 note) | – | – |
| AppLocker/WDAC: app starts from `%LOCALAPPDATA%` | ☐ | ☐ | – |
| Defender: no detection of setup or app | ☐ | ☐ | – |
| WebView2 installed per user if missing | – | ☐ | – |
| Gatekeeper: "Open Anyway" path | – | – | ✅ 2026-12-11 (v0.0.2, macOS 26): blocked on first start, opened via System Settings › Privacy & Security › *Open Anyway*, then starts normally |
| Shared folder path configurable, manifest + snapshot read | ☐ | ☐ | ✅ 2026-12-11 (local build with the dialog fix): folder chosen, signature + checksum verified, seq 2 (2040 proposals, 446 projects) opened read-only from the local cache. **v0.0.2 freezes in the folder dialog** (fixed in `bff4526`, ships in 0.0.3) |
| Real operator-shaped path (umlaut, spaces, > 260 characters) works | ☐ | ☐ | ☐ |
| Changeset arrives on the operator laptop via OneDrive | ☐ | ☐ | ◐ 2026-12-11: test changeset written to `inbox/<user>/` on the Mac; the Mac is also the operator, so the OneDrive round trip to another machine is still open |
| Update 0.0.1 → 0.0.2 from **GitHub Releases** without admin (and fallback to `releases/` when GitHub is unreachable) | ☐ | ☐ | ◐ 2026-12-11: update check found 0.0.2 on GitHub Releases with verified signature; install step and fallback still open (test 0.0.2 → 0.0.3) |
| Update while the OneDrive file is "online-only" (Files On-Demand) | ☐ | ☐ | ☐ |
| Path length: open exported/staged files and the `inbox/` file from the **real** root (Explorer, Excel, OneDrive client, no errors). If this fails → use the short-root fallback (§6) | ☐ | – | ☐ |
| macOS: record the actual library path pattern (`~/Library/CloudStorage/OneDrive-…`) | – | – | ✅ `~/Library/CloudStorage/OneDrive-<TenantName>/<folder>` – the tenant name contains an umlaut and no spaces/hyphen between words; worked as shared root |

### G-P0 decision

**Smart App Control:** Off on every device of our fleet (owner statement, 2026-12-10), so it
does not block the pilot. Residual risk: a user on a private or freshly reset Windows 11 device
with SAC On gets a hard block without "Run anyway". Handling: the user guide tells such users to
use a managed device; if that happens often, take the signing fallback (Azure Trusted Signing).
It is a documented limitation of the unsigned distribution, not a gateway criterion.

- **Go:** all checks pass, or only a one-time *More info → Run anyway* / *Open Anyway* is needed.
- **No-go fallbacks (in order of effort):** IT allow rule by hash or path → Azure Trusted Signing
  → central deployment via Intune (add an MSI target) → Apple Developer ID for macOS.

## 5. What is already verified without devices

| Property | Where |
|---|---|
| Per-user NSIS, no MSI, embedded WebView2 bootstrapper | `explorer/scripts/check_bundle_config.py` (CI gate + `sync/tests/test_bundle_config_gate.py`) |
| Setup requests `asInvoker`; install/start/uninstall touch only the user profile and `HKCU` | CI job *installers* (`check_installer.ps1`) |
| Wrong signature on manifest / release list → refused; old cache kept | `explorer-core` unit tests |
| Checksum / size mismatch → refused, partial file deleted, old cache kept | `explorer-core` unit tests |
| Replayed older (validly signed) manifest → refused | `explorer-core` unit tests |
| Python publisher ⇄ Rust verifier ⇄ reference `minisign` CLI agree | `sync/tests/test_minisign.py`, `explorer-core/tests/python_publisher.rs` |
| The app writes only below `inbox/<user>/` | `explorer-core/tests/shared_folder.rs` |
| Unicode path with spaces, > 260 characters | `explorer-core/tests/shared_folder.rs`, `sync/tests/test_publishing_fixture.py` |

## 6. Fallback: short shared root

Measured with the real operator root (154 characters): snapshot file 205, installer 217, a
changeset with a 40-character user name 260 characters. If the path-length row in §4 fails:

1. In the operator's own OneDrive create a short folder, e.g. `…\OneDrive - Universität
   Heidelberg\Shares\EU_Data` (63 characters), and move the `EU-Data-Explorer` folder into it.
2. Share it with the users; each user adds it as a shortcut to their OneDrive.
3. Every machine (operator `portal-sync` config and each app's *Choose folder…*) points to the
   new root. No code change, no re-installation.
4. Take the owner's / IT's view first: the folder belongs to one person's account. Optionally set
   `snapshots/` and `releases/` read-only for users and only `inbox/` writable; the signatures
   stay as the second line of defence.
