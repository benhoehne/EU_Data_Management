"""Operator guards for every command that writes (or reads) the master database.

One order, shared by ``cycle``/``publish``/``fields apply``/``teams apply`` and all other
master-writing commands (``import-json``, ``fetch``, ``export excel``, ``db rebuild-partners``,
``matches ...``): handed over (36) -> schema behind (2, `portal-sync db upgrade`) -> shared folder
ahead of this master (35).  None of them migrates silently.  Read-only commands use
:func:`guard_master_read` (handed over + schema) and must open the database read-only.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ..config import AppConfig
from ..errors import ConfigurationError
from .handover import _shared_pair, ensure_not_handed_over, guard_not_stale
from .schema import ensure_schema_current


def guard_master_write(cfg: AppConfig, *, note: Callable[[str], None] | None = None) -> Path:
    """Run guards 36 -> 2 -> 35 on the configured master; returns its path.

    ``note`` receives the one-line "stale check skipped" message when [shared] or the signing key
    is not available (the check cannot run, the command goes on).
    """
    master = cfg.database_path()
    if not master.is_file():
        raise ConfigurationError(
            f"master database not found: {master} (run `portal-sync db upgrade` to create it)")
    ensure_not_handed_over(master)  # exit 36
    ensure_schema_current(master)  # exit 2: `portal-sync db upgrade` first
    layout, pair, why = _shared_pair(cfg)
    if layout is None:
        if note is not None:
            note(f"note: stale-master check skipped ({why})")
    else:
        guard_not_stale(master, layout, pair)  # exit 35
    return master


def guard_master_read(cfg: AppConfig) -> Path:
    """Guards for read-only commands: handed over (36) and schema (2); never migrates."""
    master = cfg.database_path()
    if not master.is_file():
        raise ConfigurationError(
            f"master database not found: {master} (run `portal-sync db upgrade` to create it)")
    ensure_not_handed_over(master)
    ensure_schema_current(master)
    return master
