"""Python minisign implementation vs. the reference `minisign` CLI (both directions)."""
import shutil
import subprocess
from pathlib import Path

import pytest

from portal_sync.errors import ConfigurationError
from portal_sync.publishing import minisign, signing


def find_cli() -> str | None:
    found = shutil.which("minisign")
    if found:
        return found
    local = Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
    for candidate in local.glob("jedisct1.minisign*/**/x86_64/minisign.exe"):
        return str(candidate)
    return None


CLI = find_cli()
needs_cli = pytest.mark.skipif(CLI is None, reason="reference minisign CLI not installed")


@pytest.fixture
def pair():
    return minisign.generate_keypair()


def test_sign_and_verify_round_trip(pair):
    sig = signing.sign(pair, b"hello", "timestamp:1")
    assert signing.verify(pair.public_key_file(), b"hello", sig) == "timestamp:1"


def test_tampered_data_other_key_and_garbage_are_refused(pair):
    sig = signing.sign(pair, b"hello", "t")
    with pytest.raises(minisign.SignatureError):
        signing.verify(pair.public_key_file(), b"hellO", sig)
    other = minisign.generate_keypair()
    with pytest.raises(minisign.SignatureError):
        signing.verify(other.public_key_file(), b"hello", sig)
    with pytest.raises(minisign.SignatureError):
        signing.verify(pair.public_key_file(), b"hello", "garbage")


def test_trusted_comment_is_protected(pair):
    sig = signing.sign(pair, b"hello", "timestamp:1")
    forged = sig.replace("timestamp:1", "timestamp:2")
    with pytest.raises(minisign.SignatureError):
        signing.verify(pair.public_key_file(), b"hello", forged)


def test_key_files_round_trip_and_never_overwrite(tmp_path, pair):
    secret, public = tmp_path / "keys" / "minisign.key", tmp_path / "keys" / "minisign.pub"
    minisign.write_keypair(secret, public, pair)
    loaded = minisign.load_secret_key(secret)
    assert loaded == pair
    assert public.read_text(encoding="utf-8") == pair.public_key_file()
    with pytest.raises(ConfigurationError):
        minisign.write_keypair(secret, public, minisign.generate_keypair())
    assert minisign.load_secret_key(secret) == pair


def test_corrupt_secret_key_is_detected(tmp_path, pair):
    secret = tmp_path / "k.key"
    minisign.write_keypair(secret, tmp_path / "k.pub", pair)
    text = secret.read_text(encoding="utf-8")
    lines = text.splitlines()
    body = bytearray(__import__("base64").b64decode(lines[1]))
    body[100] ^= 0xFF
    lines[1] = __import__("base64").b64encode(bytes(body)).decode()
    secret.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(minisign.SignatureError):
        minisign.load_secret_key(secret)


@needs_cli
def test_cli_verifies_python_signature(tmp_path, pair):
    data = tmp_path / "manifest.json"
    data.write_bytes(b'{"seq": 1}')
    (tmp_path / "manifest.json.minisig").write_text(
        signing.sign(pair, data.read_bytes(), "timestamp:1"), encoding="utf-8", newline="\n"
    )
    (tmp_path / "pub.pub").write_text(pair.public_key_file(), encoding="utf-8", newline="\n")
    result = subprocess.run(
        [CLI, "-V", "-p", str(tmp_path / "pub.pub"), "-m", str(data)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@needs_cli
def test_python_verifies_cli_signature(tmp_path):
    secret, public = tmp_path / "ref.key", tmp_path / "ref.pub"
    generated = subprocess.run(
        # -E: minisign 2 generates post-quantum SLH-DSA keys by default; the app verifies Ed25519
        [CLI, "-G", "-E", "-W", "-p", str(public), "-s", str(secret)],
        capture_output=True, text=True, check=False,
    )
    assert generated.returncode == 0, generated.stdout + generated.stderr
    data = tmp_path / "latest.json"
    data.write_bytes(b'{"version": "0.0.2"}')
    signed = subprocess.run(
        [CLI, "-S", "-s", str(secret), "-x", str(tmp_path / "latest.json.minisig"),
         "-m", str(data), "-t", "trusted"],
        capture_output=True, text=True, check=False,
    )
    assert signed.returncode == 0, signed.stdout + signed.stderr
    sig = (tmp_path / "latest.json.minisig").read_text(encoding="utf-8")
    assert signing.verify(public.read_text(encoding="utf-8"), data.read_bytes(), sig) == "trusted"
    # and our loader can sign with the reference tool's unencrypted key
    loaded = minisign.load_secret_key(secret)
    assert loaded.public_key_base64() in public.read_text(encoding="utf-8")
    again = signing.sign(loaded, data.read_bytes(), "ours")
    (tmp_path / "again.minisig").write_text(again, encoding="utf-8", newline="\n")
    verified = subprocess.run(
        [CLI, "-V", "-p", str(public), "-m", str(data), "-x", str(tmp_path / "again.minisig")],
        capture_output=True, text=True, check=False,
    )
    assert verified.returncode == 0, verified.stdout + verified.stderr
