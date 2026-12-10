"""Release files for GitHub Releases: safe names, signed list, self-verification."""
import json
import re

import pytest

from portal_sync.publishing import files, fixture, minisign, signing
from portal_sync.publishing.release import build_release_files, safe_installer_name

SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")  # the same rule the Rust app enforces


@pytest.fixture
def pair():
    return minisign.generate_keypair()


def make_installer(tmp_path, name="EU Data Explorer_0.0.2_x64-setup.exe", data=b"MZ-installer"):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_installer_names_are_safe_ascii_whatever_the_build_called_the_file(tmp_path, pair):
    source = make_installer(tmp_path)  # the CI file name contains spaces
    assert " " in source.name
    out = tmp_path / "out"
    latest = build_release_files(out, pair, "0.0.2", {fixture.PLATFORM_WINDOWS: source})
    entry = latest["platforms"][fixture.PLATFORM_WINDOWS]
    assert SAFE.match(entry["file"]), entry["file"]
    assert entry["file"] == "EU-Data-Explorer_0.0.2_x64-setup.exe"
    assert (out / entry["file"]).read_bytes() == source.read_bytes()


def test_list_is_signed_and_matches_the_files(tmp_path, pair):
    source = make_installer(tmp_path, data=b"installer bytes")
    out = tmp_path / "out"
    latest = build_release_files(
        out, pair, "0.0.2", {fixture.PLATFORM_WINDOWS: source}, notes="fixes"
    )
    raw = (out / "latest.json").read_bytes()
    assert json.loads(raw) == latest
    trusted = signing.verify(
        pair.public_key_file(), raw, (out / "latest.json.minisig").read_text("utf-8")
    )
    assert trusted == "version:0.0.2"
    entry = latest["platforms"][fixture.PLATFORM_WINDOWS]
    assert files.sha256_file(out / entry["file"]) == (entry["sha256"], entry["size"])
    assert latest["notes"] == "fixes" and latest["format_version"] == 1


def test_signature_of_another_key_does_not_verify(tmp_path, pair):
    out = tmp_path / "out"
    build_release_files(out, pair, "0.0.2", {fixture.PLATFORM_WINDOWS: make_installer(tmp_path)})
    other = minisign.generate_keypair()
    with pytest.raises(minisign.SignatureError):
        signing.verify(
            other.public_key_file(),
            (out / "latest.json").read_bytes(),
            (out / "latest.json.minisig").read_text("utf-8"),
        )


@pytest.mark.parametrize("bad", ["", "1", "1.2", "v1.2.3", "1.2.3 ", "../1.2.3", "1.2.3/../x"])
def test_bad_versions_are_rejected(bad):
    with pytest.raises(ValueError):
        safe_installer_name(bad, fixture.PLATFORM_WINDOWS)


def test_unknown_platform_and_missing_inputs_are_rejected(tmp_path, pair):
    with pytest.raises(ValueError):
        safe_installer_name("0.0.2", "linux-x86_64")
    with pytest.raises(ValueError):
        build_release_files(tmp_path / "o", pair, "0.0.2", {})
    with pytest.raises(FileNotFoundError):
        build_release_files(
            tmp_path / "o", pair, "0.0.2", {fixture.PLATFORM_WINDOWS: tmp_path / "missing.exe"}
        )


def test_prerelease_versions_are_allowed_in_names(tmp_path, pair):
    name = safe_installer_name("1.0.0-rc.1", fixture.PLATFORM_WINDOWS)
    assert SAFE.match(name)


def test_shared_folder_release_uses_the_same_safe_names(tmp_path, pair):
    source = make_installer(tmp_path)
    latest = fixture.publish_release(
        tmp_path / "shared", pair, "0.0.2", {fixture.PLATFORM_WINDOWS: source}
    )
    entry = latest["platforms"][fixture.PLATFORM_WINDOWS]
    assert SAFE.match(entry["file"])
    on_disk = fixture.extended_path(tmp_path / "shared") / fixture.SUBFOLDER / "releases"
    assert (on_disk / entry["file"]).is_file()
