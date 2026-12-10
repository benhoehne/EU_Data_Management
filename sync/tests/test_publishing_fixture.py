import json
import sqlite3
from pathlib import Path

import pytest

from portal_sync.publishing import fixture, minisign, signing

LONG_ROOT = (
    "Universität Beispiel Team Library - General/02-External/6-2-Sharing Area/"
    "04-Advice/06-Funding/01-Coordination_Portal_Example/"
    + "Zusätzlicher Ordner mit langem Namen zur Prüfung der Pfadlänge Nummer 1/" * 2
)


@pytest.fixture
def pair():
    return minisign.generate_keypair()


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_manifest_snapshot_and_signature_are_consistent(tmp_path, pair):
    manifest = fixture.publish_snapshot(tmp_path, pair, 1, proposals=4, projects=2)
    base = tmp_path / fixture.SUBFOLDER
    on_disk = (base / "manifest.json").read_bytes()
    assert json.loads(on_disk) == manifest
    signing.verify(
        pair.public_key_file(), on_disk, (base / "manifest.json.minisig").read_text("utf-8")
    )
    snapshot = base / "snapshots" / manifest["snapshot"]
    sha, size = fixture.sha256_file(snapshot)
    assert (sha, size) == (manifest["sha256"], manifest["size"])
    connection = sqlite3.connect(f"file:{snapshot.as_posix()}?mode=ro", uri=True)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == 4
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    finally:
        connection.close()


def test_snapshots_are_immutable_and_sequence_advances(tmp_path, pair):
    first = fixture.publish_snapshot(tmp_path, pair, 1)
    second = fixture.publish_snapshot(tmp_path, pair, 2)
    snapshots = sorted(p.name for p in (tmp_path / fixture.SUBFOLDER / "snapshots").iterdir())
    assert snapshots == [first["snapshot"], second["snapshot"]]
    assert second["previous_seq"] == 1 and first["previous_seq"] is None


def test_no_temp_files_are_left_behind(tmp_path, pair):
    fixture.publish_snapshot(tmp_path, pair, 1)
    leftovers = [p for p in (tmp_path / fixture.SUBFOLDER).rglob("*") if p.name.endswith(".tmp")]
    assert leftovers == []


def test_release_list_is_signed_and_checksummed(tmp_path, pair):
    setup = tmp_path / "EU-Data-Explorer_0.0.2_x64-setup.exe"
    setup.write_bytes(b"MZ-fake-installer")
    latest = fixture.publish_release(
        tmp_path / "shared", pair, "0.0.2", {fixture.PLATFORM_WINDOWS: setup}, "notes"
    )
    releases = tmp_path / "shared" / fixture.SUBFOLDER / "releases"
    raw = (releases / "latest.json").read_bytes()
    signing.verify(pair.public_key_file(), raw, (releases / "latest.json.minisig").read_text("utf-8"))
    entry = latest["platforms"][fixture.PLATFORM_WINDOWS]
    assert fixture.sha256_file(releases / entry["file"]) == (entry["sha256"], entry["size"])


def test_works_on_unicode_path_longer_than_260_characters(tmp_path, pair):
    root = tmp_path / LONG_ROOT
    fixture.extended_path(root).mkdir(parents=True)
    manifest = fixture.publish_snapshot(root, pair, 1)
    extended = fixture.extended_path(root)
    snapshot = extended / fixture.SUBFOLDER / "snapshots" / manifest["snapshot"]
    assert len(str(snapshot)) > 260
    assert snapshot.is_file()
    assert read(extended / fixture.SUBFOLDER / "manifest.json")["seq"] == 1
