"""Build the deterministic, synthetic contract fixture database.

    python contracts/fixtures/build_fixture_db.py [OUTPUT] [--force]

The schema comes from the real Alembic migrations (single source of truth); the rows are
invented.  All ids, timestamps and values are constants, so two runs produce byte-identical
files (verified by ``sync/tests/test_contract.py``).  Needs ``portal_sync`` importable
(``pip install -e sync``).  The generated binary is not committed.

Content (enough for Python and Rust tests of every contract feature):
  * 4 proposals, 3 projects (+ partners, one proposal->project link)
  * user fields: ``pi`` (match key, predefined), ``notes`` (text), ``priority`` (choice),
    one archived field
  * entity_field_values with versions > 1, edit_log, applied_changesets (one per status)
  * match_candidates in every status/kind, one merge (``merged_into`` set) and one undone merge
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
import uuid
from pathlib import Path

NS = uuid.UUID("0d0f6c3e-5b0a-4a52-8f55-6a0a6f4a1e01")
ORG = "SYNTH_ORG"
T0 = "2026-03-01T08:00:00Z"
T1 = "2026-03-08T08:00:00Z"
T2 = "2026-03-15T08:00:00Z"


def uid(name: str) -> str:
    return str(uuid.uuid5(NS, name))


def changeset_id(n: int) -> str:
    # UUIDv7-shaped constants (version nibble 7, variant 8).
    return f"01900000-0000-7000-8000-{n:012d}"


PROPOSALS = [
    # key, number, acronym, title, status, call, topic, submission
    ("p1", "SYN-100001", "ALPHA", "Synthetic Alpha Study", "Submitted", "SYN-CALL-1", "T-A", "2026-01-10"),
    ("p2", None, "BETA", "Synthetic Beta Draft", "Draft", "SYN-CALL-1", "T-A", None),
    ("p3", None, "BETA2", "Synthetic Beta Draft (renamed)", "Draft", "SYN-CALL-1", "T-A", None),
    ("p4", "SYN-100004", "GAMMA", "Synthetic Gamma Network", "Submitted", "SYN-CALL-2", "T-B", "2026-02-01"),
]
PROJECTS = [
    ("j1", "SYN-100001", "ALPHA", "Synthetic Alpha Study", "Ongoing", "SYN-CALL-1", "T-A"),
    ("j2", "SYN-900002", "DELTA", "Synthetic Delta Project", "Ongoing", "SYN-CALL-0", "T-C"),
    ("j3", "SYN-900003", "DELTA-DUP", "Synthetic Delta Project (dup)", "Ongoing", "SYN-CALL-0", "T-C"),
]


def _entity_cols(key: str, number, acronym, title, status, call, topic) -> dict:
    return {
        "id": uid(key), "organisation_key": ORG, "source_key": f"synthetic:{key}",
        "source_number": number, "business_identifier": f"SEP-{key.upper()}",
        "internal_id": f"{abs(hash_int(key)) % 10**8}", "acronym": acronym, "title": title,
        "status_code": status, "call_identifier": call, "topic": topic,
        "number_of_partners": 3, "source_hash": hashlib.sha256(key.encode()).hexdigest(),
        "normalizer_version": "canonical-v1", "record_version": 1, "first_imported_at": T0,
    }


def hash_int(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)


def insert(con: sqlite3.Connection, table: str, row: dict) -> None:
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    con.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(row.values()))


def populate(con: sqlite3.Connection) -> None:
    for key, number, acr, title, status, call, topic, sub in PROPOSALS:
        row = _entity_cols(key, number, acr, title, status, call, topic)
        row["submission_date"] = sub
        if key == "p3":
            row["merged_into"] = uid("p2")  # p3 was merged into p2 (see merge_log)
        insert(con, "proposals", row)
    for key, number, acr, title, status, call, topic in PROJECTS:
        row = _entity_cols(key, number, acr, title, status, call, topic)
        row["start_date"] = "2026-01-01"
        insert(con, "projects", row)

    for i, (table, fk, owner) in enumerate(
        (("proposal_partners", "proposal_id", "p1"), ("project_partners", "project_id", "j1"))
    ):
        for n, (name, country) in enumerate((("Synthetic Univ A", "DE"), ("Synthetic Inst B", "FR"))):
            insert(con, table, {
                "id": uid(f"partner:{i}:{n}"), fk: uid(owner), "name": name,
                "role": "coordinator" if n == 0 else "beneficiary",
                "partner_status": "Active", "country": country, "total_cost": "100000.00",
                "requested_ec_contribution": "80000.00",
            })
    insert(con, "proposal_project_links", {
        "id": uid("link:1"), "proposal_id": uid("p1"), "project_id": uid("j1"),
        "verified_at": T0, "note": "number",
    })

    # --- user fields -------------------------------------------------------------------
    pi_prop = con.execute(
        "SELECT id FROM field_definitions WHERE entity_type='proposal' AND key='pi'"
    ).fetchone()[0]
    pi_proj = con.execute(
        "SELECT id FROM field_definitions WHERE entity_type='project' AND key='pi'"
    ).fetchone()[0]
    f_notes, f_prio, f_old = uid("f:notes"), uid("f:priority"), uid("f:legacy")
    for fid, key, label, typ, choices, archived in (
        (f_notes, "notes", "Notes", "text", None, None),
        (f_prio, "priority", "Priority", "choice", json.dumps(["low", "medium", "high"]), None),
        (f_old, "legacy_tag", "Legacy tag", "text", None, T2),
    ):
        insert(con, "field_definitions", {
            "id": fid, "entity_type": "proposal", "key": key, "label": label, "type": typ,
            "is_match_key": 0, "choices_json": choices, "owner": "user",
            "created_by": "alice", "created_at": T1, "archived_at": archived,
        })

    def value(etype, eid, fid, val, version, by, at):
        insert(con, "entity_field_values", {
            "entity_type": etype, "entity_id": uid(eid), "field_id": fid, "value": val,
            "value_version": version, "updated_by": by, "updated_at": at,
        })

    value("proposal", "p1", pi_prop, "Mustermann, Erika", 2, "bob", T2)
    value("proposal", "p2", pi_prop, "Prof. Dr. Max Beispiel", 1, "alice", T1)
    value("proposal", "p3", pi_prop, "Beispiel, Max", 1, "alice", T1)
    value("proposal", "p1", f_notes, "kick-off done", 1, "alice", T1)
    value("proposal", "p1", f_prio, "high", 1, "bob", T1)
    value("project", "j1", pi_proj, "Erika Mustermann", 1, "alice", T1)

    def log(i, cs, op, author, at, etype, eid, fid, old, new, detail=None):
        insert(con, "edit_log", {
            "changeset_id": cs, "op_index": i, "op": op, "author": author, "at": at,
            "entity_type": etype, "entity_id": uid(eid) if eid else None, "field_id": fid,
            "old_value": old, "new_value": new, "detail_json": detail,
        })

    log(0, changeset_id(1), "set_value", "alice", T1, "proposal", "p1", pi_prop, None, "Mustermann Erika")
    log(0, changeset_id(2), "set_value", "bob", T2, "proposal", "p1", pi_prop,
        "Mustermann Erika", "Mustermann, Erika")
    log(1, changeset_id(2), "define_field", "bob", T2, "proposal", None, f_old, None, None,
        json.dumps({"key": "legacy_tag"}))

    for n, status, reason in (
        (1, "applied", None), (2, "applied", None),
        (3, "partial", "1 of 2 operations conflicted"),
        (4, "conflict", "base_value_version 1 != current 2"),
        (5, "rejected", "unsupported format_version"),
    ):
        insert(con, "applied_changesets", {
            "changeset_id": changeset_id(n), "status": status, "reason": reason,
            "applied_at": T2, "author": "alice" if n % 2 else "bob",
            "results_json": json.dumps([{"op_index": 0, "status": status}]),
        })

    # --- matching -------------------------------------------------------------------------
    cands = (
        ("c-open-same", "same_proposal", "p2", "p3", 0.55, "open", None),
        ("c-merged", "duplicate", "p2", "p3", 0.9, "accepted", "alice"),
        ("c-resub", "resubmission", "p1", "p4", 0.7, "open", None),
        ("c-rej", "proposal_project", "p4", "j2", 0.4, "rejected", "bob"),
        ("c-sup", "same_proposal", "p1", "p4", 0.3, "superseded", None),
    )
    for key, kind, left, right, score, status, by in cands:
        insert(con, "match_candidates", {
            "id": uid(key), "kind": kind, "left_id": uid(left), "right_id": uid(right),
            "score": score, "evidence_json": json.dumps({"pi_equal": True, "call_equal": True}),
            "status": status, "created_at": T1, "decided_by": by,
            "decided_at": T2 if by else None,
            "decision_changeset_id": changeset_id(2) if by else None,
        })
    insert(con, "merge_log", {
        "id": uid("merge:1"), "entity_type": "proposal", "survivor_id": uid("p2"),
        "merged_id": uid("p3"), "candidate_id": uid("c-merged"), "merged_by": "alice",
        "merged_at": T2, "detail_json": json.dumps({"moved_values": 1}),
    })
    insert(con, "merge_log", {
        "id": uid("merge:0"), "entity_type": "project", "survivor_id": uid("j2"),
        "merged_id": uid("j3"), "candidate_id": None, "merged_by": "bob", "merged_at": T1,
        "undone_at": T2, "undone_by": "alice",
    })


def build(output: Path, force: bool = False) -> str:
    """Write the fixture to ``output`` and return its SHA-256."""
    from portal_sync.persistence import database

    output = Path(output)
    if output.exists():
        if not force:
            raise FileExistsError(f"{output} exists (use --force)")
        output.unlink()
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "fixture.sqlite3"
        engine = database.make_engine(work)
        database.upgrade_db(engine)
        engine.dispose()

        con = sqlite3.connect(work)
        try:
            con.execute("PRAGMA foreign_keys=ON")
            with con:
                populate(con)
            con.execute("PRAGMA journal_mode=DELETE")
            con.execute("VACUUM")
        finally:
            con.close()
        output.write_bytes(work.read_bytes())
    return hashlib.sha256(output.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", nargs="?", default=str(Path(__file__).with_name("fixture.sqlite3")))
    parser.add_argument("--force", action="store_true", help="overwrite an existing file")
    args = parser.parse_args(argv)
    digest = build(Path(args.output), force=args.force)
    print(f"{args.output}\nsha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
