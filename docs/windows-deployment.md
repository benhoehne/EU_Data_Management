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
4. update from `releases/latest.json` (signed, SHA-256 per installer), silent per-user.

The app is **unsigned** (decision D8). The installer is a per-user NSIS setup
(`installMode: currentUser`, runs as the invoking user, no UAC prompt) and embeds the WebView2
bootstrapper (decision D6). Nothing is written to `Program Files` or `HKLM`.

## 2. Preparing a test run

On the operator laptop (needs `sync/` set up, see `sync/README.md`):

```powershell
cd sync
# 1. once: creates the signing key in sync/runtime/keys/ (git-ignored) and prints the public key
python scripts\p0_publish_fixture.py "<shared folder root>" --seq 1
# 2. the public key printed there must equal explorer/src-tauri/pubkey/minisign.pub
#    (the app refuses everything signed with any other key)
```

Build the installers with the GitHub Actions workflow **explorer** (Actions › explorer › Run
workflow, version `0.0.1`; run it again with `0.0.2` for the update test) and download the
artifacts. Then publish the update:

```powershell
python scripts\p0_publish_fixture.py "<shared folder root>" --seq 2 `
  --release 0.0.2 --windows "<path>\EU Data Explorer_0.0.2_x64-setup.exe"
```

**Never overwrite or lose `sync/runtime/keys/minisign.key`.** If it is lost, every installed app
must be reinstalled once (the embedded public key no longer matches anything the operator can
sign). Keep a copy in the password manager. The P0 key is a test key and is replaced by the
production key before the first real release; the production key is generated the same way and
the public key is committed to `explorer/src-tauri/pubkey/minisign.pub` in the same commit as
the build that embeds it.

## 3. Install click-paths (to be completed from the pilot)

| OS | Steps | Notes |
|---|---|---|
| Windows 10/11 | double-click `…-setup.exe` → (SmartScreen: *More info* → *Run anyway* if shown) → finish | per-user, no admin prompt expected |
| macOS | open the `.dmg`, drag the app to `~/Applications` → first start: right-click › *Open*, or *System Settings › Privacy & Security › Open Anyway* | ad-hoc signed only |

## 4. Pilot matrix (P0.3) – to be filled in on managed devices

Each test with a **standard user without admin rights** on a **managed** device. Record the
result and attach a screenshot of every warning dialog.

| Check | Win 11 | Win 10 | macOS |
|---|---|---|---|
| Install without admin prompt | ☐ | ☐ | ☐ (drag to `~/Applications`) |
| SmartScreen when the setup is started **from the OneDrive folder** | ☐ | ☐ | – |
| SmartScreen when the setup is **downloaded via browser** | ☐ | ☐ | – |
| Smart App Control (may block unsigned apps entirely) | ☐ | – | – |
| AppLocker/WDAC: app starts from `%LOCALAPPDATA%` | ☐ | ☐ | – |
| Defender: no detection of setup or app | ☐ | ☐ | – |
| WebView2 installed per user if missing | – | ☐ | – |
| Gatekeeper: "Open Anyway" path | – | – | ☐ |
| Shared folder path configurable, manifest + snapshot read | ☐ | ☐ | ☐ |
| Real operator-shaped path (umlaut, spaces, > 260 characters) works | ☐ | ☐ | ☐ |
| Changeset arrives on the operator laptop via OneDrive | ☐ | ☐ | ☐ |
| Update 0.0.1 → 0.0.2 from `releases/` without admin | ☐ | ☐ | ☐ |
| Update while the OneDrive file is "online-only" (Files On-Demand) | ☐ | ☐ | ☐ |
| macOS: record the actual library path pattern (`~/Library/CloudStorage/OneDrive-…`) | – | – | ☐ |

### G-P0 decision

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
