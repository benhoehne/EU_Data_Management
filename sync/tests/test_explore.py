from datetime import datetime
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from portal_sync.domain.entities import EntityType
from portal_sync.persistence import database
from portal_sync.persistence.models import Project, Proposal, ProposalPartner
from portal_sync.services import explore
from portal_sync.services.importer import import_records
from portal_sync.web.app import create_app

ORG = "TEST_ORG"
TZ = "Europe/Brussels"


def ms(year, month, day, hour=0, minute=0, tz="UTC"):
    from zoneinfo import ZoneInfo

    return int(datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(tz)).timestamp() * 1000)


def pclass(abbreviation):
    return {"abbreviation": abbreviation, "classId": "FPDivision",
            "description": f"{abbreviation} programme"}


def cls(abbreviation, description, class_id="Call"):
    return {"abbreviation": abbreviation, "description": description, "classId": class_id,
            "context": "HORIZON", "id": "1"}


def partner(pic, role, name, cost=None, ec=None, country="BE", status="ACTIVE"):
    return {
        "organisation": {"pic": pic, "legalName": name, "address": {"country": country}},
        "partnerRole": role, "partnerProjectStatus": status,
        "totalCost": cost, "requestedEcContribution": ec,
    }


PROPOSALS = [
    {"internalId": "P1", "number": "1001", "acronym": "ALPHA", "title": "Alpha study",
     "status": "Signed", "phase": "Grant Management", "program": pclass("HORIZON"),
     "fundingScheme": pclass("HORIZON-RIA"), "call": cls("CALL-A", "Call for Alpha research"),
     "topic": cls("TOPIC-1", "Understanding climate change", "FPDivision"),
     "submissionDate": ms(2024, 3, 1), "callClosureDate": ms(2024, 2, 20),
     "requestedEcContribution": 200000, "totalCost": 250000, "numberOfPartners": 2,
     "proposalPartnerList": [partner(ORG, "COORDINATOR", "Our University", 100, 80),
                             partner("999", "BENEFICIARY", "Other Partner", 150, 120, "DE")]},
    {"internalId": "P2", "number": "1002", "acronym": "BETA", "title": "=HYPERLINK(\"x\")",
     "status": " ", "phase": " ", "program": pclass("H2020"), "call": cls("CALL-B", "Second call"),
     "submissionDate": None, "callClosureDate": ms(2025, 5, 5),
     "requestedEcContribution": 50000.5, "totalCost": "75000.50",
     "proposalPartnerList": [partner(ORG, "BENEFICIARY", "Our University", 10, 5)]},
    {"internalId": "P3", "number": "1003", "acronym": "GAMMA", "title": "Gamma",
     "status": "Informed (Rejected)", "phase": "Evaluation", "program": pclass("HORIZON"),
     "call": cls("CALL-A", "Call for Alpha research"), "submissionDate": ms(2024, 12, 31, 23, 30),
     "callClosureDate": ms(2024, 12, 1), "requestedEcContribution": None, "totalCost": None,
     "proposalPartnerList": [partner("111", "COORDINATOR", "Elsewhere")]},
]
PROJECTS = [
    {"internalId": "R1", "number": "9001", "acronym": "DELTA", "title": "Delta", "status": "Signed",
     "phase": "Grant Management", "program": pclass("HORIZON"), "startDate": ms(2024, 1, 1, 0, 0, TZ),
     "totalCost": 1000, "requestedEcContribution": 800,
     "partners": [partner(ORG, "COORDINATOR", "Our University", 600, 500)]},
    {"internalId": "R2", "number": "9002", "acronym": "EPS", "title": "Epsilon", "status": "Cancelled",
     "phase": "Archive", "program": pclass("FP7"), "startDate": ms(2023, 12, 31, 23, 59, TZ),
     "totalCost": 0, "requestedEcContribution": 0, "partners": []},
]


@pytest.fixture
def populated(session):
    import_records(session, EntityType.PROPOSALS, [dict(p) for p in PROPOSALS], ORG)
    import_records(session, EntityType.PROJECTS, [dict(p) for p in PROJECTS], ORG)
    # a second organisation must never leak into results
    other = dict(PROPOSALS[0], internalId="X1", number="7777", acronym="LEAK")
    import_records(session, EntityType.PROPOSALS, [other], "OTHER_ORG")
    return session


def run(session, entity, params=(), **kwargs):
    ctx = explore.make_context(session, entity, ORG, TZ)
    query = explore.parse_query(entity, list(params))
    return explore.run_query(session, query, ctx, **kwargs), query, ctx


def acronyms(page):
    return [row["acronym"] for row in page.rows]



# ----------------------------------------------------------------------------- query layer


def test_organisation_isolation_and_default_sort(populated):
    page, _, _ = run(populated, EntityType.PROPOSALS)
    assert page.total == 3
    assert "LEAK" not in acronyms(page)
    # default: call closure, newest first
    assert acronyms(page) == ["BETA", "GAMMA", "ALPHA"]


def test_multi_filter_and_blank_handling(populated):
    page, _, _ = run(populated, EntityType.PROPOSALS, [("status_code", "Signed")])
    assert acronyms(page) == ["ALPHA"]
    page, _, _ = run(populated, EntityType.PROPOSALS, [("status_code", explore.BLANK)])
    assert acronyms(page) == ["BETA"]  # ' ' is treated as blank
    page, _, _ = run(
        populated, EntityType.PROPOSALS,
        [("status_code", "Signed"), ("status_code", explore.BLANK)],
    )
    assert sorted(acronyms(page)) == ["ALPHA", "BETA"]


def test_programme_filter_uses_abbreviation_not_json(populated):
    page, _, _ = run(populated, EntityType.PROPOSALS, [("program_code", "HORIZON")])
    assert sorted(acronyms(page)) == ["ALPHA", "GAMMA"]
    assert page.rows[0]["program_code"] == "HORIZON"


def test_date_range_uses_local_day_boundaries_inclusively(populated):
    # GAMMA was submitted 2024-12-31 23:30 UTC = 2025-01-01 00:30 in Brussels
    page, _, _ = run(populated, EntityType.PROPOSALS, [("submission_date_min", "2025-01-01")])
    assert acronyms(page) == ["GAMMA"]
    page, _, _ = run(populated, EntityType.PROPOSALS, [("submission_date_max", "2024-12-31")])
    assert acronyms(page) == ["ALPHA"]
    page, _, _ = run(
        populated, EntityType.PROJECTS,
        [("start_date_min", "2024-01-01"), ("start_date_max", "2024-01-01")],
    )
    assert acronyms(page) == ["DELTA"]  # local midnight start is inside its own day
    page, _, _ = run(populated, EntityType.PROJECTS, [("start_date_max", "2023-12-31")])
    assert acronyms(page) == ["EPS"]


def test_money_range_compares_numerically_and_excludes_null(populated):
    page, _, _ = run(populated, EntityType.PROPOSALS, [("total_cost_min", "100000")])
    assert acronyms(page) == ["ALPHA"]  # 75000.50 < 100000 numerically (not as text)
    page, _, _ = run(populated, EntityType.PROPOSALS, [("total_cost_max", "80000")])
    assert acronyms(page) == ["BETA"]  # NULL cost (GAMMA) is not 'cheaper'


def test_zero_money_is_a_value_not_blank(populated):
    page, _, _ = run(populated, EntityType.PROJECTS, [("total_cost_max", "0")])
    assert acronyms(page) == ["EPS"]
    assert page.rows[0]["total_cost"] == 0.0


def test_contains_and_search_cover_partners_and_escape_wildcards(populated):
    page, _, _ = run(populated, EntityType.PROPOSALS, [("call_identifier_contains", "call-a")])
    assert sorted(acronyms(page)) == ["ALPHA", "GAMMA"]
    page, _, _ = run(populated, EntityType.PROPOSALS, [("q", "other partner")])
    assert acronyms(page) == ["ALPHA"]
    page, _, _ = run(populated, EntityType.PROPOSALS, [("q", "111")])
    assert acronyms(page) == ["GAMMA"]  # partner PIC
    page, _, _ = run(populated, EntityType.PROPOSALS, [("q", "%")])
    assert page.total == 0  # '%' is literal, not a wildcard


def test_own_role_and_own_share(populated):
    page, _, _ = run(populated, EntityType.PROPOSALS, [("own_role", "Coordinator")])
    assert acronyms(page) == ["ALPHA"]
    page, _, _ = run(populated, EntityType.PROPOSALS, [("own_role", explore.BLANK)])
    assert acronyms(page) == ["GAMMA"]  # we are not a partner there
    page, _, _ = run(
        populated, EntityType.PROPOSALS,
        [("own_total_cost_min", "50"), ("columns", "acronym,own_total_cost,own_role")],
    )
    assert acronyms(page) == ["ALPHA"]
    assert page.rows[0]["own_total_cost"] == 100.0


def test_facets_ignore_their_own_filter_but_respect_others(populated):
    ctx = explore.make_context(populated, EntityType.PROPOSALS, ORG, TZ)
    query = explore.parse_query(
        EntityType.PROPOSALS, [("status_code", "Signed"), ("program_code", "H2020")]
    )
    facets = explore.facets(populated, query, ctx)
    status = {item["value"]: item["count"] for item in facets["status_code"]}
    # status facet respects programme=H2020 only (BETA, blank status), not its own selection
    assert status == {explore.BLANK: 1}
    programme = {item["value"]: item["count"] for item in facets["program_code"]}
    assert programme == {"HORIZON": 1}  # respects status=Signed


def test_pagination_is_stable_and_nulls_sort_last(populated):
    ctx = explore.make_context(populated, EntityType.PROPOSALS, ORG, TZ)
    seen = []
    for page_no in (1, 2, 3):
        query = explore.parse_query(
            EntityType.PROPOSALS,
            [("sort", "submission_date"), ("dir", "desc"), ("page", str(page_no)), ("page_size", "1")],
        )
        seen += acronyms(explore.run_query(populated, query, ctx))
    assert seen == ["GAMMA", "ALPHA", "BETA"]  # BETA has no submission date -> last


def test_projects_are_in_latest_import_flag(populated):
    page, _, _ = run(populated, EntityType.PROJECTS, [("in_latest_import", "yes")])
    assert page.total == 2
    import_records(populated, EntityType.PROJECTS, [dict(PROJECTS[0])], ORG)
    page, _, _ = run(populated, EntityType.PROJECTS, [("in_latest_import", "no")])
    assert acronyms(page) == ["EPS"]
    assert populated.query(Project).count() == 2  # never deleted


@pytest.mark.parametrize(
    "params",
    [
        [("nope", "x")],
        [("sort", "nope")],
        [("dir", "sideways")],
        [("page", "0")],
        [("page_size", "100000")],
        [("columns", "title,nope")],
        [("title_contains", "x")],
        [("title", "x")],
        [("status_code_min", "1")],
        [("total_cost_min", "abc")],
        [("submission_date_min", "31.12.2024")],
    ],
)
def test_invalid_parameters_are_rejected_not_ignored(populated, params):
    ctx = explore.make_context(populated, EntityType.PROPOSALS, ORG, TZ)
    with pytest.raises(explore.FilterError):
        query = explore.parse_query(EntityType.PROPOSALS, params)
        explore.run_query(populated, query, ctx)


def test_sql_injection_attempt_is_inert(populated):
    page, _, _ = run(populated, EntityType.PROPOSALS, [("q", "'; DROP TABLE proposals; --")])
    assert page.total == 0
    assert populated.query(Proposal).count() == 4


# ----------------------------------------------------------------------------- web + excel


@pytest.fixture
def client(tmp_path, example_config):
    path = tmp_path / "web.sqlite3"
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    factory = database.make_session_factory(engine)
    with factory() as session:
        import_records(session, EntityType.PROPOSALS, [dict(p) for p in PROPOSALS], ORG)
        import_records(session, EntityType.PROJECTS, [dict(p) for p in PROJECTS], ORG)
        import_records(
            session, EntityType.PROPOSALS,
            [dict(PROPOSALS[0], internalId="X1", number="7777", acronym="LEAK")], "OTHER_ORG",
        )
    engine.dispose()
    example_config.database.path = str(path)
    example_config.ui.timezone = TZ
    return TestClient(create_app(example_config), base_url="http://127.0.0.1:8765")


def test_meta_and_rows_endpoints(client):
    meta = client.get("/api/meta").json()
    assert meta["datasets"]["proposals"]["count"] == 3
    assert meta["datasets"]["projects"]["count"] == 2
    assert any(c["key"] == "own_role" for c in meta["datasets"]["proposals"]["columns"])
    data = client.get("/api/proposals/rows", params={"status_code": "Signed"}).json()
    assert data["total"] == 1 and data["rows"][0]["acronym"] == "ALPHA"
    assert data["rows"][0]["call_closure_date"] == "2024-02-20"


def test_bad_parameters_give_400_and_unknown_dataset_404(client):
    assert client.get("/api/proposals/rows", params={"bogus": "1"}).status_code == 400
    assert client.get("/api/proposals/facets", params={"sort": "bogus"}).status_code == 400
    assert client.get("/api/proposals/export.xlsx", params={"page": "x"}).status_code == 400
    assert client.get("/api/unknown/rows").status_code == 404


def test_host_header_and_security_headers(client, example_config):
    evil = TestClient(create_app(example_config), base_url="http://evil.example")
    assert evil.get("/api/meta").status_code == 400
    response = client.get("/")
    assert response.status_code == 200
    assert "script-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def test_static_files_are_served_and_path_traversal_blocked(client):
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/..%2Fapp.py").status_code == 404
    assert client.get("/static/nope.js").status_code == 404


def test_api_is_read_only(client):
    for method in (client.post, client.put, client.delete, client.patch):
        assert method("/api/proposals/rows").status_code in (404, 405)


def test_record_endpoint_returns_partners_history_and_hides_other_org(client):
    rows = client.get("/api/proposals/rows", params={"q": "alpha study"}).json()["rows"]
    assert len(rows) == 1
    record = client.get(f"/api/proposals/record/{rows[0]['_id']}").json()
    assert record["fields"]["own_role"]["value"] == "Coordinator"
    assert {p["name"] for p in record["partners"]} == {"Our University", "Other Partner"}
    assert [p["own"] for p in record["partners"] if p["name"] == "Our University"] == [True]
    assert record["history"][0]["type"] == "created"
    assert client.get("/api/proposals/record/does-not-exist").status_code == 404


def test_export_contains_exactly_the_filtered_rows_with_filter_sheet(client):
    response = client.get(
        "/api/proposals/export.xlsx",
        params=[("program_code", "HORIZON"), ("columns", "acronym,total_cost,call_closure_date"),
                ("sort", "acronym"), ("dir", "asc"), ("page", "2"), ("page_size", "1")],
    )
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    assert "2rows" in response.headers["content-disposition"]  # paging is ignored
    workbook = load_workbook(BytesIO(response.content))
    data = workbook["Proposals"]
    assert [c.value for c in data[1]] == ["Local ID", "Acronym", "Total cost", "Call closure"]
    assert [(r[1].value, r[2].value) for r in data.iter_rows(min_row=2)] == [("ALPHA", 250000), ("GAMMA", None)]
    assert data["C2"].number_format == "#,##0.00"
    assert str(data["D2"].value)[:10] == "2024-02-20"
    info = {r[0].value: r[1].value for r in workbook["Filter"].iter_rows()}
    assert info["Rows"] == "2" and info["Programme"] == "HORIZON"
    assert info["Entity"] == "proposals"


def test_export_keeps_formula_like_text_literal(client):
    response = client.get("/api/proposals/export.xlsx", params={"q": "beta", "columns": "title"})
    workbook = load_workbook(BytesIO(response.content))
    cell = workbook["Proposals"]["B2"]
    assert cell.value == '=HYPERLINK("x")'
    assert cell.data_type == "s"


def test_export_refuses_oversized_result(client, monkeypatch):
    monkeypatch.setattr(explore, "MAX_EXPORT_ROWS", 1)
    response = client.get("/api/proposals/export.xlsx")
    assert response.status_code == 400
    assert "Too many rows" in response.json()["detail"]


def test_database_connection_is_read_only(example_config, tmp_path):
    path = tmp_path / "ro.sqlite3"
    engine = database.make_engine(path)
    database.upgrade_db(engine)
    engine.dispose()
    readonly = database.make_readonly_engine(path)
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    with readonly.connect() as connection, pytest.raises(OperationalError):
        connection.execute(text("DELETE FROM proposals"))
        connection.commit()
    with pytest.raises(FileNotFoundError):
        database.make_readonly_engine(tmp_path / "missing.sqlite3")


def test_partner_rebuild_maps_real_structure(session):
    from portal_sync.services.rebuild import rebuild_partners

    import_records(session, EntityType.PROPOSALS, [dict(PROPOSALS[0])], ORG, retain_raw_exports=True)
    session.query(ProposalPartner).update({"name": None, "role": None, "country": None})
    session.commit()
    result = rebuild_partners(session, ORG, retain_raw_exports=True)
    assert result[0].rebuilt == 1
    rows = {p.source_key: p for p in session.query(ProposalPartner)}
    assert rows[ORG].name == "Our University" and rows[ORG].role == "COORDINATOR"
    assert rows["999"].country == "DE" and rows["999"].total_cost == "150"


# ----------------------------------------------------------------------------- classification parts


def test_call_and_topic_are_split_into_code_and_title(populated):
    page, _, _ = run(
        populated, EntityType.PROPOSALS,
        [("q", "alpha study"), ("columns", "call_identifier,call_title,topic,topic_title,program_name")],
    )
    assert page.rows[0]["call_identifier"] == "CALL-A"
    assert page.rows[0]["call_title"] == "Call for Alpha research"
    assert page.rows[0]["topic"] == "TOPIC-1"
    assert page.rows[0]["topic_title"] == "Understanding climate change"
    assert page.rows[0]["program_name"] == "HORIZON programme"
    for row in page.rows:
        assert not any(isinstance(v, str) and v.startswith("{") for v in row.values())


def test_call_filters_match_code_and_title_separately_never_json_keys(populated):
    page, _, _ = run(populated, EntityType.PROPOSALS, [("call_identifier_contains", "call-a")])
    assert sorted(acronyms(page)) == ["ALPHA", "GAMMA"]
    page, _, _ = run(populated, EntityType.PROPOSALS, [("call_title_contains", "second")])
    assert acronyms(page) == ["BETA"]
    # the title words must not match the code filter, and JSON keys must match nothing
    page, _, _ = run(populated, EntityType.PROPOSALS, [("call_identifier_contains", "second")])
    assert page.total == 0
    for noise in ("classId", "description", "abbreviation"):
        page, _, _ = run(populated, EntityType.PROPOSALS, [("call_identifier_contains", noise)])
        assert page.total == 0
        page, _, _ = run(populated, EntityType.PROPOSALS, [("q", noise)])
        assert page.total == 0


def test_free_text_search_finds_call_and_topic_titles(populated):
    page, _, _ = run(populated, EntityType.PROPOSALS, [("q", "climate change")])
    assert acronyms(page) == ["ALPHA"]
    page, _, _ = run(populated, EntityType.PROPOSALS, [("q", "topic-1")])
    assert acronyms(page) == ["ALPHA"]


def test_missing_topic_is_blank_in_both_parts(populated):
    page, _, _ = run(
        populated, EntityType.PROPOSALS,
        [("q", "gamma"), ("columns", "topic,topic_title")],
    )
    assert page.rows[0]["topic"] is None and page.rows[0]["topic_title"] is None


def test_python_and_sql_extraction_agree_on_odd_values(session):
    from sqlalchemy import select

    from portal_sync.domain.classification import classification_parts
    from portal_sync.persistence.models import Proposal

    odd = [
        None, "", "   ", "PLAIN-CODE", "  spaced  ", "123", "[1, 2]", "true", "null", "{bad json",
        '{"abbreviation": "A", "description": "B"}',
        '{"abbreviation": "  A  ", "description": "  "}',
        '{"abbreviation": null, "description": "only description"}',
        '{"abbreviation": 42, "description": true}',
        '{"abbreviation": {"x": 1}, "description": [1]}',
        "{}",
    ]
    for index, value in enumerate(odd):
        session.add(Proposal(
            id=f"odd-{index}", organisation_key=ORG, source_key=f"K{index}", source_hash="h",
            normalizer_version="v", record_version=1, first_imported_at="2024-01-01T00:00:00+00:00",
            call_identifier=value,
        ))
    session.commit()
    ctx = explore.make_context(session, EntityType.PROPOSALS, ORG, TZ)
    by_key = explore.column_map(EntityType.PROPOSALS)
    for key, index in (("call_identifier", 0), ("call_title", 1)):
        sql = dict(session.execute(select(Proposal.id, explore.raw_expr(by_key[key], ctx))).all())
        for position, value in enumerate(odd):
            expected = classification_parts(value)[index]
            assert sql[f"odd-{position}"] == expected, (key, value)
    assert classification_parts('{"abbreviation": 42}')[0] == "42"
    assert classification_parts('{"abbreviation": true}')[0] is None
    assert classification_parts("PLAIN-CODE") == ("PLAIN-CODE", None)


def test_facet_style_columns_use_code_not_json(populated):
    ctx = explore.make_context(populated, EntityType.PROPOSALS, ORG, TZ)
    facets = explore.facets(populated, explore.parse_query(EntityType.PROPOSALS, []), ctx)
    assert {i["value"] for i in facets["program_code"]} == {"HORIZON", "H2020"}


def test_merged_records_are_hidden_in_the_web_ui_like_in_the_explorer(client, example_config):
    import sqlite3

    rows = client.get("/api/proposals/rows", params={"page_size": 50}).json()
    assert rows["total"] == 3
    victim = next(r for r in rows["rows"] if r["acronym"] == "BETA")
    survivor = next(r for r in rows["rows"] if r["acronym"] == "ALPHA")
    con = sqlite3.connect(example_config.database.path)
    with con:
        con.execute("UPDATE proposals SET merged_into = ? WHERE id = ?", (survivor["_id"], victim["_id"]))
    con.close()
    after = client.get("/api/proposals/rows", params={"page_size": 50}).json()
    assert after["total"] == 2 and "BETA" not in [r["acronym"] for r in after["rows"]]
    assert client.get("/api/proposals/rows", params={"q": "beta"}).json()["total"] == 0
    facet = client.get("/api/proposals/facets").json()
    assert sum(item["count"] for item in facet["status_code"]) == 2
    assert client.get(f"/api/proposals/record/{victim['_id']}").status_code == 404
    assert client.get(f"/api/proposals/record/{survivor['_id']}").status_code == 200
    export = client.get("/api/proposals/export.xlsx")
    assert export.status_code == 200
    sheet = load_workbook(BytesIO(export.content))["Proposals"]
    assert sheet.max_row == 3  # header + 2 visible rows


def test_sql_fold_and_typed_parsers_follow_the_documented_grammar():
    """The Rust twins (``explorer-core/src/db.rs``) pin the same probe lists."""
    assert [explore.fold_text(v) for v in ("Ökologie", "ÄÖÜ", "STRASSE", "Straße", "ẞ", "İ", "ΟΔΥΣΣΕΥΣ")] == [
        "ökologie", "äöü", "strasse", "straße", "ß", "i̇", "οδυσσευς",
    ]
    assert explore.fold_text(None) is None and explore.fold_text(5) == 5
    good = {"9": 9.0, "10": 10.0, "-1.5": -1.5, "+2": 2.0, ".5": 0.5, "5.": 5.0, "1e1": 10.0, "1E-1": 0.1}
    for text, number in good.items():
        assert explore.parse_number(text) == number, text
    for bad in ("", " ", "abc", "12,5", "1 000", "1_0", "nan", "inf", "-", ".", "e5", "1e", "1e999", "--1",
                "1.2.3", " 1", "1\t", "١٢"):
        assert explore.parse_number(bad) is None, bad
    assert explore.parse_day_text("2026-03-09") == "2026-03-09"
    for bad in ("", "2026-3-9", "20260309", "2026-02-30", "0000-01-01", "31.12.2025", " 2026-03-09", "٢٠٢٦-٠٣-٠٩"):
        assert explore.parse_day_text(bad) is None, bad
