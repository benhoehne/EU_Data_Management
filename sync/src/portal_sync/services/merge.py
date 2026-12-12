"""Reversible record merges (step A3).

A merge never deletes a business record: the absorbed record gets ``merged_into`` and is
hidden by default.  Everything needed to restore the previous state exactly is stored in
``merge_log.detail_json``.  Functions flush but never commit; the caller owns the transaction.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..persistence.models import EditLog, MergeLog, new_id, utc_now_iso

TABLES = {"proposal": "proposals", "project": "projects"}
_VALUE_COLS = "value, value_version, updated_by, updated_at"


class MatchConflict(Exception):
    """A decision cannot be applied (stale state); the caller reports it as a conflict."""


def _rows(session: Session, sql: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in session.execute(text(sql), params).mappings()]


def _table(entity_type: str) -> str:
    try:
        return TABLES[entity_type]
    except KeyError as exc:
        raise MatchConflict(f"unknown entity type {entity_type!r}") from exc


def resolve(session: Session, entity_type: str, entity_id: str) -> str | None:
    """Follow ``merged_into`` to the visible record; None if the record does not exist."""
    table, seen = _table(entity_type), set()
    current = entity_id
    while True:
        row = session.execute(
            text(f"SELECT merged_into FROM {table} WHERE id = :i"), {"i": current}
        ).first()
        if row is None:
            return None
        if row[0] is None:
            return current
        if current in seen:
            raise MatchConflict("merge chain is cyclic")
        seen.add(current)
        current = row[0]


def choose_survivor(session: Session, entity_type: str, a: str, b: str) -> tuple[str, str]:
    """(survivor, absorbed), deterministic and independent of argument order.

    Precedence (first difference decides):
    1. the record with a portal number;
    2. the record seen most recently in an import (latest ``record_presence`` with seen=1);
    3. the older record (earlier ``first_imported_at``);
    4. the lower ``source_key`` (stable portal key, never the random local id);
    5. the lower ``id`` (only if everything else is equal, e.g. across organisations).
    """
    table = _table(entity_type)

    def facts(entity_id: str) -> dict[str, Any]:
        row = session.execute(
            text(
                f"SELECT source_number, first_imported_at, source_key FROM {table} "
                "WHERE id = :i"
            ),
            {"i": entity_id},
        ).one()
        seen = session.execute(
            text(
                "SELECT MAX(created_at) FROM record_presence "
                "WHERE entity_id = :i AND entity_type = :t AND seen = 1"
            ),
            {"i": entity_id, "t": table},
        ).scalar()
        return {
            "id": entity_id,
            "number": 1 if (row[0] or "").strip() else 0,
            "seen": seen or row[1] or "",
            "first": row[1] or "",
            "key": row[2] or "",
        }

    fa, fb = facts(a), facts(b)
    for name, higher_wins in (("number", True), ("seen", True), ("first", False),
                              ("key", False), ("id", False)):
        if fa[name] != fb[name]:
            a_wins = (fa[name] > fb[name]) == higher_wins
            return (a, b) if a_wins else (b, a)
    return (a, b)  # identical ids cannot happen (checked by the caller)


def _has_table(session: Session, name: str) -> bool:
    return session.execute(
        text("SELECT 1 FROM sqlite_master WHERE type='table' AND name = :n"), {"n": name}
    ).first() is not None


def _move_values(session: Session, etype: str, survivor: str, merged: str, detail: dict) -> None:
    detail.update(moved_values=[], filled_values=[], conflicts=[], deduped_values=[])
    for row in _rows(
        session,
        f"SELECT field_id, {_VALUE_COLS} FROM entity_field_values "
        "WHERE entity_type = :t AND entity_id = :m ORDER BY field_id",
        t=etype, m=merged,
    ):
        existing = _rows(
            session,
            f"SELECT {_VALUE_COLS} FROM entity_field_values "
            "WHERE entity_type = :t AND entity_id = :s AND field_id = :f",
            t=etype, s=survivor, f=row["field_id"],
        )
        if not existing:
            session.execute(
                text(
                    "UPDATE entity_field_values SET entity_id = :s "
                    "WHERE entity_type = :t AND entity_id = :m AND field_id = :f"
                ),
                {"s": survivor, "t": etype, "m": merged, "f": row["field_id"]},
            )
            detail["moved_values"].append(row)
        elif existing[0]["value"] == row["value"]:
            # identical value on both records: the survivor holds it, the absorbed duplicate row
            # is removed; the complete row is kept in the merge log so undo restores it exactly
            session.execute(
                text("DELETE FROM entity_field_values "
                     "WHERE entity_type = :t AND entity_id = :m AND field_id = :f"),
                {"t": etype, "m": merged, "f": row["field_id"]},
            )
            detail["deduped_values"].append(row)
        elif existing[0]["value"] is None and row["value"] is not None:
            new_version = existing[0]["value_version"] + 1
            session.execute(
                text(
                    "UPDATE entity_field_values SET value = :v, value_version = :n, "
                    "updated_by = :b, updated_at = :a "
                    "WHERE entity_type = :t AND entity_id = :s AND field_id = :f"
                ),
                {"v": row["value"], "n": new_version, "b": row["updated_by"],
                 "a": row["updated_at"], "t": etype, "s": survivor, "f": row["field_id"]},
            )
            detail["filled_values"].append(
                {"field_id": row["field_id"], "prev": existing[0], "new_version": new_version}
            )
        elif (
            row["value"] is not None
            and existing[0]["value"] is not None
            and existing[0]["value"] != row["value"]
        ):
            detail["conflicts"].append({
                "field_id": row["field_id"],
                "survivor_value": existing[0]["value"],
                "discarded_value": row["value"],
            })


def _move_team(session: Session, etype: str, survivor: str, merged: str, detail: dict, *,
               by: str, at: str, changeset_id: str | None) -> None:
    """Contract v1.8: the survivor keeps its own team; without one (no row, NULL or an unknown key)
    it takes the absorbed record's known team.  The absorbed row stays untouched.  Recorded in
    ``detail["team_filled"]`` so ``undo_merge`` can restore the previous team."""
    detail["team_filled"] = None
    if not _has_table(session, "record_teams") or not _has_table(session, "teams"):
        return
    from . import record_teams as rt

    if rt.own_known_team(session, etype, survivor) is not None:
        return
    taken = rt.own_known_team(session, etype, merged)
    if taken is None:
        return
    prev = rt.own_row(session, etype, survivor)
    version = rt.write_team(session, etype, survivor, taken, by=by, at=at,
                            changeset_id=changeset_id)
    detail["team_filled"] = {"prev_team_key": prev.team_key, "prev_version": prev.version,
                             "new_version": version}


def _undo_team(session: Session, etype: str, survivor: str, detail: dict, *, by: str, at: str,
               changeset_id: str | None) -> None:
    """Restore the survivor's previous team if its row is unchanged since the merge, as a NEW
    version (a version number is never reused).  A later change wins."""
    filled = detail.get("team_filled")
    if not filled:
        return
    from . import record_teams as rt

    if rt.own_row(session, etype, survivor).version == filled["new_version"]:
        rt.write_team(session, etype, survivor, filled["prev_team_key"], by=by, at=at,
                      changeset_id=changeset_id)


def _move_links(session: Session, etype: str, survivor: str, merged: str, detail: dict) -> None:
    links: dict[str, Any] = {"repointed": [], "dropped": [], "proposal_links": {
        "repointed": [], "dropped": []}}
    if etype == "proposal":
        col, other = "proposal_id", "project_id"
    else:
        col, other = "project_id", "proposal_id"
    for row in _rows(session, f"SELECT * FROM proposal_project_links WHERE {col} = :m", m=merged):
        dup = session.execute(
            text(
                f"SELECT 1 FROM proposal_project_links WHERE {col} = :s AND {other} = :o"
            ),
            {"s": survivor, "o": row[other]},
        ).first()
        if dup:
            session.execute(text("DELETE FROM proposal_project_links WHERE id = :i"),
                            {"i": row["id"]})
            links["dropped"].append(row)
        else:
            session.execute(
                text(f"UPDATE proposal_project_links SET {col} = :s WHERE id = :i"),
                {"s": survivor, "i": row["id"]},
            )
            links["repointed"].append({"id": row["id"], "column": col, "old": merged})
    if etype == "proposal":
        pl = links["proposal_links"]
        for row in _rows(
            session, "SELECT * FROM proposal_links WHERE left_id = :m OR right_id = :m", m=merged
        ):
            left = survivor if row["left_id"] == merged else row["left_id"]
            right = survivor if row["right_id"] == merged else row["right_id"]
            dup = session.execute(
                text(
                    "SELECT 1 FROM proposal_links WHERE link_kind = :k AND id <> :i AND "
                    "((left_id = :l AND right_id = :r) OR (left_id = :r AND right_id = :l))"
                ),
                {"k": row["link_kind"], "i": row["id"], "l": left, "r": right},
            ).first()
            if left == right or dup:
                session.execute(text("DELETE FROM proposal_links WHERE id = :i"),
                                {"i": row["id"]})
                pl["dropped"].append(row)
            else:
                session.execute(
                    text("UPDATE proposal_links SET left_id = :l, right_id = :r WHERE id = :i"),
                    {"l": left, "r": right, "i": row["id"]},
                )
                pl["repointed"].append(
                    {"id": row["id"], "left_id": row["left_id"], "right_id": row["right_id"]}
                )
    detail["links"] = links


def _move_sync_links(session: Session, etype: str, survivor: str, merged: str, detail: dict) -> None:
    moved = []
    for row in _rows(
        session,
        "SELECT id, target_id FROM sync_links WHERE entity_type = :t AND entity_id = :m",
        t=etype, m=merged,
    ):
        has = session.execute(
            text(
                "SELECT 1 FROM sync_links WHERE target_id = :g AND entity_type = :t "
                "AND entity_id = :s"
            ),
            {"g": row["target_id"], "t": etype, "s": survivor},
        ).first()
        if not has:
            session.execute(text("UPDATE sync_links SET entity_id = :s WHERE id = :i"),
                            {"s": survivor, "i": row["id"]})
            moved.append(row["id"])
    detail["sync_links"] = moved


def _move_aliases(session: Session, etype: str, survivor: str, merged: str, detail: dict) -> None:
    """Aliases stay with the absorbed record (owner decision 2026-12-11).

    The absorbed record keeps receiving its own portal updates, so re-imports must still resolve
    its portal identifiers to *it*, not to the survivor.  ``detail["aliases"]`` stays empty for
    new merges; merge logs written earlier (A3) list moved alias rows and are still undone.
    """
    detail["aliases"] = []


def apply_merge(
    session: Session,
    entity_type: str,
    survivor_id: str,
    merged_id: str,
    *,
    by: str,
    candidate_id: str | None = None,
    changeset_id: str | None = None,
    op_index: int | None = None,
    now: str | None = None,
) -> MergeLog:
    """Merge ``merged_id`` into ``survivor_id``; raises :class:`MatchConflict` if impossible."""
    table = _table(entity_type)
    now = now or utc_now_iso()
    if survivor_id == merged_id:
        raise MatchConflict("cannot merge a record into itself")
    for entity_id in (survivor_id, merged_id):
        row = session.execute(
            text(f"SELECT merged_into FROM {table} WHERE id = :i"), {"i": entity_id}
        ).first()
        if row is None:
            raise MatchConflict(f"{entity_type} {entity_id} does not exist")
        if row[0] is not None:
            raise MatchConflict(f"{entity_type} {entity_id} is already merged into {row[0]}")

    detail: dict[str, Any] = {}
    _move_values(session, entity_type, survivor_id, merged_id, detail)
    _move_team(session, entity_type, survivor_id, merged_id, detail, by=by, at=now,
               changeset_id=changeset_id)
    _move_links(session, entity_type, survivor_id, merged_id, detail)
    _move_sync_links(session, entity_type, survivor_id, merged_id, detail)
    _move_aliases(session, entity_type, survivor_id, merged_id, detail)

    chained = [r[0] for r in session.execute(
        text(f"SELECT id FROM {table} WHERE merged_into = :m"), {"m": merged_id})]
    for cid in chained:
        session.execute(text(f"UPDATE {table} SET merged_into = :s WHERE id = :i"),
                        {"s": survivor_id, "i": cid})
    detail["chained"] = chained

    superseded = []
    for row in _rows(
        session,
        "SELECT id, status FROM match_candidates WHERE status = 'open' AND id IS NOT :c "
        "AND (left_id = :m OR right_id = :m)",
        c=candidate_id, m=merged_id,
    ):
        session.execute(text("UPDATE match_candidates SET status = 'superseded' WHERE id = :i"),
                        {"i": row["id"]})
        superseded.append(row)
    detail["superseded_candidates"] = superseded

    session.execute(text(f"UPDATE {table} SET merged_into = :s WHERE id = :m"),
                    {"s": survivor_id, "m": merged_id})

    log = MergeLog(
        id=new_id(), entity_type=entity_type, survivor_id=survivor_id, merged_id=merged_id,
        candidate_id=candidate_id, merged_by=by, merged_at=now,
        detail_json=json.dumps(detail, sort_keys=True),
    )
    session.add(log)
    session.add(EditLog(
        changeset_id=changeset_id, op_index=op_index, op="merge", author=by, at=now,
        entity_type=entity_type, entity_id=survivor_id,
        detail_json=json.dumps({"merge_id": log.id, "merged_id": merged_id}),
    ))
    for conflict in detail["conflicts"]:
        session.add(EditLog(
            changeset_id=changeset_id, op_index=op_index, op="merge_field_conflict", author=by,
            at=now, entity_type=entity_type, entity_id=survivor_id,
            field_id=conflict["field_id"], old_value=conflict["survivor_value"],
            new_value=conflict["discarded_value"],
            detail_json=json.dumps({"merge_id": log.id, "merged_id": merged_id,
                                    "kept": "survivor"}),
        ))
    session.flush()
    session.expire_all()  # raw SQL above bypassed the identity map
    return log


def undo_merge(
    session: Session,
    merge_id: str,
    *,
    by: str,
    changeset_id: str | None = None,
    op_index: int | None = None,
    now: str | None = None,
) -> MergeLog:
    """Reverse a merge exactly (edits made to moved values after the merge are kept)."""
    now = now or utc_now_iso()
    log = session.get(MergeLog, merge_id)
    if log is None:
        raise MatchConflict(f"merge {merge_id} does not exist")
    if log.undone_at is not None:
        raise MatchConflict(f"merge {merge_id} was already undone")
    etype, survivor, merged = log.entity_type, log.survivor_id, log.merged_id
    table = _table(etype)
    state = {r[0]: r[1] for r in session.execute(
        text(f"SELECT id, merged_into FROM {table} WHERE id IN (:a, :b)"),
        {"a": survivor, "b": merged})}
    if state.get(merged) != survivor:
        raise MatchConflict("the absorbed record is no longer merged into the survivor")
    if state.get(survivor) is not None:
        raise MatchConflict("the survivor was merged into another record later; undo that first")
    detail = json.loads(log.detail_json or "{}")

    for row in detail.get("moved_values", []):
        cur = _rows(
            session,
            f"SELECT {_VALUE_COLS} FROM entity_field_values "
            "WHERE entity_type = :t AND entity_id = :s AND field_id = :f",
            t=etype, s=survivor, f=row["field_id"],
        )
        untouched = cur and cur[0]["value_version"] == row["value_version"] \
            and cur[0]["value"] == row["value"]
        if untouched:
            session.execute(
                text("UPDATE entity_field_values SET entity_id = :m "
                     "WHERE entity_type = :t AND entity_id = :s AND field_id = :f"),
                {"m": merged, "t": etype, "s": survivor, "f": row["field_id"]},
            )
        else:  # edited since: keep the survivor's newer row, restore the original at merged
            session.execute(
                text("INSERT OR IGNORE INTO entity_field_values (entity_type, entity_id, "
                     "field_id, value, value_version, updated_by, updated_at) "
                     "VALUES (:t, :m, :f, :v, :n, :b, :a)"),
                {"t": etype, "m": merged, "f": row["field_id"], "v": row["value"],
                 "n": row["value_version"], "b": row["updated_by"], "a": row["updated_at"]},
            )
    for row in detail.get("deduped_values", []):
        session.execute(
            text("INSERT OR IGNORE INTO entity_field_values (entity_type, entity_id, "
                 "field_id, value, value_version, updated_by, updated_at) "
                 "VALUES (:t, :m, :f, :v, :n, :b, :a)"),
            {"t": etype, "m": merged, "f": row["field_id"], "v": row["value"],
             "n": row["value_version"], "b": row["updated_by"], "a": row["updated_at"]},
        )
    for fill in detail.get("filled_values", []):
        prev = fill["prev"]
        session.execute(
            text("UPDATE entity_field_values SET value = :v, value_version = :n, "
                 "updated_by = :b, updated_at = :a WHERE entity_type = :t AND entity_id = :s "
                 "AND field_id = :f AND value_version = :cur"),
            {"v": prev["value"], "n": prev["value_version"], "b": prev["updated_by"],
             "a": prev["updated_at"], "t": etype, "s": survivor, "f": fill["field_id"],
             "cur": fill["new_version"]},
        )

    _undo_team(session, etype, survivor, detail, by=by, at=now, changeset_id=changeset_id)

    links = detail.get("links", {})
    for item in links.get("repointed", []):
        session.execute(
            text(f"UPDATE proposal_project_links SET {item['column']} = :o WHERE id = :i"),
            {"o": item["old"], "i": item["id"]},
        )
    for row in links.get("dropped", []):
        _reinsert(session, "proposal_project_links", row)
    plinks = links.get("proposal_links", {})
    for item in plinks.get("repointed", []):
        session.execute(
            text("UPDATE proposal_links SET left_id = :l, right_id = :r WHERE id = :i"),
            {"l": item["left_id"], "r": item["right_id"], "i": item["id"]},
        )
    for row in plinks.get("dropped", []):
        _reinsert(session, "proposal_links", row)
    for link_id in detail.get("sync_links", []):
        session.execute(text("UPDATE sync_links SET entity_id = :m WHERE id = :i"),
                        {"m": merged, "i": link_id})
    for rowid in detail.get("aliases") or []:
        session.execute(text("UPDATE entity_aliases SET entity_id = :m WHERE rowid = :r"),
                        {"m": merged, "r": rowid})
    for cid in detail.get("chained", []):
        session.execute(
            text(f"UPDATE {table} SET merged_into = :m WHERE id = :i AND merged_into = :s"),
            {"m": merged, "i": cid, "s": survivor},
        )
    for cand in detail.get("superseded_candidates", []):
        session.execute(
            text("UPDATE match_candidates SET status = :st WHERE id = :i "
                 "AND status = 'superseded'"),
            {"st": cand["status"], "i": cand["id"]},
        )
    session.execute(text(f"UPDATE {table} SET merged_into = NULL WHERE id = :m"), {"m": merged})
    if log.candidate_id:
        # the pair must not be suggested again right after an undo
        session.execute(
            text("UPDATE match_candidates SET status = 'rejected', decided_by = :b, "
                 "decided_at = :a WHERE id = :i AND status = 'accepted'"),
            {"b": by, "a": now, "i": log.candidate_id},
        )
    log.undone_at, log.undone_by = now, by
    session.add(EditLog(
        changeset_id=changeset_id, op_index=op_index, op="undo_merge", author=by, at=now,
        entity_type=etype, entity_id=survivor,
        detail_json=json.dumps({"merge_id": log.id, "merged_id": merged}),
    ))
    session.flush()
    session.expire_all()
    return log


def _reinsert(session: Session, table: str, row: dict[str, Any]) -> None:
    cols = list(row)
    session.execute(
        text(f"INSERT OR IGNORE INTO {table} ({', '.join(cols)}) "
             f"VALUES ({', '.join(':' + c for c in cols)})"),
        row,
    )
