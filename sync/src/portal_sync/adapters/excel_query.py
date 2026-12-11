"""Ad-hoc Excel export of a filtered view (explorer download).

Unlike ``adapters/excel.py`` this is not a checkpointed sync output: it writes no state,
only reads. Numbers stay numbers and dates become real Excel dates; every text cell is
forced to a string so values such as ``=HYPERLINK(...)`` stay literal.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from io import BytesIO

from openpyxl import Workbook
from sqlalchemy.orm import Session

from ..services import explore


def _write_cell(sheet, row: int, column: int, value, kind: str):
    cell = sheet.cell(row=row, column=column)
    if value is None:
        return cell
    if kind in ("date_ms", "day"):
        try:
            cell.value = date.fromisoformat(value)
            cell.number_format = "yyyy-mm-dd"
            return cell
        except (TypeError, ValueError):
            pass
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        cell.value = value
        if kind == "money":
            cell.number_format = "#,##0.00"
        return cell
    cell.value = str(value)
    cell.data_type = "s"
    cell.number_format = "@"
    return cell


def export_query_xlsx(
    session: Session,
    query: explore.Query,
    ctx: explore.Context,
    *,
    now: datetime | None = None,
) -> tuple[bytes, int]:
    """Return (xlsx bytes, row count) for every row matching ``query`` (no paging)."""
    page = explore.run_query(session, query, ctx, limit_all=True)
    columns = explore.column_map(query.entity, query.user_fields)
    moment = now or datetime.now(UTC)

    workbook = Workbook()
    data = workbook.active
    data.title = query.entity.value.capitalize()
    headers = ["Local ID"] + [columns[key].label for key in page.columns]
    for index, header in enumerate(headers, start=1):
        _write_cell(data, 1, index, header, "text")
    for r, row in enumerate(page.rows, start=2):
        _write_cell(data, r, 1, row["_id"], "text")
        for c, key in enumerate(page.columns, start=2):
            _write_cell(data, r, c, row[key], columns[key].kind)
    data.freeze_panes = "B2"
    if page.rows:
        data.auto_filter.ref = data.dimensions

    info = workbook.create_sheet("Filter")
    local = moment.astimezone(ctx.tz).strftime("%Y-%m-%d %H:%M %Z")
    facts = [
        ("Entity", query.entity.value),
        ("Exported", local),
        ("Rows", str(page.total)),
        ("Latest import finished", explore._iso_to_local(ctx.latest_finished_at, ctx.tz) or "unknown"),
        ("Sorted by", f"{columns[query.sort].label} ({query.direction})"),
        ("Timezone for dates", str(ctx.tz)),
        ("", ""),
        ("Filters", "(none)" if not explore.describe_filters(query) else ""),
    ]
    facts += explore.describe_filters(query)
    for r, (label, value) in enumerate(facts, start=1):
        _write_cell(info, r, 1, label, "text")
        _write_cell(info, r, 2, value, "text")
    info.column_dimensions["A"].width = 26
    info.column_dimensions["B"].width = 70

    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue(), page.total
