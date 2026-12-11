"""P0.2 static gate: the per-user, no-admin distribution settings must not drift.

Fails (exit 1) if tauri.conf.json asks for anything that would need administrator rights or
bundle HIG material. Pure standard library: runs in CI before the (slow) build.

    python explorer/scripts/check_bundle_config.py [path/to/tauri.conf.json]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / "src-tauri" / "tauri.conf.json"


def problems(config: dict) -> list[str]:
    found: list[str] = []
    bundle = config.get("bundle", {})
    nsis = bundle.get("windows", {}).get("nsis", {})
    if nsis.get("installMode") != "currentUser":
        found.append(
            f"bundle.windows.nsis.installMode must be 'currentUser' (is {nsis.get('installMode')!r});"
            " 'perMachine' and 'both' need administrator rights (decision D5)"
        )
    webview = bundle.get("windows", {}).get("webviewInstallMode", {})
    if webview.get("type") != "embedBootstrapper" or webview.get("silent") is not True:
        found.append(
            "bundle.windows.webviewInstallMode must be {type: embedBootstrapper, silent: true}"
            f" (is {webview!r}) (decision D6)"
        )
    targets = bundle.get("targets")
    if not isinstance(targets, list) or "msi" in targets or "wix" in targets:
        found.append(f"bundle.targets must be a list without 'msi' (is {targets!r}) (decision D5)")
    for forbidden in ("resources", "externalBin"):
        entries = bundle.get(forbidden)
        if entries and any("hig" in str(entry).lower() for entry in entries):
            found.append(f"bundle.{forbidden} must not contain Apple HIG material")
    identifier = config.get("identifier", "")
    if not identifier or identifier.endswith(".app"):
        found.append(f"identifier looks wrong: {identifier!r}")
    return found


_COMMAND = re.compile(r"#\[tauri::command\]\s*pub\s+(async\s+)?fn\s+(\w+)")


def blocking_in_sync_commands(rust_source: str) -> list[str]:
    """Synchronous Tauri commands run on the main thread; a ``blocking_*`` call (e.g. a dialog)
    there deadlocks the app on macOS (beachball when picking the folder, 2026-12-11)."""
    found = []
    matches = list(_COMMAND.finditer(rust_source))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(rust_source)
        if not m.group(1) and "blocking_" in rust_source[m.end():end]:
            found.append(f"command `{m.group(2)}` calls a blocking_* API but is not `async`"
                         " (synchronous commands run on the main thread: deadlock on macOS)")
    return found


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT
    issues = problems(json.loads(path.read_text(encoding="utf-8")))
    for rs in sorted((path.parent / "src").glob("*.rs")):
        issues += blocking_in_sync_commands(rs.read_text(encoding="utf-8"))
    for issue in issues:
        print(f"ERROR: {issue}")
    if not issues:
        print(f"OK: {path} - per-user NSIS, embedded WebView2 bootstrapper, no MSI,"
              " no blocking call in a synchronous command")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
