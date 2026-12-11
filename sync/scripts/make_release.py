"""Sign a release for the EU Data Explorer and prepare the files for GitHub Releases.

    python scripts/make_release.py --version 0.0.2 --windows "EU Data Explorer_0.0.2_x64-setup.exe"
        [--macos EU-Data-Explorer.app.tar.gz] [--notes "what changed"] [--out runtime/release-0.0.2]

The signing key is read from runtime/keys/minisign.key (git-ignored, never leaves this machine).
The script writes, into --out:

    EU-Data-Explorer_<version>_x64-setup.exe   (renamed to a safe ASCII name)
    latest.json  and  latest.json.minisig      (signed with your key)

and prints what to do next. Nothing is uploaded: attaching the files is a deliberate manual step.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from portal_sync.config import resolve_local_path
from portal_sync.publishing import fixture, minisign
from portal_sync.publishing.release import build_release_files

REPO_RELEASES = "https://github.com/benhoehne/EU_Data_Management/releases"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--version", required=True, help="semantic version, e.g. 0.0.2")
    parser.add_argument("--windows", type=Path, help="Windows NSIS setup.exe")
    parser.add_argument("--macos", type=Path, help="macOS app.tar.gz")
    parser.add_argument("--notes", default="", help="short release notes shown in the app")
    parser.add_argument("--key", type=Path, default=resolve_local_path("runtime/keys/minisign.key"))
    parser.add_argument("--out", type=Path, help="default: runtime/release-<version>")
    parser.add_argument(
        "--expect-public",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "explorer/src-tauri/pubkey/minisign.pub",
        help="public key embedded in the app; signing fails if the secret key does not match it",
    )
    args = parser.parse_args(argv)

    installers: dict[str, Path] = {}
    if args.windows:
        installers[fixture.PLATFORM_WINDOWS] = args.windows
    if args.macos:
        installers[fixture.PLATFORM_MACOS] = args.macos
    if not installers:
        parser.error("give --windows and/or --macos")
    if not args.key.is_file():
        parser.error(f"signing key not found: {args.key} (see docs/local-files.md)")

    pair = minisign.load_secret_key(args.key)
    # The key must be the one embedded in the app, otherwise no installed app accepts the release.
    if args.expect_public.is_file():
        embedded = args.expect_public.read_text(encoding="utf-8").strip().splitlines()[-1].strip()
        if embedded != pair.public_key_base64():
            parser.error(
                f"signing key {pair.key_id} does not match the public key embedded in the app "
                f"({args.expect_public}); refusing to sign"
            )
    out = args.out or resolve_local_path(f"runtime/release-{args.version}")
    latest = build_release_files(out, pair, args.version, installers, args.notes)

    print(f"signed with key {pair.key_id}; files in {out}:")
    for path in sorted(out.iterdir()):
        print(f"  {path.name}  ({path.stat().st_size} bytes)")
    print(
        f"\nNext: open {REPO_RELEASES}/new, tag v{args.version}, attach ALL files above "
        "(installer, latest.json, latest.json.minisig), then publish."
        "\nIt must not be a pre-release or a draft, otherwise the app does not see it."
        f"\nPlatforms in the list: {', '.join(sorted(latest['platforms']))}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
