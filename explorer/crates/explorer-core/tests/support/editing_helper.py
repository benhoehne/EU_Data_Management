"""Python side of the editing parity tests (tests/editing_python.rs). Synthetic data only.

    editing_helper.py ingest  MASTER SHARED_ROOT      run the real changeset ingest
    editing_helper.py direct  MASTER AUTHOR < ops     apply decisions directly (no changeset)
    editing_helper.py resolve_held MASTER keep|current|held   operator decision on all holds
    editing_helper.py dump    MASTER                  state relevant to the comparison, as JSON
    editing_helper.py normalise < probes              normalise_pi of a JSON list on stdin

MASTER is a database built by contracts/fixtures/build_fixture_db.py (real migrations).
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from portal_sync.domain.matching_norm import normalise_pi
from portal_sync.ops import changesets
from portal_sync.ops.layout import SharedLayout
from portal_sync.ops.matching_hooks import load_hooks
from portal_sync.persistence import database
from portal_sync.services import match_decisions as md


def ingest(master: Path, root: Path) -> None:
    layout = SharedLayout(root, "EU-Data-Explorer")
    engine = database.make_engine(master)
    try:
        with database.make_session_factory(engine)() as session:
            result = changesets.ingest_inbox(
                session, layout, quarantine_hours=0, hooks=load_hooks())
    finally:
        engine.dispose()
    print(json.dumps([
        {"changeset_id": f.changeset_id, "status": f.status, "reason": f.reason}
        for f in result.files]))


def direct(master: Path, author: str, ops: list[dict]) -> None:
    engine = database.make_engine(master)
    out = []
    try:
        with database.make_session_factory(engine)() as session:
            for op in ops:
                if op["op"] == "decide_match":
                    res = md.apply_decide_match(
                        session, candidate_id=op["candidate_id"], decision=op["decision"],
                        base_status=op["base_status"], author=author)
                elif op["op"] == "create_match":
                    res = md.apply_create_match(
                        session, kind=op["kind"], left_id=op["left_id"],
                        right_id=op["right_id"], author=author, note=op.get("note"))
                else:
                    res = md.apply_undo_merge(session, merge_id=op["merge_id"], author=author)
                out.append({"status": res.status, "reason": res.reason})
            session.commit()
    finally:
        engine.dispose()
    print(json.dumps(out))


def resolve_held(master: Path, keep: str) -> None:
    """Operator decision on every open hold (`portal-sync conflicts resolve <id> --keep ...`)."""
    from portal_sync.ops.held import list_held
    from portal_sync.ops.held import resolve_held as resolve_one

    engine = database.make_engine(master)
    try:
        with database.make_session_factory(engine)() as session:
            lines = [resolve_one(session, h.id, keep=keep) for h in list_held(session)]
            session.commit()
    finally:
        engine.dispose()
    print(json.dumps(lines))


def dump(master: Path) -> None:
    con = sqlite3.connect(master)
    q = lambda sql: [list(r) for r in con.execute(sql)]  # noqa: E731
    state = {
        # ids of generated candidates/merges are random; compare by their content
        "candidates": q("SELECT left_id, right_id, kind, status, decided_by FROM match_candidates "
                        "ORDER BY left_id, right_id, kind, status"),
        "merged_into": q("SELECT id, merged_into FROM proposals ORDER BY id"),
        "merges": q("SELECT survivor_id, merged_id, merged_by, undone_by IS NOT NULL FROM merge_log "
                    "ORDER BY survivor_id, merged_id"),
        "proposal_links": q("SELECT left_id, right_id, link_kind FROM proposal_links ORDER BY 1,2"),
        "project_links": q("SELECT proposal_id, project_id FROM proposal_project_links ORDER BY 1,2"),
        "values": q("SELECT entity_id, field_id, value, value_version FROM entity_field_values "
                    "ORDER BY 1,2"),
    }
    print(json.dumps(state))


def main(argv: list[str]) -> int:
    cmd = argv[1]
    if cmd == "ingest":
        ingest(Path(argv[2]), Path(argv[3]))
    elif cmd == "direct":
        direct(Path(argv[2]), argv[3], json.load(sys.stdin.buffer))
    elif cmd == "resolve_held":
        resolve_held(Path(argv[2]), argv[3])
    elif cmd == "dump":
        dump(Path(argv[2]))
    elif cmd == "normalise":
        print(json.dumps([normalise_pi(p) for p in json.load(sys.stdin.buffer)]))
    else:
        raise SystemExit(f"unknown command {cmd}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
