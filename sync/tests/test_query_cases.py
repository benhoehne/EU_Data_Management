"""Shared query parity cases (plan B3): ``contracts/fixtures/query_cases.json``.

The same file is executed by the Rust query layer (``explorer-core/tests/query_parity.rs``).
Both sides must produce the committed golden values: total, ids in order, visible rows and facet
counts.  After a deliberate change, regenerate the expectations (and review the diff by hand)::

    UPDATE_QUERY_CASES=1 pytest tests/test_query_cases.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
from pathlib import Path

import pytest

from portal_sync.domain.entities import EntityType
from portal_sync.persistence import database
from portal_sync.services import explore

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
CASES_FILE = CONTRACTS / "fixtures" / "query_cases.json"


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_fixture_db", CONTRACTS / "fixtures" / "build_fixture_db.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def fixture_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("fixture") / "fixture.sqlite3"
    _builder().build(path)
    return path


@pytest.fixture(scope="module")
def session(fixture_db):
    engine = database.make_readonly_engine(fixture_db)
    factory = database.make_session_factory(engine)
    with factory() as session:
        yield session
    engine.dispose()


def _load() -> dict:
    return json.loads(CASES_FILE.read_text(encoding="utf-8"))


def run_case(session, spec: dict, case: dict) -> dict:
    """Execute one case and return the observable result (what the golden file stores)."""
    entity = EntityType(case["entity"])
    ctx = explore.make_context(session, entity, spec["organisation_key"], spec["timezone"])
    params = [tuple(pair) for pair in case["params"]]
    try:
        query = explore.parse_query(entity, params, user_fields=explore.load_user_fields(session, entity))
        page = explore.run_query(session, query, ctx)
    except explore.FilterError:
        return {"error": True}
    result = {
        "total": page.total,
        "columns": page.columns,
        "ids": [row["_id"] for row in page.rows],
        "rows": [[row[key] for key in page.columns] for row in page.rows],
    }
    if case.get("facets"):
        result["facets"] = explore.facets(session, query, ctx)
    return result


def _labels(fixture_db: Path, ids: list[str]) -> list[str]:
    """Acronyms for the ids, only to make the golden file readable for human review."""
    con = sqlite3.connect(fixture_db)
    try:
        lookup = {}
        for table in ("proposals", "projects"):
            lookup.update(dict(con.execute(f"SELECT id, acronym FROM {table}")))
    finally:
        con.close()
    return [lookup[i] for i in ids]


def user_column_attrs(session, attr: str = "team_key") -> dict:
    """Column-chooser attribute (``team_key``, contract v1.3; ``owner_user``, v1.4) of the
    user-field columns."""
    out = {}
    for entity in (EntityType.PROPOSALS, EntityType.PROJECTS):
        fields = explore.load_user_fields(session, entity)
        out[entity.value] = {
            c.key: getattr(c, attr) for c in explore.columns_for(entity, fields)
            if c.key.startswith(explore.USER_FIELD_PREFIX)
        }
    return out


def test_user_field_columns_carry_the_team_key(session):
    """Golden attribute shared with Rust (``query_parity.rs``): global fields have no team."""
    spec = _load()
    actual = user_column_attrs(session)
    owners = user_column_attrs(session, "owner_user")
    if os.environ.get("UPDATE_QUERY_CASES"):
        spec["column_team_keys"] = actual
        spec["column_owner_users"] = owners
        CASES_FILE.write_text(
            json.dumps(spec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return
    assert actual == spec["column_team_keys"]
    assert actual["proposals"]["field:review_state"] == "team_a"
    assert actual["proposals"]["field:notes"] is None
    assert owners == spec["column_owner_users"]  # contract v1.4: personal fields
    assert owners["proposals"]["field:alice_todo"] == "alice"
    assert owners["proposals"]["field:review_state"] is None


def test_query_cases_match_the_golden_file(session, fixture_db):
    spec = _load()
    updating = bool(os.environ.get("UPDATE_QUERY_CASES"))
    failures = []
    for case in spec["cases"]:
        actual = run_case(session, spec, case)
        if updating:
            expect = {"error": True} if actual.get("error") else {
                "total": actual["total"], "columns": actual["columns"],
                "labels": _labels(fixture_db, actual["ids"]), "ids": actual["ids"],
                "rows": actual["rows"], **({"facets": actual["facets"]} if "facets" in actual else {}),
            }
            case["expect"] = expect
            case.pop("expect_error", None)
            continue
        expected = case["expect"]
        if expected.get("error"):
            if not actual.get("error"):
                failures.append(f"{case['name']}: expected an error")
            continue
        for key in ("total", "columns", "ids", "rows", "facets"):
            if expected.get(key) != actual.get(key):
                failures.append(f"{case['name']}: {key} differs")
        if _labels(fixture_db, actual["ids"]) != expected["labels"]:
            failures.append(f"{case['name']}: labels differ")
    if updating:
        CASES_FILE.write_text(
            json.dumps(spec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return
    assert not failures, "\n".join(failures)


def test_cases_are_not_vacuous():
    """A parity case that always returns nothing (or everything) proves nothing."""
    spec = _load()
    named = {case["name"]: case for case in spec["cases"]}
    visible = {"proposals": 5, "projects": 6}  # merged + other-organisation rows excluded
    interesting = [
        c for c in spec["cases"]
        if not c["expect"].get("error")
        and c["params"] and not any(k in ("page", "page_size", "sort", "dir", "columns") for k, _ in c["params"])
    ]
    assert len(interesting) >= 40
    empty_allowed = {
        "search_percent_is_literal", "search_underscore_is_literal", "search_sql_injection_inert",
        "search_archived_field_is_not_searched", "search_hidden_merged_record",
        "search_other_organisation", "search_partner_key_partial_is_not_a_match",
        "call_code_never_matches_json_keys", "call_code_never_matches_title_words",
        "submission_local_day_max_before", "changed_at_max_before",
        "search_ss_does_not_match_sharp_s", "search_acronym_history_hidden_merged_record",
        "search_acronym_history_other_organisation", "search_acronym_history_other_entity_type",
        "contact_merged_proposal_contact_not_on_project", "contact_earlier_linked_proposal_not_used",
    }
    for case in interesting:
        total = case["expect"]["total"]
        if case["name"] in empty_allowed:
            assert total == 0, case["name"]
            continue
        assert 0 < total, f"{case['name']} is empty"
    # at least one case selects a strict, non-empty subset
    assert any(0 < c["expect"]["total"] < visible[c["entity"]] for c in interesting)
    assert named["proposals_default"]["expect"]["total"] == visible["proposals"]
    assert named["projects_default"]["expect"]["total"] == visible["projects"]


# ----------------------------------------------------------------------------- export parity


def _normalise_cell(value):
    """Typed cell value as stored in the golden file: dates as ``{"date": ...}``."""
    from datetime import date, datetime

    if isinstance(value, datetime):
        return {"date": value.date().isoformat()}
    if isinstance(value, date):
        return {"date": value.isoformat()}
    if value == "":
        return None
    return value


def read_export(content: bytes, sheet_name: str) -> dict:
    from io import BytesIO

    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(content))
    assert workbook.sheetnames == [sheet_name, "Filter"]
    data = [[_normalise_cell(c.value) for c in row] for row in workbook[sheet_name].iter_rows()]
    filter_rows = [
        [_normalise_cell(c.value) for c in row] for row in workbook["Filter"].iter_rows()
    ]
    return {"sheet": sheet_name, "rows": data, "filter": filter_rows}


def run_export(session, spec: dict, case: dict) -> dict:
    from datetime import datetime

    from portal_sync.adapters.excel_query import export_query_xlsx

    entity = EntityType(case["entity"])
    ctx = explore.make_context(session, entity, spec["organisation_key"], spec["timezone"])
    query = explore.parse_query(
        entity, [tuple(p) for p in case["params"]],
        user_fields=explore.load_user_fields(session, entity),
    )
    now = datetime.fromisoformat(case["now"])
    content, count = export_query_xlsx(session, query, ctx, now=now)
    result = read_export(content, entity.value.capitalize())
    assert count == len(result["rows"]) - 1
    return result


def test_export_cases_match_the_golden_file(session):
    spec = _load()
    updating = bool(os.environ.get("UPDATE_QUERY_CASES"))
    failures = []
    for case in spec["exports"]:
        actual = run_export(session, spec, case)
        if updating:
            case["expect"] = actual
        elif case["expect"] != actual:
            failures.append(case["name"])
    if updating:
        CASES_FILE.write_text(
            json.dumps(spec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return
    assert not failures, failures


def test_export_literal_text_and_real_dates():
    spec = _load()
    by_name = {c["name"]: c for c in spec["exports"]}
    rows = by_name["export_formula_like_text_stays_literal"]["expect"]["rows"]
    assert rows[1][1] == '=HYPERLINK("http://example.invalid")'
    assert rows[1][2] == "=1+1"
    dates = by_name["export_dates_and_money"]["expect"]["rows"]
    assert {"date": "2026-01-10"} in [r[2] for r in dates]


# ----------------------------------------------------------------------------- derived columns


def _expect(name: str) -> dict:
    return {c["name"]: c for c in _load()["cases"]}[name]["expect"]


def test_call_year_is_the_first_dash_20yy_group():
    probes = {
        "ERC-2026-STG": 2026, "HORIZON-CL4-2024-DATA-01": 2024, "X-2021-Y-2024": 2021,
        "SYN-CALL-1": None, "H2020-RIA": None, "ERC2026": None, "A-1999-B": None,
        "A-20x6": None, "A-20٢٦": None, "": None, None: None,
    }
    for text, want in probes.items():
        assert explore.call_year(text) == want, text


def test_derived_columns_are_read_per_row_from_the_own_partner_row():
    rows = {r[0]: r for r in _expect("derived_columns_proposals")["rows"]}
    # acronym, own_role, own_requested_ec, granted_ec, call_year
    assert rows["ALPHA"][1:4] == ["Coordinator", 80000.0, 500000.0]  # granted: linked project j1
    assert rows["BETA"][1:4] == ["Beneficiary", 5.0, 42000.5]
    assert rows["GAMMA"][1:4] == [None, None, None]  # no own partner row; linked project has none
    assert rows["EPSILON"][3] is None  # two links: j5 has an own row but is not used
    assert [rows[a][4] for a in ("ALPHA", "EPSILON", "GAMMA", "ZETA")] == [None, 2025, 2026, 2019]
    projects = {r[0]: r for r in _expect("derived_columns_projects")["rows"]}
    assert projects["ALPHA"][1:4] == ["Coordinator", 500000.0, 500000.0]
    assert projects["THETA"][1:4] == ["Associated", 7.25, 7.25]


def test_carry_over_rules():
    rows = {r[0]: r for r in _expect("carry_over_columns_projects")["rows"]}
    # acronym, pi, notes, priority, amount
    assert rows["ALPHA"][1:3] == ["Erika Mustermann", "own project note"]  # own value wins
    assert rows["DELTA"][1] == "Prof. Dr. Max Beispiel" and rows["DELTA"][3] == "medium"  # inherited
    assert rows["DELTA-DUP"][1:] == [None] * 4  # two links: no carry-over
    assert rows["ETA"][1:] == [None] * 4  # the only linked proposal is merged
    assert rows["THETA"][2] == "needs Ökologie review"  # same key and type
    assert rows["THETA"][4] is None  # ``amount`` is text here, a number on the proposal
    for name in ("carry_over_not_with_two_links", "carry_over_not_from_merged_proposal",
                 "carry_over_not_on_type_mismatch"):
        assert _expect(name)["total"] == 0
    # sort and facets use the effective value
    assert [r[1] for r in _expect("carry_over_sort_uses_effective_value")["rows"]][:2] == [
        "Erika Mustermann", "Prof. Dr. Max Beispiel"]
    facet = {i["value"]: i["count"] for i in _expect("carry_over_choice_filter_facets")["facets"]["field:priority"]}
    assert facet == {"high": 1, "medium": 1, "(blank)": 4}


def test_contact_person_rules():
    """Contract v1.7: proposals show the own partner row's contact; projects the contact of ONE
    linked, non-merged proposal (latest submission, then lowest id), unlinked projects none."""
    proposals = {r[0]: r[1:] for r in _expect("contact_columns_proposals")["rows"]}
    assert proposals["ALPHA"] == [
        "anna.example@example.org", "Anna Example", "Participant Representative"]
    assert proposals["BETA"][1] == "Bruno"  # first name only: no trailing blank
    assert proposals["ZETA"] == [None, None, None]  # own row without contactInfo
    projects = {r[0]: r[1:] for r in _expect("contact_columns_projects")["rows"]}
    assert projects["ALPHA"] == proposals["ALPHA"]  # one link
    assert projects["DELTA"] == proposals["BETA"]
    # two links (GAMMA submitted 2024-12-31, EPSILON 2025-01-01): the later submission wins
    assert projects["DELTA-DUP"] == proposals["EPSILON"]
    assert projects["ETA"] == [None, None, None]  # only link is a merged (absorbed) proposal
    assert projects["IOTA"] == [None, None, None]  # unlinked
    assert _expect("contact_search_email_projects_via_link")["total"] == 1
    for name in ("contact_merged_proposal_contact_not_on_project",
                 "contact_earlier_linked_proposal_not_used"):
        assert _expect(name)["total"] == 0
    for name in ("error_contact_email_multi", "error_contact_role_contains"):
        assert _expect(name)["error"] is True
