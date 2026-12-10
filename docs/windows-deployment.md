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

## 2. Releasing a version (operator routine)

The app updates itself from the **public GitHub Releases** of this repository, and first
installs come from the same page. **You sign; GitHub only stores files.** The private key stays
on your machine (`sync/runtime/keys/minisign.key`, see `docs/local-files.md`).

1. **Build the installer** with the GitHub Actions workflow *explorer* (Actions › explorer › Run
   workflow, enter the version, e.g. `0.0.2`). Download the artifact and unzip it with
   Explorer's *Extract all* (the file is named `EU-Data-Explorer_<version>_x64-setup.exe`).
2. **Sign:**

   ```powershell
   cd sync
   python scripts\make_release.py --version 0.0.2 `
     --windows "<path>\EU-Data-Explorer_0.0.2_x64-setup.exe" --notes "what changed"
   ```

   This writes `sync\runtime\release-0.0.2\` with the installer (safe ASCII name), `latest.json`
   and `latest.json.minisig`, and checks its own signature before it finishes.
3. **Publish:** GitHub › Releases › *Draft a new release*, tag `v0.0.2` (must equal the version),
   attach **all three files**, tick *Set as the latest release*, leave *pre-release* and *draft*
   off, publish. A draft or pre-release is invisible to the app.
4. **Check:** a running older app shows the update on the next start (or press *Check for
   update*); the first install is the installer from the Releases page.

The public key embedded in the app (`explorer/src-tauri/pubkey/minisign.pub`) must be the one
that matches `runtime/keys/minisign.key`; the app refuses everything signed with another key.

**Fallback channel (shared folder):** if users cannot reach GitHub (offline, proxy), the same
files can be placed in `<shared folder root>\EU-Data-Explorer\releases\` with
`python scripts\p0_publish_fixture.py "<shared folder root>" --seq <n> --release <version> --windows "<setup>"`.
The app uses it only when GitHub is unreachable.

### Testing an update before the first real release

The version of the app must be *lower* than the release you publish. Install 0.0.1 from an
earlier artifact, publish 0.0.2 as above (use a test tag such as `v0.0.2` and delete it after the
test; the app only looks at the latest non-draft, non-pre-release), then start the app.

**Never overwrite or lose `sync/runtime/keys/minisign.key`.** If it is lost, every installed app
must be reinstalled once (the embedded public key no longer matches anything the operator can
sign). Keep a copy in the password manager. The P0 key is a test key and is replaced by the
production key before the first real release; the production key is generated the same way and
the public key is committed to `explorer/src-tauri/pubkey/minisign.pub` in the same commit as
the build that embeds it.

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
| Install without admin prompt | ☐ | ☐ | ☐ (drag to `~/Applications`) |
| SmartScreen when the setup is started **from the OneDrive folder** | ☐ | ☐ | – |
| SmartScreen when the setup is **downloaded via browser** | **Done 2026-12-10 (dev machine, Win 11 24H2): blue SmartScreen warning, can be bypassed, install runs through without issue** (setup taken from the GitHub Actions artifact). Still to note: exact button wording / OS language, whether *More info* had to be clicked first, screenshot | – | – |
| Smart App Control (may block unsigned apps entirely). Record the state first: `(Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy').VerifiedAndReputablePolicyState` (0 off, 1 on, 2 evaluation) | **Off (0)** on the dev machine (Win 11 24H2, build 26100); owner states all devices here are the same (fleet default). Cannot block on our fleet → **not applicable, not a "pass"**; residual risk: private / freshly reset Windows 11 devices (see G-P0 note) | – | – |
| AppLocker/WDAC: app starts from `%LOCALAPPDATA%` | ☐ | ☐ | – |
| Defender: no detection of setup or app | ☐ | ☐ | – |
| WebView2 installed per user if missing | – | ☐ | – |
| Gatekeeper: "Open Anyway" path | – | – | ☐ |
| Shared folder path configurable, manifest + snapshot read | ☐ | ☐ | ☐ |
| Real operator-shaped path (umlaut, spaces, > 260 characters) works | ☐ | ☐ | ☐ |
| Changeset arrives on the operator laptop via OneDrive | ☐ | ☐ | ☐ |
| Update 0.0.1 → 0.0.2 from `releases/` without admin | ☐ | ☐ | ☐ |
| Update while the OneDrive file is "online-only" (Files On-Demand) | ☐ | ☐ | ☐ |
| Path length: open exported/staged files and the `inbox/` file from the **real** root (Explorer, Excel, OneDrive client, no errors). If this fails → use the short-root fallback (§6) | ☐ | – | ☐ |
| macOS: record the actual library path pattern (`~/Library/CloudStorage/OneDrive-…`) | – | – | ☐ |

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
