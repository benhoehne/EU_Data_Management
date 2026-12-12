"""Build the deterministic, synthetic contract fixture database.

    python contracts/fixtures/build_fixture_db.py [OUTPUT] [--force]

The schema comes from the real Alembic migrations (single source of truth); the rows are
invented.  All ids, timestamps and values are constants, so two runs produce byte-identical
files (verified by ``sync/tests/test_contract.py``).  Needs ``portal_sync`` importable
(``pip install -e sync``).  The generated binary is not committed.

Content (enough for Python and Rust tests of every contract feature):
  * 4 proposals, 3 projects (+ partners, one proposal->project link)
  * user fields: ``pi`` (match key, predefined), ``notes`` (text), ``priority`` (choice),
    one archived field; teams ``team_a`` (alice, bob) and ``team_b`` (carol) with the team
    field ``review_state`` (team_a); a personal text field ``alice_todo`` of alice (contract v1.4);
    all other fields are global (contract v1.3)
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
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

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


OTHER_ORG = "OTHER_ORG"


def ms(year, month, day, hour=0, minute=0, tz="UTC") -> str:
    """Portal dates are epoch milliseconds stored as text."""
    moment = datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(tz))
    return str(int(moment.timestamp() * 1000))


def classification(abbreviation, description) -> str:
    """Portal classification object as the importer stores it (JSON text)."""
    return json.dumps(
        {"abbreviation": abbreviation, "classId": "Call", "context": "HORIZON",
         "description": description, "id": "1"},
        sort_keys=True,
    )


BRU = "Europe/Brussels"
# Proposals.  Besides plain rows there are edge cases used by contracts/fixtures/query_cases.json:
#   p3 merged (hidden), p5 blank status + zero money + non-ASCII + leading zeros, p6 formula-like
#   title + legacy plain-text classification + NULL money, p7 belongs to another organisation.
PROPOSALS = [
    dict(key="p1", number="SYN-100001", acronym="ALPHA", title="Synthetic Alpha Study",
         status="Submitted", phase="Evaluation", program=classification("HORIZON", "Horizon Synthetic"),
         scheme=classification("HORIZON-RIA", "Research and Innovation Action"),
         call=classification("SYN-CALL-1", "Synthetic call one"),
         topic=classification("T-A", "Topic A synthetic"),
         submission=ms(2026, 1, 10, 12), closure=ms(2025, 12, 15, 17),
         ec="200000", total="250000", duration="36", partners=2),
    dict(key="p2", number=None, acronym="BETA", title="Synthetic Beta Draft", status="Draft",
         phase="Preparation", program=classification("HORIZON", "Horizon Synthetic"),
         scheme=classification("HORIZON-CSA", "Coordination and Support Action"),
         call=classification("SYN-CALL-1", "Synthetic call one"),
         topic=classification("T-A", "Topic A synthetic"),
         submission=None, closure=ms(2026, 6, 30, 17), ec="75000.50", total="75000.50",
         duration="12", partners=1),
    dict(key="p3", number=None, acronym="BETA2", title="Synthetic Beta Draft (renamed)",
         status="Draft", phase="Preparation", program=classification("HORIZON", "Horizon Synthetic"),
         scheme=None, call=classification("SYN-CALL-1", "Synthetic call one"),
         topic=classification("T-A", "Topic A synthetic"), submission=None,
         closure=ms(2026, 6, 30, 17), ec=None, total=None, duration=None, partners=1),
    dict(key="p4", number="SYN-100004", acronym="GAMMA", title="Synthetic Gamma Network",
         status="Submitted", phase="Evaluation", program=classification("H2020", "Horizon 2020 Synthetic"),
         scheme=classification("H2020-RIA", "Research and Innovation Action"),
         call=classification("ERC-2026-STG", "Synthetic call two"),
         topic=classification("T-B", "Topic B synthetic"),
         submission=ms(2024, 12, 31, 23, 30), closure=ms(2024, 12, 1, 17),
         ec="1500000", total="2000000", duration="48", partners=4),
    dict(key="p5", number="00123", acronym="EPSILON", title="Synthetic Zürich-Straße Ökologie",
         status=" ", phase=None, program=classification("HORIZON", "Horizon Synthetic"),
         scheme=classification("HORIZON-RIA", "Research and Innovation Action"),
         call=classification("SYN-CALL-2-2025-2026", "Synthetic call two"),
         topic=classification("T-B", "Topic B synthetic"),
         submission=ms(2025, 1, 1, 0, 30), closure=ms(2024, 12, 1, 17),
         ec="0", total="0", duration="0", partners=0),
    dict(key="p6", number="SYN-100006", acronym="ZETA", title='=HYPERLINK("http://example.invalid")',
         status="Rejected", phase="Evaluation", program="H2020", scheme="H2020-CSA",
         call="LEGACY-CALL-2019", topic=json.dumps({"description": "Only a topic title"}),
         submission=ms(2025, 3, 30, 0, 0, BRU), closure=ms(2025, 3, 29, 23, 59, BRU),
         ec=None, total=None, duration="6", partners=3),
    dict(key="p7", org=OTHER_ORG, number="SYN-777777", acronym="LEAK", title="Other organisation",
         status="Submitted", phase="Evaluation", program=classification("HORIZON", "Horizon Synthetic"),
         scheme=None, call=classification("SYN-CALL-1", "Synthetic call one"),
         topic=classification("T-A", "Topic A synthetic"), submission=ms(2026, 1, 11, 12),
         closure=ms(2025, 12, 15, 17), ec="1", total="1", duration="1", partners=1),
]
PROJECTS = [
    dict(key="j1", number="SYN-100001", acronym="ALPHA", title="Synthetic Alpha Study",
         status="Ongoing", phase="Grant Management",
         program=classification("HORIZON", "Horizon Synthetic"),
         scheme=classification("HORIZON-RIA", "Research and Innovation Action"),
         call=classification("SYN-CALL-1", "Synthetic call one"),
         topic=classification("T-A", "Topic A synthetic"),
         start=ms(2024, 1, 1, 0, 0, BRU), end=ms(2026, 12, 31, 0, 0, BRU),
         closure=ms(2027, 3, 1, 0, 0, BRU), ec="800000", total="1000000", duration="36",
         partners=2, summary="Searchable summary about glaciers"),
    dict(key="j2", number="SYN-900002", acronym="DELTA", title="Synthetic Delta Project",
         status="Ongoing", phase="Grant Management",
         program=classification("HORIZON", "Horizon Synthetic"), scheme=None,
         call=classification("SYN-CALL-0", "Synthetic call zero"),
         topic=classification("T-C", "Topic C synthetic"),
         start=ms(2023, 12, 31, 23, 59, BRU), end=None, closure=None, ec="0", total="0.00",
         duration="0", partners=0, summary=None),
    dict(key="j3", number="SYN-900003", acronym="DELTA-DUP", title="Synthetic Delta Project (dup)",
         status="Ongoing", phase="Grant Management", program=classification("FP7", "Seventh Framework"),
         scheme=None, call=classification("HORIZON-CL4-2024-DATA-01", "Synthetic call zero"),
         topic=classification("T-C", "Topic C synthetic"),
         start=ms(2025, 3, 30, 0, 0, BRU), end=None, closure=None, ec="500", total="900.5",
         duration="24", partners=1, summary=None),
    dict(key="j4", number="SYN-900004", acronym="ETA", title="Synthetic Eta (DST day, late)",
         status="Closed", phase="Archive", program=classification("FP7", "Seventh Framework"),
         scheme=None, call=classification("SYN-CALL-0", "Synthetic call zero"),
         topic=classification("T-C", "Topic C synthetic"),
         start=ms(2025, 3, 30, 23, 59, BRU), end=None, closure=None, ec=None, total=None,
         duration=None, partners=0, summary=None),
    dict(key="j5", number="SYN-900005", acronym="THETA", title="Synthetic Theta (next day)",
         status=None, phase=None, program=None, scheme=None, call=None, topic=None,
         start=ms(2025, 3, 31, 0, 0, BRU), end=None, closure=None, ec="10", total="20",
         duration="3", partners=0, summary=None),
    # j6: not linked to any proposal (contact columns stay empty, contract v1.7)
    dict(key="j6", number="SYN-900006", acronym="IOTA", title="Synthetic Iota (unlinked)",
         status="Ongoing", phase="Grant Management", program=classification("FP7", "Seventh Framework"),
         scheme=None, call=classification("SYN-CALL-0", "Synthetic call zero"),
         topic=classification("T-C", "Topic C synthetic"),
         start=ms(2022, 5, 1, 0, 0, BRU), end=None, closure=None, ec="1", total="2",
         duration="12", partners=0, summary=None),
]


def hash_int(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)


def _entity_cols(spec: dict) -> dict:
    key = spec["key"]
    return {
        "id": uid(key), "organisation_key": spec.get("org", ORG), "source_key": f"synthetic:{key}",
        "source_number": spec["number"], "business_identifier": f"SEP-{key.upper()}",
        "internal_id": f"{hash_int(key) % 10**8}", "acronym": spec["acronym"],
        "title": spec["title"], "status_code": spec["status"], "phase": spec["phase"],
        "program_code": spec["program"], "funding_scheme": spec["scheme"],
        "call_identifier": spec["call"], "topic": spec["topic"],
        "requested_ec_contribution": spec["ec"], "total_cost": spec["total"],
        "duration": spec["duration"], "number_of_partners": spec["partners"],
        "source_hash": hashlib.sha256(key.encode()).hexdigest(),
        "normalizer_version": "canonical-v1", "record_version": 1, "first_imported_at": T0,
        "source_changed_at": T1 if key in ("p1", "j1") else None,
    }


def insert(con: sqlite3.Connection, table: str, row: dict) -> None:
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    con.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(row.values()))


def populate(con: sqlite3.Connection) -> None:
    for spec in PROPOSALS:
        row = _entity_cols(spec)
        row["submission_date"] = spec["submission"]
        row["call_closure_date"] = spec["closure"]
        if spec["key"] == "p3":
            row["merged_into"] = uid("p2")  # p3 was merged into p2 (see merge_log)
        insert(con, "proposals", row)
    for spec in PROJECTS:
        row = _entity_cols(spec)
        row["start_date"] = spec["start"]
        row["end_date"] = spec["end"]
        row["effective_closure_date"] = spec["closure"]
        row["summary"] = spec["summary"]
        insert(con, "projects", row)

    # Partners: ``source_key`` is the PIC; ORG's own row drives the own_* columns.
    partner_rows = {
        ("proposal_partners", "proposal_id"): {
            "p1": [(ORG, "Synthetic Univ A", "COORDINATOR", "DE", "100000.00", "80000.00",
                    ("anna.example@example.org", "Anna Example", "Participant Representative")),
                   ("SYN-PIC-2", "Synthetic Inst B", "BENEFICIARY", "FR", "150000.00", "120000.00")],
            "p2": [(ORG, "Synthetic Univ A", "BENEFICIARY", "DE", "10", "5",
                    ("bruno.sample@example.org", "Bruno", "Scientific Representative"))],
            "p3": [(ORG, "Synthetic Univ A", "BENEFICIARY", "DE", "10", "5",
                    ("merged.person@example.org", "Merged Person", "Participant Representative"))],
            # p4/p5: own rows without role/money (own_* stay NULL) but with a contact: they are the
            # two candidates of project j3 (latest submission wins: p5)
            "p4": [("SYN-PIC-3", "Synthetic Gamma Partner", "COORDINATOR", "ES", None, None),
                   (ORG, "Synthetic Univ A", None, "DE", None, None,
                    ("gamma.contact@example.org", "Gamma Contact",
                     "Administrative and Legal Representative"))],
            "p5": [(ORG, "Synthetic Univ A", None, "DE", None, None,
                    ("epsilon.contact@example.org", "Epsilon Ökologie", "Scientific Representative"))],
            "p6": [(ORG, "Synthetic Univ A", "COORDINATOR", "DE", "0", "0")],  # no contactInfo
        },
        ("project_partners", "project_id"): {
            "j1": [(ORG, "Synthetic Univ A", "COORDINATOR", "DE", "600000", "500000"),
                   ("SYN-PIC-2", "Synthetic Inst B", "BENEFICIARY", "FR", "400000", "300000")],
            "j2": [(ORG, "Synthetic Univ A", "BENEFICIARY", "DE", "1000", "42000.50")],
            "j5": [(ORG, "Synthetic Univ A", "ASSOCIATED", "DE", "5", "7.25")],
            "j3": [("SYN-PIC-4", "Synthetic Delta Partner", "BENEFICIARY", "BE", "100", "50")],
        },
    }
    for (table, fk), owners in partner_rows.items():
        for owner, rows in owners.items():
            for n, (pic, name, role, country, cost, ec, *contact) in enumerate(rows):
                row = {
                    "id": uid(f"partner:{table}:{owner}:{n}"), fk: uid(owner), "source_key": pic,
                    "name": name, "role": role, "partner_status": "ACTIVE", "country": country,
                    "total_cost": cost, "requested_ec_contribution": ec,
                }
                if contact:  # contract v1.7: contact person (proposal_partners only)
                    row["contact_email"], row["contact_name"], row["contact_role"] = contact[0]
                insert(con, table, row)
    insert(con, "proposal_project_links", {
        "id": uid("link:1"), "proposal_id": uid("p1"), "project_id": uid("j1"),
        "verified_at": T0, "note": "number",
    })
    # Links for the derived columns / carry-over cases (query_cases.json):
    #   p2->j2 single link (inherits), p4+p5->j3 two links (no carry-over), p3(merged)->j4,
    #   p5->j5 (type mismatch for ``amount``). p5 has two links, so its granted_ec is NULL although j5 has an own partner row.
    for n, (proposal, project) in enumerate(
        (("p2", "j2"), ("p4", "j3"), ("p5", "j3"), ("p3", "j4"), ("p5", "j5")), start=2
    ):
        insert(con, "proposal_project_links", {
            "id": uid(f"link:{n}"), "proposal_id": uid(proposal), "project_id": uid(project),
            "verified_at": T0, "note": "number",
        })

    # --- import runs (drive "in latest import"); only the newest successful run counts -------
    for entity, seen in (("proposals", ("p1", "p2", "p4")), ("projects", ("j1", "j2"))):
        for tag, status, finished in (("old", "success", T0), ("failed", "failed", T2),
                                      ("latest", "success", T1)):
            run_id = uid(f"run:{entity}:{tag}")
            insert(con, "import_runs", {
                "id": run_id, "run_kind": "import", "entity_type": entity,
                "organisation_key": ORG, "status": status, "started_at": finished, "received": 0,
                "valid": 0, "new": 0, "changed": 0, "unchanged": 0, "not_seen": 0, "blocked": 0, "failed": 0,
                "finished_at": finished,
            })
            if tag == "latest":
                for key in seen:
                    insert(con, "record_presence", {
                        "id": uid(f"presence:{run_id}:{key}"), "run_id": run_id,
                        "entity_type": entity, "entity_id": uid(key), "seen": 1,
                        "created_at": finished,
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
    # project user fields (same keys as on proposals, carry-over): notes/priority share the
    # proposal type, ``amount`` is text here but a number on proposals (type mismatch).
    pf_notes, pf_prio, pf_amount = uid("pf:notes"), uid("pf:priority"), uid("pf:amount")
    for fid, key, label, typ, choices in (
        (pf_notes, "notes", "Notes", "text", None),
        (pf_prio, "priority", "Priority", "choice", json.dumps(["low", "medium", "high"])),
        (pf_amount, "amount", "Amount", "text", None),
    ):
        insert(con, "field_definitions", {
            "id": fid, "entity_type": "project", "key": key, "label": label, "type": typ,
            "is_match_key": 0, "choices_json": choices, "owner": "user",
            "created_by": "alice", "created_at": T1, "archived_at": None,
        })
    value("project", "j1", pf_notes, "own project note", 1, "alice", T1)
    # extra values for the query/export cases (search, choice facet, archived field not searched)
    value("proposal", "p2", f_prio, "medium", 1, "alice", T1)
    value("proposal", "p4", f_prio, "high", 1, "bob", T1)
    value("proposal", "p4", pi_prop, "Gamma, Paul", 1, "alice", T1)
    value("proposal", "p5", f_notes, "needs Ökologie review", 1, "alice", T1)
    value("proposal", "p6", f_notes, "=1+1", 1, "bob", T1)
    value("proposal", "p2", f_old, "archived-secret", 1, "alice", T1)

    # typed user fields (query-backlog): number/date sort and filter by value, not as text.
    # p6 has no amount (blank); p5 holds unparsable values (decimal comma, non-ISO date);
    # p6 holds an impossible calendar date.
    f_amount, f_due = uid("f:amount"), uid("f:due")
    for fid, key, label, typ in (
        (f_amount, "amount", "Amount", "number"),
        (f_due, "due_date", "Due date", "date"),
    ):
        insert(con, "field_definitions", {
            "id": fid, "entity_type": "proposal", "key": key, "label": label, "type": typ,
            "is_match_key": 0, "choices_json": None, "owner": "user",
            "created_by": "alice", "created_at": T1, "archived_at": None,
        })
    for eid, amount, due in (
        ("p1", "9", "2026-03-09"), ("p2", "10", "2026-03-10"), ("p4", "100.5", "2025-12-31"),
        ("p5", "12,5", "31.12.2025"), ("p6", None, "2026-02-30"),
    ):
        if amount is not None:
            value("proposal", eid, f_amount, amount, 1, "alice", T1)
        value("proposal", eid, f_due, due, 1, "alice", T1)

    # teams (contract v1.3): two synthetic teams, one team field (``review_state``, team_a) next
    # to the global fields ``pi`` / ``notes`` / ``priority``; alice and bob are in team_a, carol
    # in team_b, dave in no team.
    for tkey, tlabel, members in (
        ("team_a", "Team A", ("alice", "bob")), ("team_b", "Team B", ("carol",)),
    ):
        insert(con, "teams", {"key": tkey, "label": tlabel})
        for member in members:
            insert(con, "team_members", {"team_key": tkey, "user": member})
    # team of a record (contract v1.8): p1/p2 team_a, p5 team_b, p4 unassigned, p3 (merged) team_a
    # (ignored), p6 an unknown team key (counts as unassigned); projects: j1 released (NULL, falls
    # back to p1 = team_a, inherited), j2 own team_b (overrides p2 = team_a), j3 and j5 inherit
    # p5 (j3 has two links: the latest submission, p5, is chosen), j4 only a merged proposal
    # (unassigned), j6 an unknown own key (unassigned).
    for etype, eid, tkey, version in (
        ("proposal", "p1", "team_a", 1), ("proposal", "p2", "team_a", 1),
        ("proposal", "p3", "team_a", 1), ("proposal", "p5", "team_b", 1),
        ("proposal", "p6", "team_old", 1), ("proposal", "p7", "team_b", 1),
        ("project", "j1", None, 2), ("project", "j2", "team_b", 1),
        ("project", "j6", "team_old", 1),
    ):
        insert(con, "record_teams", {
            "entity_type": etype, "entity_id": uid(eid), "team_key": tkey, "version": version,
            "updated_by": "alice", "updated_at": T1, "changeset_id": None,
        })
    f_review = uid("f:review_state")
    insert(con, "field_definitions", {
        "id": f_review, "entity_type": "proposal", "key": "review_state",
        "label": "Review state", "type": "choice",
        "is_match_key": 0, "choices_json": json.dumps(["open", "in review", "done"]),
        "owner": "user", "created_by": "alice", "created_at": T1, "archived_at": None,
        "team_key": "team_a",
    })
    value("proposal", "p1", f_review, "in review", 1, "alice", T1)

    # personal field (contract v1.4): only alice (also a team_a member) can change it; bob (same
    # team, not the owner), carol and dave cannot.
    f_todo = uid("f:alice_todo")
    insert(con, "field_definitions", {
        "id": f_todo, "entity_type": "proposal", "key": "alice_todo",
        "label": "Alice's to-do", "type": "text",
        "is_match_key": 0, "choices_json": None,
        "owner": "user", "created_by": "alice", "created_at": T1, "archived_at": None,
        "team_key": None, "owner_user": "alice",
    })
    value("proposal", "p1", f_todo, "call the partner", 1, "alice", T1)

    # earlier acronyms (``acronym_history``; entity_type is the plural name)
    for etype, eid, acronym in (
        ("proposals", "p1", "ALPHA-OLD"), ("proposals", "p5", "ÄPSILON-ALT"),
        ("proposals", "p3", "BETA-HIST"), ("proposals", "p7", "LEAK-OLD"),
        ("projects", "j1", "ALPHA-P0"),
    ):
        insert(con, "acronym_history", {
            "entity_type": etype, "entity_id": uid(eid), "acronym": acronym,
            "first_seen_at": T0, "last_seen_at": T1,
        })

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
