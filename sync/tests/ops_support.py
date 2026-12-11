"""Shared helpers for the A6/A8 tests (synthetic data only)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from portal_sync.config import AppConfig
from portal_sync.ops.layout import SharedLayout
from portal_sync.publishing import minisign
from portal_sync.publishing.fixture import extended_path

BUILDER = Path(__file__).resolve().parents[2] / "contracts" / "fixtures" / "build_fixture_db.py"


def load_builder():
    spec = importlib.util.spec_from_file_location("build_fixture_db", BUILDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cs_id(n: int) -> str:
    return f"01900000-0000-7000-8000-{n:012d}"


@dataclass
class Env:
    cfg: AppConfig
    layout: SharedLayout
    master: Path
    pair: minisign.KeyPair
    tmp: Path
    builder: object

    @property
    def public(self) -> str:
        return self.pair.public_key_file()

    def uid(self, name: str) -> str:
        return self.builder.uid(name)

    def kwargs(self, **extra) -> dict:
        """Keyword arguments that keep every local side effect inside tmp."""
        base = {
            "lock_path": self.tmp / "cycle.lock", "archive_dir": self.tmp / "changesets",
            "backup_dir": self.tmp / "backup", "work_root": self.tmp / "work",
        }
        base.update(extra)
        return base

    def write_changeset(self, n: int, operations: list, *, author="carol", user=None,
                        created="2026-04-01T10:00:00Z", name=None, **over) -> Path:
        doc = {
            "changeset_id": cs_id(n), "format_version": 1, "author": author,
            "created_at": created, "app_version": "0.1.0", "base_snapshot_seq": 1,
            "operations": operations,
        }
        doc.update(over)
        folder = self.layout.inbox / (user or author)
        os.makedirs(folder, exist_ok=True)
        path = folder / (name or f"{cs_id(n)}.json")
        path.write_bytes(json.dumps(doc).encode("utf-8"))
        return path

    def db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.master)


def make_env(tmp_path: Path, fixture_db: Path, root: Path | None = None, **shared) -> Env:
    builder = load_builder()
    master = tmp_path / "master" / "portal.sqlite3"
    master.parent.mkdir(parents=True)
    shutil.copy(fixture_db, master)
    pair = minisign.generate_keypair()
    key = tmp_path / "keys" / "minisign.key"
    minisign.write_keypair(key, tmp_path / "keys" / "minisign.pub", pair)
    root = root or (tmp_path / "shared")
    os.makedirs(extended_path(root), exist_ok=True)
    cfg = AppConfig.model_validate({
        "portal": {"organisation_id": "SYNTH_ORG"},
        "database": {"path": str(master)},
        "shared": {"root": str(root), "signing_key": str(key), "size_tolerance": 0.5, **shared},
    })
    layout = SharedLayout(root, cfg.shared.subfolder)
    return Env(cfg, layout, master, pair, tmp_path, builder)


def tree_digest(root: Path) -> dict[str, str]:
    result = {}
    base = extended_path(root)
    for folder, _dirs, names in os.walk(base):
        for name in names:
            path = Path(folder) / name
            result[str(path.relative_to(base))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def file_sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
