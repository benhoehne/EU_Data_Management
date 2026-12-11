"""Steps A3/A4: PI normalisation, candidate generation, decisions, merge/undo, links."""
import json
import sqlite3

import pytest
from sqlalchemy import text
from typer.testing import CliRunner

from portal_sync.cli import app
from portal_sync.domain.entities import EntityType
from portal_sync.domain.matching_norm import normalise_pi, token_set_ratio
from portal_sync.persistence import database
from portal_sync.persistence.models import (
    MatchCandidate,
    MergeLog,
    Project,
    Proposal,
)
from portal_sync.services.importer import import_records
from portal_sync.services.links import link_by_number
from portal_sync.services.match_decisions import (
    apply_create_match,
    apply_decide_match,
    apply_undo_merge,
)
from portal_sync.services.matching import generate_candidates

ORG = "TEST_ORG"


# --- helpers ------------------------------------------------------------------------------

def add_proposal(session, pid, *, acronym="ACR", title="Some title", number=None, call="CALL-A",
                 topic=None, closure=None, key=None):
    session.add(Proposal(
        id=pid, organisation_key=ORG, source_key=key or pid, source_number=number,
        acronym=acronym, title=title, call_identifier=call, topic=topic,
        call_closure_date=closure, source_hash="h", normalizer_version="v",
        first_imported_at="2026-01-01T00:00:00Z"))
    session.flush()
    return pid


def add_project(session, pid, *, acronym="ACR", title="Some title", number=None, call="CALL-A"):
    session.add(Project(
        id=pid, organisation_key=ORG, source_key=pid, source_number=number, acronym=acronym,
        title=title, call_identifier=call, source_hash="h", normalizer_version="v",
        first_imported_at="2026-01-01T00:00:00Z"))
    session.flush()
    return pid


def field_id(session, etype, key="pi"):
    return session.execute(
        text("SELECT id FROM field_definitions WHERE entity_type=:t AND key=:k"),
        {"t": etype, "k": key}).scalar()


def set_value(session, etype, eid, value, *, key="pi", version=1, by="u1"):
    fid = field_id(session, etype, key)
    session.execute(text(
        "INSERT OR REPLACE INTO entity_field_values VALUES (:t,:e,:f,:v,:n,:b,'2026-01-02T00:00:00Z')"),
        {"t": etype, "e": eid, "f": fid, "v": value, "n": version, "b": by})
    session.flush()


def cands(session, status=None):
    q = session.query(MatchCandidate)
    if status:
        q = q.filter_by(status=status)
    return q.order_by(MatchCandidate.created_at, MatchCandidate.id).all()


def merged_into(session, pid):
    return session.execute(text("SELECT merged_into FROM proposals WHERE id=:i"),
                           {"i": pid}).scalar()


def state(session):
    """Everything a merge may touch, as comparable data."""
    out = {}
    for t in ("proposals", "entity_field_values", "proposal_project_links", "proposal_links",
              "sync_links", "match_candidates"):
        rows = session.execute(text(f"SELECT * FROM {t}")).mappings().all()
        out[t] = sorted(json.dumps(dict(r), sort_keys=True, default=str) for r in rows)
    return out


# --- normalisation ------------------------------------------------------------------------

@pytest.mark.parametrize("a,b", [
    ("Prof. Dr. Anna Müller", "anna mueller"),
    ("Müller, Anna", "Anna Müller"),
    ("  ANNA   MÜLLER ", "Anna Mueller"),
    ("PD Dr. Anna Müller", "Dr. Anna Mueller"),
    ("apl. Prof. Anna Müller", "Müller, Anna"),
    ("Dr. Anna Müller", "Anna Müller"),
    ("Anna\u00a0Müller", "Anna Müller"),  # NFKC: non-breaking space
    ("José Núñez", "Jose Nunez"),
    ("Prof. Dr. Dr. h.c. Weiß, Karl", "Karl Weiss"),
])
def test_pi_normalisation_equal(a, b):
    assert normalise_pi(a) == normalise_pi(b) is not None


@pytest.mark.parametrize("a,b", [
    ("Anna Müller", "Anna Schmidt"), ("Anna Müller", "Anne Müller"),
])
def test_pi_normalisation_different(a, b):
    assert normalise_pi(a) != normalise_pi(b)


@pytest.mark.parametrize("value", [None, "", "   ", "Prof. Dr."])
def test_pi_normalisation_empty(value):
    assert normalise_pi(value) is None


def test_token_set_ratio_order_insensitive():
    assert token_set_ratio("Alpha Beta Gamma", "gamma  alpha beta") == 1.0
    assert token_set_ratio("Alpha", "Zeta") < 0.5


# --- candidate generation -----------------------------------------------------------------

def _lifecycle_series(session):
    import_records(session, EntityType.PROPOSALS,
                   [{"internalId": "D-1", "acronym": "ALPHA", "title": "Alpha quantum project",
                     "status": "DRAFT", "call": "CALL-A", "topic": "T-1"}], ORG)
    import_records(session, EntityType.PROPOSALS,
                   [{"internalId": "S-9", "number": "111", "acronym": "ALPHAQ",
                     "title": "Alpha quantum project", "status": "SUBMITTED",
                     "call": "CALL-A", "topic": "T-1"}], ORG)
    return {p.internal_id: p.id for p in session.query(Proposal)}


def test_same_pi_same_call_renamed_acronym_is_same_proposal(session):
    ids = _lifecycle_series(session)
    for pid in ids.values():
        set_value(session, "proposal", pid, "Prof. Dr. Anna Müller")
    report = generate_candidates(session)
    [cand] = cands(session)
    assert (cand.kind, cand.status) == ("same_proposal", "open")
    assert {cand.left_id, cand.right_id} == set(ids.values())
    assert cand.score >= 0.5 and report.created == 1
    assert json.loads(cand.evidence_json)["swapped_lifecycle"] is True


def test_same_pi_different_call_is_resubmission_never_merged(session):
    add_proposal(session, "p1", acronym="ALPHA", title="Quantum sensing", call="CALL-A",
                 number="1")
    add_proposal(session, "p2", acronym="ALPHA", title="Quantum sensing", call="CALL-B",
                 number="2")
    for p in ("p1", "p2"):
        set_value(session, "proposal", p, "Müller, Anna")
    generate_candidates(session)
    [cand] = cands(session)
    assert cand.kind == "resubmission"
    res = apply_decide_match(session, candidate_id=cand.id, decision="accept",
                             base_status="open", author="u1")
    assert res.ok
    assert merged_into(session, "p1") is None and merged_into(session, "p2") is None
    assert session.query(MergeLog).count() == 0
    assert session.execute(text("SELECT COUNT(*) FROM proposal_links")).scalar() == 1


def test_different_pi_same_acronym_no_candidate(session):
    add_proposal(session, "p1", acronym="ALPHA", number="1")
    add_proposal(session, "p2", acronym="ALPHA", number="2")
    set_value(session, "proposal", "p1", "Anna Müller")
    set_value(session, "proposal", "p2", "Bernd Schmidt")
    generate_candidates(session)
    assert cands(session) == []


def test_no_pi_only_low_score_missing_pi_suggestion(session):
    add_proposal(session, "p1", acronym="ALPHA", title="Same title", number="1")
    add_proposal(session, "p2", acronym="ALPHA", title="Same title", number="2")
    generate_candidates(session)
    [cand] = cands(session)
    ev = json.loads(cand.evidence_json)
    assert ev["pi_missing"] is True and "add PI" in ev["hint"]
    assert 0 < cand.score <= 0.3 and cand.status == "open"


def test_missing_pi_pairs_only_compared_within_a_call_same_result_as_all_pairs(session):
    """Blocking by call (performance) yields exactly the candidates of the all-pairs scan."""
    from itertools import combinations

    from portal_sync.config import MatchingConfig
    from portal_sync.services import matching as m

    acronyms = ["ALPHA", "BETA", "GAMMA"]
    n = 0
    for call in ("CALL-A", "CALL-B", None, ""):
        for i in range(12):
            n += 1
            add_proposal(session, f"p{n:03d}", acronym=acronyms[i % 3],
                         title=f"Title {i % 4} about soil", number=str(n), call=call)
    set_value(session, "proposal", "p001", "Anna Muster")  # one side with PI, one without
    generate_candidates(session)
    got = {(c.left_id, c.right_id) for c in cands(session)}

    cfg = MatchingConfig()
    recs = m._load(session, "proposal", "proposals",
                   {"proposal": field_id(session, "proposal")},
                   {field_id(session, "proposal"): "pi"})
    expected = set()
    for a, b in combinations(recs, 2):
        left, right = sorted((a, b), key=lambda r: r.id)
        res = m._proposal_pair(left, right, set(), set(), cfg)
        floor = cfg.missing_pi_min_score if res and res[2].get("pi_missing") else 0.5
        if res and res[1] >= floor:
            expected.add((left.id, right.id))
    assert got == expected and got  # same set, and the case produces candidates at all


def test_two_drafts_same_pi_and_call_suggested_not_applied(session):
    add_proposal(session, "d1", acronym="ALPHA", title="Quantum sensing")
    add_proposal(session, "d2", acronym="ALPHA 2", title="Quantum sensing")
    for p in ("d1", "d2"):
        set_value(session, "proposal", p, "Anna Müller")
    generate_candidates(session)
    [cand] = cands(session)
    assert cand.kind == "same_proposal" and cand.status == "open"
    assert merged_into(session, "d1") is None and merged_into(session, "d2") is None
    assert session.query(MergeLog).count() == 0


def test_generation_is_idempotent_and_updates_open(session):
    add_proposal(session, "d1")
    add_proposal(session, "d2")
    for p in ("d1", "d2"):
        set_value(session, "proposal", p, "Anna Müller")
    generate_candidates(session)
    second = generate_candidates(session)
    assert len(cands(session)) == 1 and second.created == 0 and second.updated == 1


def test_thresholds_come_from_config(session):
    from portal_sync.config import MatchingConfig

    add_proposal(session, "d1")
    add_proposal(session, "d2")
    for p in ("d1", "d2"):
        set_value(session, "proposal", p, "Anna Müller")
    generate_candidates(session, MatchingConfig(min_score={"same_proposal": 0.99}))
    assert cands(session) == []


def test_rejected_pair_not_suggested_again_until_evidence_changes(session):
    add_proposal(session, "d1")
    add_proposal(session, "d2")
    for p in ("d1", "d2"):
        set_value(session, "proposal", p, "Anna Müller")
    generate_candidates(session)
    [cand] = cands(session)
    assert apply_decide_match(session, candidate_id=cand.id, decision="reject",
                              base_status="open", author="u1").ok
    again = generate_candidates(session)
    assert again.skipped_rejected == 1 and len(cands(session)) == 1
    # PI of one record changes materially and then matches again via a new spelling
    set_value(session, "proposal", "d1", "Anna Mueller-Schmidt", version=2)
    set_value(session, "proposal", "d2", "Mueller-Schmidt, Anna", version=2)
    generate_candidates(session)
    statuses = sorted(c.status for c in cands(session))
    assert statuses == ["open", "superseded"]


def test_pp_candidate_same_pi_without_number_link(session):
    add_proposal(session, "p1", acronym="ALPHA", title="Quantum sensing", number="1")
    add_project(session, "j1", acronym="ALPHA", title="Quantum sensing", number="999")
    set_value(session, "proposal", "p1", "Anna Müller")
    set_value(session, "project", "j1", "Müller, Anna")
    generate_candidates(session)
    [cand] = cands(session)
    assert (cand.kind, cand.left_id, cand.right_id) == ("proposal_project", "p1", "j1")
    assert apply_decide_match(session, candidate_id=cand.id, decision="accept",
                              base_status="open", author="u1").ok
    row = session.execute(text("SELECT link_source, candidate_id FROM proposal_project_links")
                          ).one()
    assert tuple(row) == ("candidate", cand.id)
    generate_candidates(session)  # already linked: no new suggestion
    assert len(cands(session)) == 1


def test_open_candidate_superseded_when_pi_changes(session):
    add_proposal(session, "d1")
    add_proposal(session, "d2")
    for p in ("d1", "d2"):
        set_value(session, "proposal", p, "Anna Müller")
    generate_candidates(session)
    set_value(session, "proposal", "d2", "Someone Else", version=2)
    generate_candidates(session)
    assert [c.status for c in cands(session)] == ["superseded"]


# --- decisions, merge, undo ---------------------------------------------------------------

def _pair_with_candidate(session):
    add_proposal(session, "old", acronym="ALPHA", title="Quantum sensing", number=None)
    add_proposal(session, "new", acronym="ALPHA", title="Quantum sensing", number="111")
    for p in ("old", "new"):
        set_value(session, "proposal", p, "Anna Müller")
    generate_candidates(session)
    [cand] = cands(session)
    return cand


def test_generate_never_merges_without_decision(session):
    _pair_with_candidate(session)
    assert merged_into(session, "old") is None and merged_into(session, "new") is None
    assert session.query(MergeLog).count() == 0


def test_concurrent_decisions_first_wins_second_conflict(session):
    cand = _pair_with_candidate(session)
    first = apply_decide_match(session, candidate_id=cand.id, decision="accept",
                               base_status="open", author="u1")
    second = apply_decide_match(session, candidate_id=cand.id, decision="reject",
                                base_status="open", author="u2")
    assert first.ok and second.status == "conflict" and "accepted" in second.reason
    assert session.get(MatchCandidate, cand.id).decided_by == "u1"
    assert session.query(MergeLog).count() == 1


def test_decide_requires_base_status_open(session):
    cand = _pair_with_candidate(session)
    res = apply_decide_match(session, candidate_id=cand.id, decision="accept",
                             base_status="accepted", author="u1")
    assert res.status == "conflict"
    assert session.get(MatchCandidate, cand.id).status == "open"
    missing = apply_decide_match(session, candidate_id="x", decision="accept",
                                base_status="open", author="u1")
    assert missing.status == "conflict"


def test_accept_merges_into_record_with_number_and_hides_other(session):
    cand = _pair_with_candidate(session)
    res = apply_decide_match(session, candidate_id=cand.id, decision="accept",
                             base_status="open", author="u1", changeset_id="cs-1")
    assert res.ok and res.detail["survivor_id"] == "new"
    assert merged_into(session, "old") == "new" and merged_into(session, "new") is None
    c = session.get(MatchCandidate, cand.id)
    assert (c.status, c.decided_by, c.decision_changeset_id) == ("accepted", "u1", "cs-1")


def test_merge_moves_fields_links_sync_links_aliases(session):
    cand = _pair_with_candidate(session)
    set_value(session, "proposal", "old", "Anna Müller")
    fid = session.execute(text(
        "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, owner,"
        " created_by, created_at) VALUES ('f-extra','proposal','note','Note','text',0,'user',"
        "'u','t') RETURNING id")).scalar()
    set_value(session, "proposal", "old", "only on old", key="note")
    add_project(session, "j1", number="5")
    session.execute(text(
        "INSERT INTO proposal_project_links (id, proposal_id, project_id) VALUES ('l1','old','j1')"))
    session.execute(text("INSERT INTO sync_targets (id,name,kind,created_at,enabled) "
                         "VALUES ('t1','x','excel','t',1)"))
    session.execute(text("INSERT INTO sync_links (id,target_id,entity_type,entity_id) "
                         "VALUES ('s1','t1','proposal','old')"))
    session.execute(text("INSERT INTO entity_aliases (organisation_key, entity_type, entity_id,"
                         " alias_kind, alias_value) VALUES ('O','proposals','old','draft_id','D')"))
    assert apply_decide_match(session, candidate_id=cand.id, decision="accept",
                              base_status="open", author="u1").ok
    assert session.execute(text(
        "SELECT entity_id FROM entity_field_values WHERE field_id=:f"), {"f": fid}).scalar() == "new"
    assert session.execute(text("SELECT proposal_id FROM proposal_project_links")).scalar() == "new"
    assert session.execute(text("SELECT entity_id FROM sync_links")).scalar() == "new"
    # aliases stay with the absorbed record: it keeps receiving its own portal updates
    assert session.execute(text("SELECT entity_id FROM entity_aliases")).scalar() == "old"


def test_field_value_collision_keeps_survivor_and_logs_conflict(session):
    cand = _pair_with_candidate(session)
    set_value(session, "proposal", "new", "keep me", key="pi", version=3)  # value for pi
    set_value(session, "proposal", "old", "other value", key="pi", version=2)
    res = apply_decide_match(session, candidate_id=cand.id, decision="accept",
                             base_status="open", author="u1")
    assert res.ok
    assert session.execute(text(
        "SELECT value, value_version FROM entity_field_values WHERE entity_id='new' "
        "AND field_id=:f"), {"f": field_id(session, "proposal")}).one() == ("keep me", 3)
    rows = session.execute(text(
        "SELECT old_value, new_value FROM edit_log WHERE op='merge_field_conflict'")).all()
    assert [tuple(r) for r in rows] == [("keep me", "other value")]
    detail = json.loads(session.query(MergeLog).one().detail_json)
    assert detail["conflicts"][0]["discarded_value"] == "other value"


def test_undo_restores_exactly(session):
    cand = _pair_with_candidate(session)
    set_value(session, "proposal", "old", "Old PI", version=4)   # collision at pi
    session.execute(text(
        "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, owner,"
        " created_by, created_at) VALUES ('f-x','proposal','x','X','text',0,'user','u','t')"))
    set_value(session, "proposal", "old", "moved", key="x")
    add_project(session, "j1", number="5")
    add_project(session, "j2", number="6")
    session.execute(text("INSERT INTO proposal_project_links (id, proposal_id, project_id) "
                         "VALUES ('l1','old','j1'), ('l2','old','j2'), ('l3','new','j2')"))
    session.execute(text("INSERT INTO sync_targets (id,name,kind,created_at,enabled) "
                         "VALUES ('t1','x','excel','t',1)"))
    session.execute(text("INSERT INTO sync_links (id,target_id,entity_type,entity_id) "
                         "VALUES ('s1','t1','proposal','old')"))
    add_proposal(session, "other", acronym="OTH", title="zzz")
    session.execute(text("INSERT INTO proposal_links (id,left_id,right_id,link_kind,created_by,"
                         "created_at) VALUES ('pl1','old','other','resubmission','u','t')"))
    session.execute(text("UPDATE proposals SET merged_into='old' WHERE id='other'"))
    before = state(session)
    log_res = apply_decide_match(session, candidate_id=cand.id, decision="accept",
                                 base_status="open", author="u1")
    merge_id = log_res.detail["merge_id"]
    assert state(session) != before
    assert merged_into(session, "other") == "new"  # chain re-pointed
    # undo also resets the (accepted) candidate; compare everything except that row
    res = apply_undo_merge(session, merge_id=merge_id, author="op")
    assert res.ok
    after, ref = state(session), dict(before)
    after.pop("match_candidates")
    ref.pop("match_candidates")
    assert after == ref
    log = session.get(MergeLog, merge_id)
    assert log.undone_by == "op" and log.undone_at
    assert session.get(MatchCandidate, cand.id).status == "rejected"
    again = apply_undo_merge(session, merge_id=merge_id, author="op")
    assert again.status == "conflict"
    generate_candidates(session)  # undone pair is not suggested again
    assert [c.status for c in cands(session)] == ["rejected"]


def test_undo_keeps_edits_made_after_merge(session):
    cand = _pair_with_candidate(session)
    session.execute(text(
        "INSERT INTO field_definitions (id, entity_type, key, label, type, is_match_key, owner,"
        " created_by, created_at) VALUES ('f-x','proposal','x','X','text',0,'user','u','t')"))
    set_value(session, "proposal", "old", "v1", key="x")
    res = apply_decide_match(session, candidate_id=cand.id, decision="accept",
                             base_status="open", author="u1")
    set_value(session, "proposal", "new", "edited later", key="x", version=2)
    assert apply_undo_merge(session, merge_id=res.detail["merge_id"], author="op").ok
    vals = dict(session.execute(text(
        "SELECT entity_id, value FROM entity_field_values WHERE field_id='f-x'")).all())
    assert vals == {"new": "edited later", "old": "v1"}


def test_undo_blocked_when_survivor_merged_later(session):
    cand = _pair_with_candidate(session)
    res = apply_decide_match(session, candidate_id=cand.id, decision="accept",
                             base_status="open", author="u1")
    add_proposal(session, "z", number="9")
    # z is the more recently seen record, so it survives and absorbs "new"
    session.execute(text("UPDATE proposals SET first_imported_at='2026-06-01T00:00:00Z' "
                         "WHERE id='z'"))
    apply_create_match(session, kind="duplicate", left_id="new", right_id="z", author="u2")
    assert merged_into(session, "new") == "z"
    out = apply_undo_merge(session, merge_id=res.detail["merge_id"], author="op")
    assert out.status == "conflict"


def test_create_match_creates_and_accepts(session):
    add_proposal(session, "a", number="1")
    add_proposal(session, "b", number=None, acronym="Q")
    res = apply_create_match(session, kind="duplicate", left_id="a", right_id="b",
                             author="u1", note="same thing", changeset_id="cs-9")
    assert res.ok
    [cand] = cands(session)
    assert (cand.status, cand.decided_by, cand.decision_changeset_id) == ("accepted", "u1", "cs-9")
    assert merged_into(session, "b") == "a"
    # follows merge_log: matching the absorbed record again resolves to the survivor -> conflict
    add_proposal(session, "c")
    res2 = apply_create_match(session, kind="duplicate", left_id="b", right_id="c", author="u2")
    assert res2.ok and merged_into(session, "c") == "a" or merged_into(session, "a") == "c"


def test_create_match_validations(session):
    add_proposal(session, "a")
    add_proposal(session, "b")
    add_project(session, "j")
    assert apply_create_match(session, kind="duplicate", left_id="a", right_id="a",
                              author="u").status == "conflict"
    assert apply_create_match(session, kind="duplicate", left_id="a", right_id="nope",
                              author="u").status == "conflict"
    assert apply_create_match(session, kind="bogus", left_id="a", right_id="b",
                              author="u").status == "conflict"
    # nothing was written by the failures
    assert cands(session) == []
    ok = apply_create_match(session, kind="proposal_project", left_id="a", right_id="j",
                            author="u")
    assert ok.ok
    assert session.execute(text("SELECT COUNT(*) FROM proposal_project_links")).scalar() == 1


def test_conflicting_merge_leaves_database_unchanged(session):
    cand = _pair_with_candidate(session)
    session.execute(text("UPDATE proposals SET merged_into='new' WHERE id='old'"))
    before = state(session)
    res = apply_decide_match(session, candidate_id=cand.id, decision="accept",
                             base_status="open", author="u1")
    assert res.status == "conflict"
    assert state(session) == before
    assert session.get(MatchCandidate, cand.id).status == "open"


def test_candidates_survive_publish(session, engine, tmp_path):
    cand = _pair_with_candidate(session)
    session.commit()
    dest = database.backup_database(engine.url.database, tmp_path / "snap.sqlite3")
    con = sqlite3.connect(dest)
    rows = con.execute("SELECT id, kind, status FROM match_candidates").fetchall()
    con.close()
    assert rows == [(cand.id, "duplicate", "open")]


# --- A4 -----------------------------------------------------------------------------------

def test_links_by_number_idempotent_unmatched_stay_unlinked(session):
    add_proposal(session, "p1", number="111")
    add_proposal(session, "p2", number="222")
    add_proposal(session, "p3", number=None)
    add_project(session, "j1", number="111")
    add_project(session, "j2", number="333")
    add_project(session, "j3", number=None)
    first = link_by_number(session)
    assert first.created == 1
    rows = session.execute(text(
        "SELECT proposal_id, project_id, link_source FROM proposal_project_links")).all()
    assert [tuple(r) for r in rows] == [("p1", "j1", "number")]
    second = link_by_number(session)
    assert second.created == 0 and second.already_linked == 1
    assert session.execute(text("SELECT COUNT(*) FROM proposal_project_links")).scalar() == 1


def test_cycle_matching_hook_creates_number_links(session):
    """Phase 3 of `cycle` must create the A4 links, not only `portal-sync matches generate`."""
    from portal_sync.ops.matching_hooks import load_hooks

    add_proposal(session, "p1", number="111")
    add_project(session, "j1", number="111")
    summary = load_hooks().generate_candidates(session, at="2026-01-01T00:00:00Z")
    assert "links by number: created=1" in summary
    rows = session.execute(text(
        "SELECT proposal_id, project_id, link_source FROM proposal_project_links")).all()
    assert [tuple(r) for r in rows] == [("p1", "j1", "number")]
    again = load_hooks().generate_candidates(session, at="2026-01-01T00:00:00Z")
    assert "created=0 already=1" in again


def test_links_by_number_skips_ambiguous_and_other_org(session):
    add_proposal(session, "p1", number="111")
    add_proposal(session, "p1b", number="111", key="other-key")
    add_project(session, "j1", number="111")
    report = link_by_number(session)
    assert report.created == 0 and report.ambiguous == 1
    # same number in a different organisation does not link
    session.execute(text("UPDATE proposals SET organisation_key='OTHER' WHERE id='p1b'"))
    session.execute(text("DELETE FROM proposals WHERE id='p1'"))
    assert link_by_number(session).created == 0


# --- CLI and migration --------------------------------------------------------------------

def _cli_env(tmp_path):
    db = tmp_path / "cli.sqlite3"
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        f'[portal]\norganisation_id = "{ORG}"\n[database]\npath = "{db.as_posix()}"\n',
        encoding="utf-8")
    engine = database.make_engine(db)
    database.upgrade_db(engine)
    return cfg, engine


def test_cli_list_show_accept_undo_reject(tmp_path):
    cfg, engine = _cli_env(tmp_path)
    with database.make_session_factory(engine)() as s:
        add_proposal(s, "old", acronym="A", title="Quantum sensing")
        add_proposal(s, "new", acronym="A", title="Quantum sensing", number="1")
        for p in ("old", "new"):
            set_value(s, "proposal", p, "Anna Müller")
        generate_candidates(s)
        s.commit()
        cid = cands(s)[0].id
    runner = CliRunner()
    base = ["--config", str(cfg)]
    out = runner.invoke(app, ["matches", "list", *base])
    assert out.exit_code == 0 and cid in out.output
    assert "duplicate" in runner.invoke(app, ["matches", "show", cid, *base]).output
    acc = runner.invoke(app, ["matches", "accept", cid, *base])
    assert acc.exit_code == 0, acc.output
    again = runner.invoke(app, ["matches", "accept", cid, *base])
    assert again.exit_code == 3
    with database.make_session_factory(engine)() as s:
        merge_id = s.query(MergeLog).one().id
        assert s.execute(text("SELECT COUNT(*) FROM applied_changesets")).scalar() == 2
    undo = runner.invoke(app, ["matches", "undo", merge_id, *base])
    assert undo.exit_code == 0, undo.output
    with database.make_session_factory(engine)() as s:
        assert merged_into(s, "old") is None
    gen = runner.invoke(app, ["matches", "generate", *base])
    assert gen.exit_code == 0 and "links by number" in gen.output
    rej = runner.invoke(app, ["matches", "reject", "nope", *base])
    assert rej.exit_code == 3
    engine.dispose()


def test_migration_0007_on_copy_and_downgrade(tmp_path):
    from alembic import command

    engine = database.make_engine(tmp_path / "m.sqlite3")
    database.upgrade_db(engine)
    with engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO proposals (id, organisation_key, source_key, source_hash, "
            "normalizer_version, record_version, first_imported_at) "
            "VALUES ('p','O','k','h','n',1,'t')")
        c.exec_driver_sql(
            "INSERT INTO projects (id, organisation_key, source_key, source_hash, "
            "normalizer_version, record_version, first_imported_at) "
            "VALUES ('j','O','k','h','n',1,'t')")
        c.exec_driver_sql("INSERT INTO proposal_project_links (id, proposal_id, project_id) "
                          "VALUES ('l','p','j')")
    command.downgrade(database._alembic_config(engine), "0006")
    with engine.connect() as c:
        cols = [r[1] for r in c.exec_driver_sql("PRAGMA table_info(proposal_project_links)")]
        assert "link_source" not in cols
        assert c.exec_driver_sql("SELECT COUNT(*) FROM proposal_project_links").scalar() == 1
    database.upgrade_db(engine)
    with engine.connect() as c:
        assert c.exec_driver_sql("PRAGMA user_version").scalar() == 1
        assert c.exec_driver_sql("SELECT link_source FROM proposal_project_links").scalar() is None
    engine.dispose()


def test_survivor_without_numbers_is_most_recently_seen(session):
    import_records(session, EntityType.PROPOSALS,
                   [{"internalId": "D-1", "acronym": "A", "status": "DRAFT"}], ORG)
    import_records(session, EntityType.PROPOSALS,
                   [{"internalId": "D-2", "acronym": "A", "status": "DRAFT"}], ORG)
    ids = {p.internal_id: p.id for p in session.query(Proposal)}
    res = apply_create_match(session, kind="duplicate", left_id=ids["D-1"],
                             right_id=ids["D-2"], author="u")
    assert res.detail["survivor_id"] == ids["D-2"]  # D-2 was seen in the latest run



# --- G2-prep: known gap, documented only (see docs/status/G2-prep.md) -------------------------

def _same_pi_one_numbered(session, *, acronym_b, title_b):
    add_proposal(session, "g1", acronym="ALPHA", title="Quantum sensing for medicine")
    add_proposal(session, "g2", acronym=acronym_b, title=title_b, number="777")
    for p in ("g1", "g2"):
        set_value(session, "proposal", p, "Anna Müller")


def test_same_pi_one_numbered_similar_title_is_duplicate_control(session):
    """Control: the same pair with a similar title is suggested (as 'duplicate')."""
    _same_pi_one_numbered(session, acronym_b="BETA", title_b="Quantum sensing for medicine II")
    generate_candidates(session)
    [cand] = cands(session)
    assert cand.kind == "duplicate"


def test_same_pi_no_numbers_title_changed_is_still_suggested_control(session):
    """Control: without any number the changed title does not matter (same call -> same_proposal)."""
    add_proposal(session, "g1", acronym="ALPHA", title="Quantum sensing for medicine")
    add_proposal(session, "g2", acronym="BETA", title="Neural interfaces for rehabilitation")
    for p in ("g1", "g2"):
        set_value(session, "proposal", p, "Anna Müller")
    generate_candidates(session)
    assert [c.kind for c in cands(session)] == ["same_proposal"]


@pytest.mark.xfail(strict=True, reason="G2 matching gap: same PI + same call + one portal number "
                   "+ changed title AND acronym gets no suggestion (_proposal_pair requires "
                   "similar title/acronym once a number exists); see docs/status/G2-prep.md")
def test_same_pi_same_call_one_numbered_title_changed_gets_suggestion(session):
    _same_pi_one_numbered(session, acronym_b="BETA",
                          title_b="Neural interfaces for rehabilitation")
    generate_candidates(session)
    assert len(cands(session)) == 1
