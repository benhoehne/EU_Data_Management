import copy
import json
from pathlib import Path

import pytest
from openpyxl import load_workbook
from sqlalchemy import func, select

from portal_sync.adapters.excel import export_excel
from portal_sync.domain.entities import EntityType
from portal_sync.errors import ConfigurationError
from portal_sync.persistence.models import ExcelExportState, ExportRun, Proposal
from portal_sync.services.importer import import_records
from portal_sync.services.parser import extract_records

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ORG = "TEST_ORG"


def _records(entity_type):
    filename = "proposals.json" if entity_type is EntityType.PROPOSALS else "projects.json"
    roots = (
        ["proposalList", "odsOrganisationProposal"]
        if entity_type is EntityType.PROPOSALS
        else ["projectList", "odsUserProject"]
    )
    payload = json.loads((FIXTURES / filename).read_text(encoding="utf-8"))
    return extract_records(payload, entity_type, roots)


def _import_all(session):
    import_records(session, EntityType.PROPOSALS, _records(EntityType.PROPOSALS), ORG)
    import_records(session, EntityType.PROJECTS, _records(EntityType.PROJECTS), ORG)


def test_snapshot_is_scoped_atomic_and_formula_safe(session, tmp_path):
    _import_all(session)
    import_records(session, EntityType.PROPOSALS, _records(EntityType.PROPOSALS), "OTHER_ORG")
    proposal = session.scalars(
        select(Proposal).where(Proposal.organisation_key == ORG, Proposal.internal_id == "P-1001")
    ).one()
    proposal.title = "=HYPERLINK(\"https://invalid.example\",\"click\")"
    session.commit()

    output = tmp_path / "snapshot.xlsx"
    result = export_excel(session, output, organisation_key=ORG)
    assert result.row_count == 3
    assert result.path == output
    assert not list(tmp_path.glob("*.tmp"))

    workbook = load_workbook(output, data_only=False)
    assert workbook.sheetnames == ["Proposals", "Projects"]
    proposals = workbook["Proposals"]
    projects = workbook["Projects"]
    assert proposals.max_row == 3
    assert projects.max_row == 2
    assert proposals["F2"].value == proposal.title
    assert proposals["F2"].data_type == "s"
    assert proposals["D2"].value == "1010101010101010"
    assert all(
        cell.data_type == "s" for row in proposals for cell in row if cell.value is not None
    )
    workbook.close()


def test_delta_requires_snapshot_and_rejects_unknown_profile(session, tmp_path):
    _import_all(session)
    with pytest.raises(ConfigurationError, match="requires a successful snapshot"):
        export_excel(session, tmp_path / "delta.xlsx", mode="delta", organisation_key=ORG)
    with pytest.raises(ConfigurationError, match="Unknown Excel profile"):
        export_excel(session, tmp_path / "bad.xlsx", profile="other", organisation_key=ORG)
    assert not (tmp_path / "delta.xlsx").exists()


def test_delta_contains_latest_changed_state_and_change_report(session, tmp_path):
    records = _records(EntityType.PROPOSALS)
    import_records(session, EntityType.PROPOSALS, records, ORG)
    export_excel(session, tmp_path / "snapshot.xlsx", organisation_key=ORG)

    changed = copy.deepcopy(records)
    changed[0]["title"] = "Changed title"
    import_records(session, EntityType.PROPOSALS, changed, ORG)
    result = export_excel(
        session, tmp_path / "delta.xlsx", mode="delta", organisation_key=ORG
    )
    assert result.row_count == 1

    workbook = load_workbook(tmp_path / "delta.xlsx")
    assert workbook["Proposals"].max_row == 2
    assert workbook["Proposals"]["F2"].value == "Changed title"
    assert workbook["Projects"].max_row == 1
    assert workbook["Changes"].max_row == 2
    assert workbook["Changes"]["D2"].value == "updated"
    assert workbook["Changes"]["F2"].value == "2"
    assert workbook["Changes"]["G2"].value == '["title"]'
    workbook.close()

    state = session.scalars(select(ExcelExportState)).all()
    assert len(state) == 2
    changed_state = next(row for row in state if row.confirmed_version == 2)
    assert changed_state.entity_type == "proposals"
    assert session.scalar(select(func.count()).select_from(ExportRun)) == 2


def test_repeated_delta_is_empty_but_successfully_checkpointed(session, tmp_path):
    _import_all(session)
    export_excel(session, tmp_path / "snapshot.xlsx", organisation_key=ORG)
    first = export_excel(session, tmp_path / "empty.xlsx", mode="delta", organisation_key=ORG)
    second = export_excel(session, tmp_path / "empty.xlsx", mode="delta", organisation_key=ORG)
    assert first.row_count == second.row_count == 0
    workbook = load_workbook(tmp_path / "empty.xlsx")
    assert workbook["Proposals"].max_row == 1
    assert workbook["Projects"].max_row == 1
    assert workbook["Changes"].max_row == 1
    workbook.close()
    assert session.scalar(select(func.count()).select_from(ExportRun)) == 3


def test_snapshot_expands_classification_json_and_epoch_dates(session, tmp_path):
    records = _records(EntityType.PROJECTS)
    records[0]["call"] = {"abbreviation": "CALL-X", "description": "The X call", "classId": "Call", "id": "9"}
    records[0]["program"] = {"abbreviation": "HORIZON", "description": "Horizon Europe", "id": "1"}
    records[0]["startDate"] = 1704063600000  # 2023-12-31T23:00:00Z
    import_records(session, EntityType.PROJECTS, records, ORG)
    export_excel(session, tmp_path / "snapshot.xlsx", organisation_key=ORG)
    sheet = load_workbook(tmp_path / "snapshot.xlsx")["Projects"]
    header = [c.value for c in sheet[1]]
    row = {name: cell.value for name, cell in zip(header, sheet[2])}
    assert row["call_identifier"] == "CALL-X" and row["call_title"] == "The X call"
    assert row["program_code"] == "HORIZON" and row["program_name"] == "Horizon Europe"
    assert row["start_date"] == "2023-12-31"
    assert not any(isinstance(v, str) and v.startswith("{") for v in row.values())
