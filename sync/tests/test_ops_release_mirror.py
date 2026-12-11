"""``release mirror`` (D7 fallback): verify a GitHub release, then copy it into releases/."""
import functools
import hashlib
import http.server
import json
import threading
from pathlib import Path

import pytest
from ops_support import tree_digest
from test_ops_handover import export, machine_b
from test_ops_publish import cycle, touch_master
from typer.testing import CliRunner

from portal_sync.cli import app
from portal_sync.errors import HandedOverError, ReleaseMirrorError, StaleMasterError
from portal_sync.ops.release_mirror import mirror_release
from portal_sync.publishing import fixture, minisign, signing
from portal_sync.publishing.release import build_release_files

WIN = b"MZ synthetic windows installer"
MAC = b"synthetic mac app tarball"


@pytest.fixture
def app_key():
    """The key 'embedded in the app' (synthetic); the shared-folder key is a different one."""
    return minisign.generate_keypair()


def make_release(tmp_path, pair, version="0.0.2", name="rel"):
    src = tmp_path / "in"
    src.mkdir(exist_ok=True)
    (src / "win.exe").write_bytes(WIN)
    (src / "mac.tgz").write_bytes(MAC)
    out = tmp_path / name
    build_release_files(out, pair, version, {fixture.PLATFORM_WINDOWS: src / "win.exe",
                                             fixture.PLATFORM_MACOS: src / "mac.tgz"}, "notes")
    return out


def releases(env) -> Path:
    return env.layout.base / "releases"


def mirror(env, app_key, source, version="0.0.2", **kw):
    return mirror_release(env.cfg, version, source_dir=source, public_key_text=app_key.public_key_file(),
                          lock_path=env.tmp / "cycle.lock", work_root=env.tmp / "work", **kw)


def test_mirror_from_dir_writes_the_layout_the_app_reads(env, app_key, tmp_path):
    rel = make_release(tmp_path, app_key)
    result = mirror(env, app_key, rel)
    names = sorted(p.name for p in releases(env).iterdir())
    assert names == sorted(p.name for p in rel.iterdir())
    assert set(result.files) == set(names)
    latest = json.loads((releases(env) / "latest.json").read_bytes())
    # the app's fallback reader: verify releases/latest.json with the key, then file below releases/
    signing.verify(app_key.public_key_file(), (releases(env) / "latest.json").read_bytes(),
                   (releases(env) / "latest.json.minisig").read_text())
    for entry in latest["platforms"].values():
        data = (releases(env) / entry["file"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"] and len(data) == entry["size"]
    assert not [p for p in releases(env).iterdir() if p.name.startswith(".")]  # no temp leftovers
    again = mirror(env, app_key, rel)  # idempotent
    assert again.files == [] and len(again.unchanged) == 4


def test_dry_run_writes_nothing(env, app_key, tmp_path):
    rel = make_release(tmp_path, app_key)
    before = tree_digest(env.layout.root)
    result = mirror(env, app_key, rel, dry_run=True)
    assert result.files and tree_digest(env.layout.root) == before
    assert not releases(env).exists()


@pytest.mark.parametrize("tamper", ["signature", "list", "installer", "size", "missing", "version"])
def test_any_mismatch_refuses_and_writes_nothing(env, app_key, tmp_path, tamper):
    rel = make_release(tmp_path, app_key)
    latest_path = rel / "latest.json"
    if tamper == "signature":  # signed by somebody else
        other = make_release(tmp_path, minisign.generate_keypair(), name="other")
        (rel / "latest.json.minisig").write_bytes((other / "latest.json.minisig").read_bytes())
    elif tamper == "list":
        latest_path.write_bytes(latest_path.read_bytes().replace(b"notes", b"hacked"))
    elif tamper == "installer":
        (rel / "EU-Data-Explorer_0.0.2_x64-setup.exe").write_bytes(WIN[:-1] + b"!")
    elif tamper == "size":
        (rel / "EU-Data-Explorer_0.0.2_x64-setup.exe").write_bytes(WIN + b"x")
    elif tamper == "missing":
        (rel / "EU-Data-Explorer_0.0.2_universal.app.tar.gz").unlink()
    before = tree_digest(env.layout.root)
    version = "0.0.3" if tamper == "version" else "0.0.2"
    with pytest.raises(ReleaseMirrorError):
        mirror(env, app_key, rel, version=version)
    assert tree_digest(env.layout.root) == before
    assert not (releases(env)).exists()


def test_unsafe_file_name_in_signed_list_is_refused(env, app_key, tmp_path):
    from portal_sync.publishing.files import write_signed

    rel = tmp_path / "evil"
    rel.mkdir()
    doc = {"format_version": 1, "version": "0.0.2", "notes": "", "pub_date": "x",
           "platforms": {fixture.PLATFORM_WINDOWS: {"file": "../x.exe", "sha256": "0", "size": 1}}}
    write_signed(rel / "latest.json", doc, app_key, "version:0.0.2")
    with pytest.raises(ReleaseMirrorError, match="unsafe"):
        mirror(env, app_key, rel)


def test_does_not_downgrade_the_fallback_channel(env, app_key, tmp_path):
    mirror(env, app_key, make_release(tmp_path, app_key, "0.0.3", "r3"), version="0.0.3")
    before = tree_digest(env.layout.root)
    with pytest.raises(ReleaseMirrorError, match="downgrad"):
        mirror(env, app_key, make_release(tmp_path, app_key, "0.0.2", "r2"))
    assert tree_digest(env.layout.root) == before


def test_guards_handed_over_and_stale_master(env, app_key, tmp_path):
    rel = make_release(tmp_path, app_key)
    assert cycle(env).exit_code == 0
    b = machine_b(env)
    import shutil

    shutil.copy(env.master, b.master)
    touch_master(env, "A moved on")
    assert cycle(env).exit_code == 0  # shared folder is now ahead of B
    with pytest.raises(StaleMasterError):
        mirror_release(b.cfg, "0.0.2", source_dir=rel, public_key_text=app_key.public_key_file(),
                       lock_path=b.tmp / "cycle.lock", work_root=b.tmp / "work")
    assert not releases(env).exists()
    export(env)  # A hands over
    with pytest.raises(HandedOverError):
        mirror(env, app_key, rel)
    assert not releases(env).exists()


def test_download_from_local_http_server(env, app_key, tmp_path):
    rel = make_release(tmp_path, app_key)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(rel))
    handler.log_message = lambda *a, **k: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        mirror(env, app_key, None, base_url=base)
        assert (releases(env) / "latest.json").read_bytes() == (rel / "latest.json").read_bytes()
        # a 404 (release not published / wrong version) refuses cleanly
        (rel / "latest.json").unlink()
        (releases(env) / "latest.json").unlink()
        with pytest.raises(ReleaseMirrorError, match="download failed"):
            mirror(env, app_key, None, base_url=base)
    finally:
        server.shutdown()


def test_default_url_is_plain_release_download_without_api(env, app_key):
    seen = []

    def fetcher(url, dest, limit):
        seen.append(url)
        raise ReleaseMirrorError("stop")

    with pytest.raises(ReleaseMirrorError):
        mirror_release(env.cfg, "v0.0.2", public_key_text=app_key.public_key_file(), fetcher=fetcher,
                       lock_path=env.tmp / "cycle.lock", work_root=env.tmp / "work")
    repo = env.cfg.shared.releases_repo
    assert seen == [f"https://github.com/{repo}/releases/download/v0.0.2/latest.json"]


def test_cli_release_mirror(env, app_key, tmp_path):
    rel = make_release(tmp_path, app_key)
    key = tmp_path / "app.pub"
    key.write_text(app_key.public_key_file())
    config = tmp_path / "config.toml"
    config.write_text(
        '[portal]\norganisation_id = "SYNTH_ORG"\n'
        f'[database]\npath = "{env.master.as_posix()}"\n'
        f'[shared]\nroot = "{Path(env.cfg.shared.root).as_posix()}"\n'
        f'signing_key = "{(tmp_path / "keys" / "minisign.key").as_posix()}"\n', encoding="utf-8")
    runner = CliRunner()
    res = runner.invoke(app, ["release", "mirror", "0.0.2", "--from", str(rel),
                              "--public-key", str(key), "--dry-run", "--config", str(config)])
    assert res.exit_code == 0 and "DRY RUN" in res.output and not releases(env).exists()
    res = runner.invoke(app, ["release", "mirror", "0.0.2", "--from", str(rel),
                              "--public-key", str(key), "--config", str(config)])
    assert res.exit_code == 0 and (releases(env) / "latest.json").is_file(), res.output
    res = runner.invoke(app, ["release", "mirror", "9.9.9", "--from", str(rel),
                              "--public-key", str(key), "--config", str(config)])
    assert res.exit_code == 38
