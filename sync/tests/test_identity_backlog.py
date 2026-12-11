"""Identity backlog: deterministic survivor, no duplicate PI row after a merge, absorbed
records keep receiving portal updates (owner decision 2026-12-11)."""
import itertools

import pytest
from sqlalchemy import text
from test_matching import ORG, add_proposal, field_id, set_value

from portal_sync.domain.entities import EntityType
from portal_sync.persistence.models import Proposal
from portal_sync.services.importer import import_records
from portal_sync.services.match_decisions import apply_create_match, apply_undo_merge
from portal_sync.services.merge import choose_survivor


def _vals(session, eid):
    return {r[0]: (r[1], r[2]) for r in session.execute(text(
        "SELECT field_id, value, value_version FROM entity_field_values WHERE entity_id=:e"),
        {"e": eid})}


# --- 1. deterministic survivor --------------------------------------------------------------

@pytest.mark.parametrize("order", [("a", "b"), ("b", "a")])
def test_survivor_tie_break_is_stable_and_argument_order_independent(session, order):
    # no number, same timestamps: the lower source_key wins (ids are random in production,
    # so give the ids the opposite order to prove they are not used)
    add_proposal(session, "z-id", key="KEY-1")
    add_proposal(session, "a-id", key="KEY-2")
    assert choose_survivor(session, "proposal", *("z-id" if o == "a" else "a-id" for o in order)) \
        == ("z-id", "a-id")


def test_survivor_pairwise_result_is_a_total_order(session):
    """Insertion order (and therefore random ids) does not matter: the lowest key always wins."""
    for pid, key in (("p3", "K-3"), ("p1", "K-1"), ("p2", "K-2")):
        add_proposal(session, pid, key=key)
    for a, b in itertools.permutations(["p1", "p2", "p3"], 2):
        survivor, _absorbed = choose_survivor(session, "proposal", a, b)
        assert survivor == min(a, b)


def test_survivor_prefers_number_then_recent_presence_before_key(session):
    add_proposal(session, "n", key="K-9", number="5")
    add_proposal(session, "k", key="K-1")
    assert choose_survivor(session, "proposal", "k", "n") == ("n", "k")


# --- 2. duplicate PI row ----------------------------------------------------------------------

def _pair(session):
    add_proposal(session, "old", number=None, key="K-OLD")
    add_proposal(session, "new", number="111", key="K-NEW")
    session.execute(text(
        "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, owner,"
        " created_by, created_at) VALUES ('f-x','proposal','x','X','text',0,'user','u','t')"))
    for p in ("old", "new"):
        set_value(session, "proposal", p, "Anna Müller", version=2)
    set_value(session, "proposal", "old", "only old", key="x")


def test_merge_leaves_no_identical_duplicate_and_undo_restores_it(session):
    _pair(session)
    before_old, before_new = _vals(session, "old"), _vals(session, "new")
    res = apply_create_match(session, kind="duplicate", left_id="old", right_id="new", author="u")
    assert res.ok and res.detail["survivor_id"] == "new"
    pi = field_id(session, "proposal")
    # the survivor holds the PI; the absorbed record keeps no identical row
    assert pi in _vals(session, "new") and pi not in _vals(session, "old")
    assert _vals(session, "new")[pi] == before_new[pi]
    assert _vals(session, "old") == {}  # the only-on-old value moved to the survivor
    undo = apply_undo_merge(session, merge_id=res.detail["merge_id"], author="u")
    assert undo.ok
    assert _vals(session, "old") == before_old
    assert _vals(session, "new") == before_new


# --- 3. absorbed record keeps receiving portal updates ----------------------------------------

REC_OLD = {"internalId": "A-1", "businessIdentifier": "SEP-1", "acronym": "OLD",
           "title": "Quantum sensing", "status": "DRAFT"}
REC_NEW = {"internalId": "A-2", "number": "222", "businessIdentifier": "SEP-2", "acronym": "NEW",
           "title": "Quantum sensing", "status": "SUBMITTED"}


def _merged_imports(session):
    import_records(session, EntityType.PROPOSALS, [REC_OLD, REC_NEW], ORG)
    ids = {p.internal_id: p for p in session.query(Proposal)}
    old, new = ids["A-1"].id, ids["A-2"].id
    for p in (old, new):
        set_value(session, "proposal", p, "Anna Müller")
    res = apply_create_match(session, kind="duplicate", left_id=old, right_id=new, author="u")
    assert res.ok and res.detail["survivor_id"] == new
    return old, new, res.detail["merge_id"]


def _row(session, pid):
    return session.get(Proposal, pid)


def test_portal_update_for_absorbed_record_hits_absorbed_row_only(session):
    old, new, merge_id = _merged_imports(session)
    session.expire_all()
    surv_before = (_row(session, new).record_version, _row(session, new).title,
                   _vals(session, new))
    changed = dict(REC_OLD, title="Quantum sensing, retitled", status="SUBMITTED")
    out = import_records(session, EntityType.PROPOSALS, [changed, REC_NEW], ORG)
    assert (out.changed, out.unchanged, out.new) == (1, 1, 0)
    session.expire_all()
    assert _row(session, old).record_version == 2
    assert _row(session, old).title == "Quantum sensing, retitled"
    assert _row(session, old).merged_into == new  # still hidden
    assert (_row(session, new).record_version, _row(session, new).title,
            _vals(session, new)) == surv_before
    # undo gives back the up-to-date absorbed record
    assert apply_undo_merge(session, merge_id=merge_id, author="u").ok
    session.expire_all()
    assert _row(session, old).title == "Quantum sensing, retitled"
    assert _row(session, old).merged_into is None


def test_absorbed_record_found_by_alias_when_its_key_changes(session):
    old, new, _ = _merged_imports(session)
    # the portal renumbers the absorbed record's internalId; its businessIdentifier alias
    # still identifies it, and the alias must lead to the absorbed row, not the survivor
    moved = dict(REC_OLD, internalId="A-1b", title="Renamed in portal")
    out = import_records(session, EntityType.PROPOSALS, [moved, REC_NEW], ORG)
    assert (out.new, out.changed, out.linked) == (0, 1, 1)
    session.expire_all()
    assert _row(session, old).title == "Renamed in portal"
    assert _row(session, new).title == "Quantum sensing"
    assert session.query(Proposal).count() == 2
