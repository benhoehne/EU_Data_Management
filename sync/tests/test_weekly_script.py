"""``sync/scripts/weekly.sh`` against a throw-away copy of the tool (synthetic data only).

The script is copied into a temp "repo" together with a copy of ``src/`` so that every file it
or portal-sync writes (``runtime/``, locks, backups, reports) lands in the temp dir; the config
has absolute paths into the temp dir, so the owner's real master is never touched.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from alembic import command
from ops_support import make_env

SYNC = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(
    BASH is None or sys.platform == "win32", reason="weekly.sh needs bash (macOS/Linux)")


class Setup:
    def __init__(self, tmp: Path, env):
        self.repo = tmp / "repo"
        self.sync = self.repo / "sync"
        (self.sync / "scripts").mkdir(parents=True)
        shutil.copy(SYNC / "scripts" / "weekly.sh", self.sync / "scripts" / "weekly.sh")
        shutil.copytree(SYNC / "src", self.sync / "src", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(SYNC / "pyproject.toml", self.sync / "pyproject.toml")
        shutil.copytree(SYNC.parent / "contracts", self.repo / "contracts",
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.env = env
        self.runtime = tmp / "weekly-runtime"
        self.config = tmp / "config.toml"
        self.config.write_text(
            '[portal]\norganisation_id = "SYNTH_ORG"\n'
            f'[database]\npath = "{env.master.as_posix()}"\n'
            f'[shared]\nroot = "{Path(env.cfg.shared.root).as_posix()}"\n'
            f'signing_key = "{Path(env.cfg.shared.signing_key).as_posix()}"\n'
            'size_tolerance = 0.5\n', encoding="utf-8")
        self.bin = tmp / "portal-sync-test"
        self.bin.write_text(
            f'#!/bin/sh\nPYTHONPATH="{self.sync / "src"}" exec "{sys.executable}" '
            "-c 'from portal_sync.cli import app; app()' \"$@\"\n")
        self.bin.chmod(self.bin.stat().st_mode | stat.S_IEXEC)

    def run(self, *args: str, stdin: str = "", bin_: Path | None = None):
        env = {k: v for k, v in os.environ.items() if k != "PORTAL_SYNC_CONFIG"}
        env.update(PORTAL_SYNC_BIN=str(bin_ or self.bin), WEEKLY_RUNTIME_DIR=str(self.runtime))
        return subprocess.run(
            [BASH, str(self.sync / "scripts" / "weekly.sh"), *args], input=stdin, text=True,
            capture_output=True, env=env, timeout=240, check=False)

    def logs(self) -> list[Path]:
        return sorted((self.runtime / "reports").glob("weekly-*.log"))


@pytest.fixture
def setup(tmp_path, fixture_db):
    return Setup(tmp_path, make_env(tmp_path, fixture_db))


def make_behind(setup: Setup) -> None:
    from portal_sync.persistence import database

    setup.env.master.unlink()
    engine = database.make_engine(setup.env.master)
    command.upgrade(database._alembic_config(engine), "head-1")
    engine.dispose()


def test_no_fetch_run_publishes_and_logs(setup):
    result = setup.run("--no-fetch", "--yes", "--config", str(setup.config))
    out = result.stdout + result.stderr
    assert result.returncode == 0, out
    assert "published seq" in out and "Weekly run finished." in out
    assert "held conflicts open: 0" in out
    logs = setup.logs()
    assert len(logs) == 1
    text = logs[0].read_text(encoding="utf-8")
    assert "== b. doctor ==" in text and "published seq" in text and "Weekly run finished." in text
    assert (setup.env.layout.manifest).is_file()
    # a second run with nothing new is fine as well
    assert setup.run("--no-fetch", "--config", str(setup.config)).returncode == 0
    assert len(setup.logs()) == 2


def test_schema_behind_declined_changes_nothing(setup):
    make_behind(setup)
    before = setup.env.master.read_bytes()
    result = setup.run("--no-fetch", "--config", str(setup.config), stdin="\n")
    out = result.stdout + result.stderr
    assert result.returncode == 66, out
    assert "Apply database update now? [y/N]" in out and "->" in out
    assert setup.env.master.read_bytes() == before
    assert not list((setup.runtime / "backup").glob("*"))


def test_schema_behind_yes_backs_up_then_upgrades(setup):
    make_behind(setup)
    result = setup.run("--no-fetch", "--yes", "--config", str(setup.config))
    out = result.stdout + result.stderr
    assert result.returncode == 0, out
    assert "upgraded schema from" in out
    backups = list((setup.runtime / "backup").glob("pre-upgrade-*.sqlite3"))
    assert len(backups) == 1
    assert "published seq" in out


def test_schema_behind_answer_yes_interactively(setup):
    make_behind(setup)
    result = setup.run("--no-fetch", "--config", str(setup.config), stdin="y\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "upgraded schema from" in result.stdout


def test_failing_step_stops_with_exit_code_meaning(setup):
    # shared folder gone -> cycle preflight problem
    shutil.rmtree(setup.env.layout.root)
    result = setup.run("--no-fetch", "--yes", "--config", str(setup.config))
    out = result.stdout + result.stderr
    assert result.returncode in (30, 2), out
    assert f"exit code {result.returncode}" in out and "STOPPED at step" in out
    assert "Weekly run finished." not in out
    assert "STOPPED" in setup.logs()[0].read_text(encoding="utf-8")


def test_usage_and_local_problems(setup):
    assert setup.run("--bogus").returncode == 64
    assert setup.run("--config", str(setup.config), bin_=setup.repo / "nope").returncode == 65
    assert setup.run("--config", str(setup.repo / "missing.toml")).returncode == 65


def test_pull_refused_with_local_changes(setup):
    repo = setup.repo
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    (repo / "tracked.txt").write_text("a")
    subprocess.run([*git, "add", "tracked.txt"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    (repo / "tracked.txt").write_text("b")
    result = setup.run("--pull", "--no-fetch", "--yes", "--config", str(setup.config))
    assert result.returncode == 65
    assert "local changes" in result.stdout
    assert not (setup.env.layout.manifest).exists()


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck not installed")
def test_shellcheck():
    done = subprocess.run(["shellcheck", str(SYNC / "scripts" / "weekly.sh")],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout
