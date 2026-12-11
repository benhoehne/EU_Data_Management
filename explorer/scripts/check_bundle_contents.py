"""B7 content gate: a built bundle must carry no key material and no Apple HIG reference text.

    python -I explorer/scripts/check_bundle_contents.py <folder-or-file> [...]

Scan the folders that ship: the frontend build (`explorer/ui/dist`), the macOS `.app`, the
installed Windows program folder. (The NSIS setup itself is compressed, so scanning it proves
nothing - scan what it installs.) The public update key is meant to be embedded; only secret-key
markers count. Pure standard library; exit code 1 on any finding.
"""
from __future__ import annotations

import base64
import re
import sys
from pathlib import Path

SECRET_KEY_LENGTH = 158  # minisign secret key file body: 2+2+2+8+32 + 64 + 32 + 16 bytes
KEY_FILE_NAMES = re.compile(r"(\.key|\.pem|\.p12|\.pfx|\.minisign|\.secret|id_rsa|id_ed25519)$|^minisign\.key$", re.I)
# `untrusted comment: minisign secret key` / `... encrypted secret key` (public keys say "public key")
# (tight on purpose: compiled string literals sit back to back in a binary)
SECRET_COMMENT = re.compile(rb"untrusted comment: (?:minisign )?(?:encrypted )?secret key", re.I)
PEM_PRIVATE = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")
BASE64_BODY = re.compile(rb"RW[A-Za-z0-9+/]{200,230}={0,2}")
HIG_MARKER = b"developer.apple.com/design/human-interface-guidelines"
EXECUTABLE = re.compile(r"\.(exe|dll|dylib|so|node)$", re.I)
CHUNK = 32 * 1024 * 1024
OVERLAP = 1024  # a marker must not be missed at a chunk boundary


def _looks_like_secret_body(token: bytes) -> bool:
    try:
        return len(base64.b64decode(token, validate=True)) == SECRET_KEY_LENGTH
    except ValueError:
        return False


MAGIC = (b"MZ", b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa")


def _content_problems(path: Path, data: bytes, executable: bool) -> list[str]:
    found: list[str] = []
    if SECRET_COMMENT.search(data) or PEM_PRIVATE.search(data):
        found.append(f"{path}: contains a secret-key marker")
    elif any(_looks_like_secret_body(m.group()) for m in BASE64_BODY.finditer(data)):
        found.append(f"{path}: contains a base64 block the size of a minisign secret key")
    if HIG_MARKER in data and not executable:
        found.append(f"{path}: contains Apple HIG text")
    return found


def file_problems(path: Path) -> list[str]:
    found: list[str] = []
    posix = path.as_posix().lower()
    if KEY_FILE_NAMES.search(path.name):
        found.append(f"{path}: file name looks like key material")
    if "references/hig" in posix or "/.design-rules/" in posix:
        found.append(f"{path}: Apple HIG reference material must not ship")
    try:
        with path.open("rb") as handle:
            tail = b""
            executable = bool(EXECUTABLE.search(path.name))
            first = True
            while True:
                block = handle.read(CHUNK)
                if not block:
                    break
                if first:  # compiled programs embed library text; only resources are checked for HIG
                    executable = executable or block.startswith(MAGIC)
                    first = False
                data = tail + block
                tail = data[-OVERLAP:]
                found += _content_problems(path, data, executable)
    except OSError as error:
        return found + [f"{path}: cannot read ({error})"]
    return sorted(set(found))


def scan(roots: list[Path]) -> tuple[list[str], int]:
    problems: list[str] = []
    count = 0
    for root in roots:
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
        if not files:
            problems.append(f"{root}: nothing to scan (wrong path?)")
        for path in files:
            if not path.is_symlink():
                count += 1
                problems += file_problems(path)
    return problems, count


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: check_bundle_contents.py <folder-or-file> [...]")
        return 2
    problems, count = scan([Path(a) for a in argv[1:]])
    for problem in problems:
        print(f"ERROR: {problem}")
    if not problems:
        print(f"OK: {count} files scanned, no key material and no HIG content")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
