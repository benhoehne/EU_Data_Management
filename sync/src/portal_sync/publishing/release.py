"""Build the signed release files for GitHub Releases (primary update channel, decision D7).

Signing happens in release.yml (key = secret of the protected environment "release") or on the operator machine.
This module only builds the files to attach to a release:

    EU-Data-Explorer_<version>_x64-setup.exe     the installer, under a safe ASCII name
    latest.json                                  signed list (version, per-platform file+sha256+size)
    latest.json.minisig                          detached minisign signature of latest.json

Why renaming: the CI build is called ``EU Data Explorer_0.0.2_x64-setup.exe``. GitHub rewrites
special characters in asset names (spaces become dots), the signed list would then name a file
that does not exist, and the app refuses file names outside ``[A-Za-z0-9._-]`` on purpose.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from . import signing
from .files import PLATFORM_MACOS, PLATFORM_WINDOWS, now_iso, sha256_file, write_signed
from .minisign import KeyPair

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
VERSION = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")

_SUFFIX = {
    PLATFORM_WINDOWS: "x64-setup.exe",
    PLATFORM_MACOS: "universal.app.tar.gz",
}


def safe_installer_name(version: str, platform: str) -> str:
    if not VERSION.match(version):
        raise ValueError(f"not a semantic version: {version!r}")
    if platform not in _SUFFIX:
        raise ValueError(f"unknown platform: {platform!r}")
    name = f"EU-Data-Explorer_{version}_{_SUFFIX[platform]}"
    assert SAFE_NAME.match(name), name
    return name


def build_release_files(
    out_dir: Path,
    pair: KeyPair,
    version: str,
    installers: dict[str, Path],
    notes: str = "",
    pub_date: str | None = None,
) -> dict:
    """Write the installer copies, ``latest.json`` and ``latest.json.minisig`` into ``out_dir``.

    Verifies its own output with the public key before returning, so a broken signature can
    never be uploaded. Returns the ``latest.json`` document.
    """
    if not installers:
        raise ValueError("at least one installer is required")
    out_dir.mkdir(parents=True, exist_ok=True)
    platforms: dict[str, dict] = {}
    for platform, source in sorted(installers.items()):
        if not source.is_file():
            raise FileNotFoundError(f"installer not found: {source}")
        name = safe_installer_name(version, platform)
        target = out_dir / name
        shutil.copyfile(source, target)
        sha, size = sha256_file(target)
        platforms[platform] = {"file": name, "sha256": sha, "size": size}
    latest = {
        "format_version": 1,
        "version": version,
        "notes": notes,
        "pub_date": pub_date or now_iso(),
        "platforms": platforms,
    }
    path = out_dir / "latest.json"
    write_signed(path, latest, pair, f"version:{version}")
    signing.verify(
        pair.public_key_file(),
        path.read_bytes(),
        path.with_name(path.name + ".minisig").read_text(encoding="utf-8"),
    )
    return latest
