"""``portal-sync release mirror <version>`` (plan D7 fallback channel, A6).

Copies the assets of a published GitHub release (``latest.json``, ``latest.json.minisig`` and the
installers it lists) into ``<root>/EU-Data-Explorer/releases/`` - exactly the layout the app's
fallback reader (``explorer-core/src/release.rs``) expects: ``releases/latest.json``,
``releases/latest.json.minisig`` and ``releases/<file>`` with a safe ASCII name.

Nothing is trusted from the download: ``latest.json`` must carry a valid minisign signature of the
public key embedded in the app, and every installer must match the sha256 and size inside it.  All
checks run on local staging files; only when everything holds is the shared folder written
(installers first, ``latest.json`` and then its signature last, each atomically).  Any problem
raises ``ReleaseMirrorError`` before the first shared write.  Nothing is ever deleted.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..config import AppConfig, resolve_local_path
from ..errors import ConfigurationError, ReleaseMirrorError
from ..publishing import signing
from ..publishing.files import atomic_write, sha256_file
from ..publishing.minisign import SignatureError, load_secret_key
from ..publishing.release import SAFE_NAME, VERSION
from .handover import ensure_not_handed_over, guard_not_stale
from .layout import SharedLayout, require_root
from .lock import FileLock

GITHUB = "https://github.com"
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9._-]+$")
MAX_LATEST = 1 << 20
MAX_INSTALLER = 1 << 30
LATEST, SIGNATURE = "latest.json", "latest.json.minisig"

Fetcher = Callable[[str, Path, int], None]  # (url, destination file, max bytes)


def default_public_key_path() -> Path:
    return Path(__file__).resolve().parents[4] / "explorer/src-tauri/pubkey/minisign.pub"


def http_fetch(url: str, dest: Path, max_bytes: int) -> None:
    if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise ReleaseMirrorError(f"refusing non-https download URL: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "portal-sync"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, open(dest, "wb") as out:
            total = 0
            for chunk in iter(lambda: response.read(1 << 20), b""):
                total += len(chunk)
                if total > max_bytes:
                    raise ReleaseMirrorError(f"{url}: larger than {max_bytes} bytes; aborted")
                out.write(chunk)
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise ReleaseMirrorError(f"download failed: {url}: {exc}") from exc


@dataclass
class MirrorResult:
    version: str
    dry_run: bool
    files: list[str] = field(default_factory=list)  # names that were (or would be) written
    unchanged: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)


def _stage(source_dir: Path | None, base_url: str, name: str, staging: Path, limit: int,
           fetcher: Fetcher) -> Path:
    dest = staging / name
    if source_dir is not None:
        src = source_dir / name
        if not src.is_file():
            raise ReleaseMirrorError(f"{src} not found in --from directory")
        if src.stat().st_size > limit:
            raise ReleaseMirrorError(f"{src}: larger than {limit} bytes")
        shutil.copyfile(src, dest)
    else:
        fetcher(f"{base_url}/{name}", dest, limit)
    return dest


def verify_release(public_key_text: str, version: str, staging: Path, source_dir: Path | None,
                   base_url: str, fetcher: Fetcher) -> dict:
    """Stage and verify everything locally; returns the parsed ``latest.json``."""
    latest_path = _stage(source_dir, base_url, LATEST, staging, MAX_LATEST, fetcher)
    sig_path = _stage(source_dir, base_url, SIGNATURE, staging, MAX_LATEST, fetcher)
    data = latest_path.read_bytes()
    try:
        signing.verify(public_key_text, data, sig_path.read_text(encoding="utf-8"))
    except (SignatureError, UnicodeDecodeError) as exc:
        raise ReleaseMirrorError(
            f"latest.json signature is NOT valid for the key embedded in the app ({exc}); "
            "nothing was written") from exc
    try:
        latest = json.loads(data)
        listed = latest["platforms"]
        assert latest["format_version"] == 1 and isinstance(listed, dict) and listed
        assert isinstance(latest["version"], str)
    except (ValueError, KeyError, AssertionError, TypeError) as exc:
        raise ReleaseMirrorError(f"latest.json is malformed or has an unknown format: {exc!r}") from exc
    if latest["version"] != version:
        raise ReleaseMirrorError(
            f"latest.json says version {latest['version']}, but {version} was requested; "
            "nothing was written")
    for platform, entry in sorted(listed.items()):
        try:
            name, sha, size = entry["file"], entry["sha256"], entry["size"]
        except (KeyError, TypeError) as exc:
            raise ReleaseMirrorError(f"latest.json: platform {platform} is incomplete") from exc
        if not isinstance(name, str) or not SAFE_NAME.match(name) or name in (LATEST, SIGNATURE):
            raise ReleaseMirrorError(f"latest.json: unsafe file name {name!r} for {platform}")
        staged = _stage(source_dir, base_url, name, staging, MAX_INSTALLER, fetcher)
        digest, actual = sha256_file(staged)
        if actual != size or digest != sha:
            raise ReleaseMirrorError(
                f"{name}: size/sha256 do not match latest.json (size {actual} vs {size}, "
                f"sha256 {digest} vs {sha}); nothing was written")
    return latest


def _version_key(version: str) -> tuple:
    core, _, pre = version.partition("-")
    return tuple(int(p) for p in core.split(".")), pre == "", pre


def _copy_atomic(src: Path, dest: Path) -> None:
    atomic_write(dest, src.read_bytes())


def mirror_release(
    cfg: AppConfig,
    version: str,
    *,
    source_dir: Path | None = None,
    repo: str | None = None,
    base_url: str | None = None,
    public_key_text: str | None = None,
    dry_run: bool = False,
    fetcher: Fetcher | None = None,
    lock_path: Path | None = None,
    work_root: Path | None = None,
) -> MirrorResult:
    if cfg.shared is None:
        raise ConfigurationError("[shared] section missing in the config (see config.example.toml)")
    version = version.removeprefix("v")
    if not VERSION.match(version):
        raise ReleaseMirrorError(f"not a semantic version: {version!r}")
    repo = repo or cfg.shared.releases_repo
    if base_url is None:
        if not REPO_RE.match(repo):
            raise ConfigurationError(f"releases repository must look like owner/name: {repo!r}")
        base_url = f"{GITHUB}/{repo}/releases/download/v{version}"
    if public_key_text is None:
        key_file = default_public_key_path()
        if not key_file.is_file():
            raise ConfigurationError(
                f"public key of the app not found: {key_file}; pass --public-key <file>")
        public_key_text = key_file.read_text(encoding="utf-8")
    layout = SharedLayout(cfg.shared.root_path(), cfg.shared.subfolder)
    releases = layout.base / "releases"
    result = MirrorResult(version, dry_run)
    with FileLock(lock_path or resolve_local_path("runtime/cycle.lock")):
        master = cfg.database_path()
        ensure_not_handed_over(master)  # exit 36
        if master.is_file():
            guard_not_stale(master, layout, load_secret_key(cfg.shared.signing_key_path()))  # 35
        require_root(layout)
        work_root = work_root or resolve_local_path("runtime/tmp")
        work_root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix="mirror-", dir=work_root))
        try:
            latest = verify_release(public_key_text, version, staging, source_dir, base_url,
                                    fetcher or http_fetch)
            result.lines.append(
                f"verified: signature of latest.json ok, {len(latest['platforms'])} installer(s) "
                "match sha256 and size")
            current = releases / LATEST
            if current.is_file():
                try:
                    have = json.loads(current.read_bytes())["version"]
                    if _version_key(have) > _version_key(version):
                        raise ReleaseMirrorError(
                            f"releases/ already offers {have}, newer than {version}; "
                            "not downgrading the fallback channel")
                except (ValueError, KeyError, TypeError):
                    result.lines.append("note: existing releases/latest.json unreadable; replacing it")
            names = [e["file"] for _, e in sorted(latest["platforms"].items())] + [LATEST, SIGNATURE]
            for name in names:
                target = releases / name
                same = target.is_file() and target.read_bytes() == (staging / name).read_bytes()
                (result.unchanged if same else result.files).append(name)
            if not dry_run:
                # installers first, the signed list last: the app never sees a list whose
                # installer is missing; a half-synced pair fails verification and is retried.
                for name in names:
                    if name in result.files:
                        _copy_atomic(staging / name, releases / name)
            verb = "would write" if dry_run else "wrote"
            result.lines.append(f"{verb} into {releases}: " + (", ".join(result.files) or "nothing"))
            if result.unchanged:
                result.lines.append("already identical: " + ", ".join(result.unchanged))
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return result


__all__ = ["MirrorResult", "default_public_key_path", "http_fetch", "mirror_release"]
