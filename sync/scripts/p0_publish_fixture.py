"""Prototype P0: create a signed test shared folder for the EU Data Explorer prototype.

    python scripts/p0_publish_fixture.py TARGET_DIR [--seq N] [--new-key]
        [--release VERSION --windows SETUP.exe [--macos APP.tar.gz]]

* TARGET_DIR stands in for the shared folder root; everything is written to
  TARGET_DIR/EU-Data-Explorer/ (synthetic data only, never the master database).
* The signing key lives in runtime/keys/ (git-ignored, created on first use). The matching
  public key is printed and written to TARGET_DIR/EU-Data-Explorer/minisign.pub so that it can
  be embedded in the app build (explorer/src-tauri/pubkey/minisign.pub).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from portal_sync.config import resolve_local_path
from portal_sync.publishing import fixture, minisign


def load_or_create_key(secret: Path, public: Path) -> minisign.KeyPair:
    if secret.exists():
        return minisign.load_secret_key(secret)
    pair = minisign.generate_keypair()
    minisign.write_keypair(secret, public, pair)
    print(f"created new signing key {pair.key_id}: {secret}")
    return pair


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("target", type=Path)
    parser.add_argument("--seq", type=int, default=1, help="snapshot sequence number")
    parser.add_argument("--proposals", type=int, default=5)
    parser.add_argument("--projects", type=int, default=3)
    parser.add_argument("--key-dir", type=Path, default=resolve_local_path("runtime/keys"))
    parser.add_argument("--release", metavar="VERSION", help="also publish a release")
    parser.add_argument("--windows", type=Path, help="Windows NSIS setup.exe for --release")
    parser.add_argument("--macos", type=Path, help="macOS app.tar.gz for --release")
    parser.add_argument("--notes", default="")
    args = parser.parse_args(argv)

    pair = load_or_create_key(args.key_dir / "minisign.key", args.key_dir / "minisign.pub")
    root = args.target
    root.mkdir(parents=True, exist_ok=True)

    manifest = fixture.publish_snapshot(
        root, pair, args.seq, proposals=args.proposals, projects=args.projects
    )
    print(f"published snapshot seq={manifest['seq']} {manifest['snapshot']}")

    if args.release:
        installers: dict[str, Path] = {}
        if args.windows:
            installers[fixture.PLATFORM_WINDOWS] = args.windows
        if args.macos:
            installers[fixture.PLATFORM_MACOS] = args.macos
        if not installers:
            parser.error("--release needs --windows and/or --macos")
        latest = fixture.publish_release(root, pair, args.release, installers, args.notes)
        print(f"published release {latest['version']}: {', '.join(sorted(latest['platforms']))}")

    public_copy = root / fixture.SUBFOLDER / "minisign.pub"
    public_copy.write_text(pair.public_key_file(), encoding="utf-8", newline="\n")
    print(f"public key ({pair.key_id}): {pair.public_key_base64()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
