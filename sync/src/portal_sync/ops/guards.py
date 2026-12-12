"""Cycle phase 6: publish guards (plan A6). Any failure -> nothing is published.

All checks run on two LOCAL files (the new build and a local copy of the previous snapshot).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..errors import GuardError
from .build import published_table_names
from .contract import CONTRACT_SCHEMA_VERSION, PUBLISHED_TABLES, STRIPPED_COLUMNS


@dataclass
class GuardResult:
    name: str
    ok: bool
    detail: str = ""


def _open(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True)


def _tables(con) -> set[str]:
    return {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def run_guards(
    new_path: Path,
    previous_path: Path | None,
    *,
    shrink_ratio: float,
    size_tolerance: float,
    previous_size: int | None = None,
) -> list[GuardResult]:
    results: list[GuardResult] = []
    new = _open(new_path)
    prev = _open(previous_path) if previous_path else None
    try:
        results.append(_guard_integrity(new))
        results.append(_guard_whitelist(new))
        if prev is not None:
            results.append(_guard_user_values(prev, new))
            results.append(_guard_record_teams(prev, new))
            results.append(_guard_field_definitions(prev, new))
            results.append(_guard_counts(prev, new, shrink_ratio))
            results.append(_guard_version(prev, new))
            results.append(_guard_size(new_path, previous_size, size_tolerance))
    finally:
        new.close()
        if prev is not None:
            prev.close()
    return results


def raise_on_failure(results: list[GuardResult]) -> None:
    failed = [r for r in results if not r.ok]
    if failed:
        raise GuardError(
            "publish guards failed, nothing was published: "
            + "; ".join(f"[{r.name}] {r.detail}" for r in failed)
        )


def _guard_integrity(new) -> GuardResult:
    rows = new.execute("PRAGMA integrity_check").fetchall()
    version = new.execute("PRAGMA user_version").fetchone()[0]
    if rows != [("ok",)]:
        return GuardResult("4 integrity", False, f"integrity_check: {rows[:3]}")
    if version != CONTRACT_SCHEMA_VERSION:
        return GuardResult(
            "4 integrity", False, f"user_version {version} != contract {CONTRACT_SCHEMA_VERSION}"
        )
    return GuardResult("4 integrity", True, "integrity ok, user_version matches")


def _guard_whitelist(new) -> GuardResult:
    tables = _tables(new)
    extra = tables - published_table_names(tables)
    problems = []
    if extra:
        problems.append("tables outside the whitelist: " + ", ".join(sorted(extra)))
    missing = set(PUBLISHED_TABLES) - tables
    if missing:
        problems.append("contract tables missing: " + ", ".join(sorted(missing)))
    for table, columns in STRIPPED_COLUMNS.items():
        if table in tables:
            present = {r[1] for r in new.execute(f'PRAGMA table_info("{table}")')}
            bad = [c for c in columns if c in present]
            if bad:
                problems.append(f"{table} still has raw columns: {', '.join(bad)}")
    mode = new.execute("PRAGMA journal_mode").fetchone()[0]
    if mode != "delete":
        problems.append(f"journal_mode is {mode}, expected delete")
    return GuardResult("5 whitelist", not problems, "; ".join(problems) or "ok")


def _changed_keys(prev, new) -> set[tuple]:
    """Value keys a legitimate change may touch: edit_log rows added since the previous snapshot
    (append-only, so id > previous max), plus every entity touched by a merge/undo since."""
    allowed: set[tuple] = set()
    if "edit_log" in _tables(prev):
        prev_max = prev.execute("SELECT COALESCE(MAX(id), 0) FROM edit_log").fetchone()[0]
    else:
        prev_max = 0
    for etype, eid, fid in new.execute(
        "SELECT entity_type, entity_id, field_id FROM edit_log WHERE id > ?", (prev_max,)
    ):
        allowed.add((etype, eid, fid))
    prev_merges = {}
    if "merge_log" in _tables(prev):
        prev_merges = {r[0]: r[1] for r in prev.execute("SELECT id, undone_at FROM merge_log")}
    for mid, etype, survivor, merged, undone in new.execute(
        "SELECT id, entity_type, survivor_id, merged_id, undone_at FROM merge_log"
    ):
        if mid not in prev_merges or prev_merges[mid] != undone:
            allowed.add((etype, survivor, "*"))
            allowed.add((etype, merged, "*"))
    return allowed


def _guard_user_values(prev, new) -> GuardResult:
    if "entity_field_values" not in _tables(prev):
        return GuardResult("1 user values", True, "previous snapshot has no user values")
    allowed = _changed_keys(prev, new)
    new_rows = {
        (r[0], r[1], r[2]): (r[3], r[4])
        for r in new.execute(
            "SELECT entity_type, entity_id, field_id, value, value_version "
            "FROM entity_field_values"
        )
    }
    bad = []
    for etype, eid, fid, value, version in prev.execute(
        "SELECT entity_type, entity_id, field_id, value, value_version FROM entity_field_values"
    ):
        key = (etype, eid, fid)
        if (etype, eid, "*") in allowed or key in allowed:
            continue
        if new_rows.get(key) != (value, version):
            bad.append(f"{etype}/{eid}/{fid}: " + ("lost" if key not in new_rows else "changed"))
    if bad:
        return GuardResult(
            "1 user values", False,
            f"{len(bad)} user value(s) differ without a changeset: " + "; ".join(bad[:5]),
        )
    return GuardResult("1 user values", True, "all previous values present or changed by changeset")


def _guard_record_teams(prev, new) -> GuardResult:
    """Contract v1.8: no team assignment may vanish or change without an ``edit_log`` row for the
    record since the previous snapshot (or a merge/undo touching it)."""
    if "record_teams" not in _tables(prev):
        return GuardResult("1b team assignments", True, "previous snapshot has none")
    if "record_teams" not in _tables(new):
        return GuardResult("1b team assignments", False, "record_teams disappeared")
    allowed = _changed_keys(prev, new)
    new_rows = {(r[0], r[1]): (r[2], r[3]) for r in new.execute(
        "SELECT entity_type, entity_id, team_key, version FROM record_teams")}
    bad = []
    for etype, eid, team, version in prev.execute(
        "SELECT entity_type, entity_id, team_key, version FROM record_teams"
    ):
        if (etype, eid, None) in allowed or (etype, eid, "*") in allowed:
            continue
        if new_rows.get((etype, eid)) != (team, version):
            bad.append(f"{etype}/{eid}: " + ("lost" if (etype, eid) not in new_rows else "changed"))
    if bad:
        return GuardResult("1b team assignments", False,
                           f"{len(bad)} team assignment(s) differ without a change record: "
                           + "; ".join(bad[:5]))
    return GuardResult("1b team assignments", True, "all previous assignments present or changed "
                       "by a recorded change")


def _guard_field_definitions(prev, new) -> GuardResult:
    if "field_definitions" not in _tables(prev):
        return GuardResult("2 field definitions", True, "previous snapshot has none")
    old_ids = {r[0] for r in prev.execute("SELECT id FROM field_definitions")}
    new_ids = {r[0] for r in new.execute("SELECT id FROM field_definitions")}
    lost = old_ids - new_ids
    if lost:
        return GuardResult("2 field definitions", False,
                           f"{len(lost)} definition(s) disappeared (archiving keeps them)")
    # archiving is allowed to reduce the *active* count; un-archiving is not done by any op
    return GuardResult("2 field definitions", True, f"{len(new_ids)} definitions (was {len(old_ids)})")


def _guard_counts(prev, new, ratio: float) -> GuardResult:
    problems = []
    for table in ("proposals", "projects"):
        before = prev.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        after = new.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if before and after < before * ratio:
            problems.append(f"{table}: {before} -> {after} (below ratio {ratio})")
    return GuardResult("3 record counts", not problems, "; ".join(problems) or "ok")


def _guard_version(prev, new) -> GuardResult:
    before = prev.execute("PRAGMA user_version").fetchone()[0]
    after = new.execute("PRAGMA user_version").fetchone()[0]
    ok = after >= before
    return GuardResult("4b schema version", ok,
                       "ok" if ok else f"user_version would drop {before} -> {after}")


def _guard_size(new_path: Path, previous_size: int | None, tolerance: float) -> GuardResult:
    if not previous_size:
        return GuardResult("6 size", True, "no previous size")
    size = Path(new_path).stat().st_size
    low, high = previous_size * (1 - tolerance), previous_size * (1 + tolerance)
    ok = low <= size <= high
    return GuardResult(
        "6 size", ok,
        f"{size} bytes vs previous {previous_size} (allowed {int(low)}..{int(high)})",
    )
