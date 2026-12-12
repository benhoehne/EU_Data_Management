"""Read-only query layer for the data explorer: filters, sorting, facets, export rows.

Design rules:
- Only whitelisted columns/filters exist. Unknown or malformed parameters raise
  ``FilterError`` (never ignored), so a typo cannot silently widen an export.
- All values are bound parameters; user text never reaches SQL as code.
- Portal dates are epoch milliseconds (text); day boundaries use the configured zone.
- Money is decimal text, cast to REAL only for comparing/sorting.
- Text search/contains is Unicode case-insensitive: both sides are folded with the registered SQL
  function ``ufold`` (``str.lower()``; the Rust twin uses ``str::to_lowercase``). SQLite's own
  ``lower()``/``LIKE`` only fold ASCII. ``ß`` is NOT folded to ``ss`` (lowercase, not casefold).
- Own organisation: the "own" partner row of a record is the partner row whose ``source_key``
  (PIC) equals the record's own ``organisation_key`` - per row, no global setting, no hardcoded PIC.
  Derived read-only columns: ``own_role``, ``own_total_cost``, ``own_requested_ec``,
  ``granted_ec`` (project: own row; proposal: own row of the single linked project), ``call_year``,
  ``contact_email``/``contact_name``/``contact_role`` (contact person of the own proposal partner
  row; a project takes it from its linked proposal, see ``_contact_value`` and ``contracts/schema.md``),
  ``assigned_team``/``assigned_team_label``/``assigned_team_inherited`` (team of the record, contract
  v1.8: own team, else for a project the team of its linked proposal; see ``_assigned_team``).
- Carry-over: a project's *effective* user-field value is its own value, else the value of the
  single linked, non-merged proposal's field with the same key and type (see ``contracts/schema.md``).
- User fields of type ``number``/``date`` sort and filter by value (registered SQL functions
  ``unum``/``uday``); unparsable values are blank for sorting/filtering and shown as text.
"""
from __future__ import annotations

import math
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Engine,
    Float,
    Integer,
    case,
    cast,
    desc,
    event,
    exists,
    func,
    literal,
    or_,
    select,
)
from sqlalchemy.orm import Session, aliased

from ..domain.entities import EntityType
from ..persistence.models import (
    AcronymHistory,
    EntityFieldValue,
    FieldDefinition,
    ImportRun,
    Project,
    ProjectPartner,
    Proposal,
    ProposalPartner,
    ProposalProjectLink,
    RecordPresence,
    RecordTeam,
    Team,
)

BLANK = "(blank)"
USER_FIELD_PREFIX = "field:"
# ``entity_field_values.entity_type`` is singular (contract), ``EntityType.value`` is plural.
SINGULAR = {EntityType.PROPOSALS: "proposal", EntityType.PROJECTS: "project"}
# Choice/user/bool user fields get a multi-select filter + facet; the rest a contains filter.
ENUM_FIELD_TYPES = frozenset({"choice", "user", "bool"})
MAX_PAGE_SIZE = 500
MAX_EXPORT_ROWS = 100_000
RESERVED = frozenset({"sort", "dir", "page", "page_size", "columns"})

MODELS = {EntityType.PROPOSALS: Proposal, EntityType.PROJECTS: Project}
PARTNERS = {
    EntityType.PROPOSALS: (ProposalPartner, "proposal_id"),
    EntityType.PROJECTS: (ProjectPartner, "project_id"),
}
SEARCH_ATTRS = (
    "acronym", "title", "source_number", "business_identifier", "internal_id", "summary",
)
# Classification objects are stored as JSON; each column key maps to the part it shows.
CLASSIFICATION_PARTS = {
    "program_code": "abbreviation", "program_name": "description",
    "funding_scheme": "abbreviation", "funding_scheme_name": "description",
    "call_identifier": "abbreviation", "call_title": "description",
    "topic": "abbreviation", "topic_title": "description",
}


class FilterError(ValueError):
    """Invalid or unknown filter/sort/column parameter."""


# ----------------------------------------------------------------------------- SQL functions
# Registered on every SQLite connection (see ``_register``). Rust registers the same functions
# (``explorer-core/src/db.rs``); the grammar below must stay identical on both sides.

_DAY_SHAPE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)
_NUMBER_CHARS = frozenset("0123456789+-.eE")
_CALL_YEAR = re.compile(r"-(20[0-9]{2})", re.ASCII)


def fold_text(value):
    """Search/sort fold: Unicode lower case. NULL and non-text pass through unchanged."""
    return value.lower() if isinstance(value, str) else value


def parse_number(value) -> float | None:
    """Strict decimal number or ``None``: ``[+-]digits[.digits][e[+-]digits]``, finite, no
    thousands separators, no ``nan``/``inf``, no decimal comma."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value
        if not text or not all(c in _NUMBER_CHARS for c in text):
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def parse_day_text(value) -> str | None:
    """``YYYY-MM-DD`` that is a real calendar date (year 1..9999) or ``None``."""
    if not isinstance(value, str):
        return None
    text = value
    if not _DAY_SHAPE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def call_year(value) -> int | None:
    """First ``-20YY`` group (ASCII digits) of a call abbreviation, else ``None``."""
    if not isinstance(value, str):
        return None
    match = _CALL_YEAR.search(value)
    return int(match.group(1)) if match else None


@event.listens_for(Engine, "connect")
def _register(dbapi_conn, _record):
    if isinstance(dbapi_conn, sqlite3.Connection):
        dbapi_conn.create_function("ufold", 1, fold_text, deterministic=True)
        dbapi_conn.create_function("unum", 1, parse_number, deterministic=True)
        dbapi_conn.create_function("uday", 1, parse_day_text, deterministic=True)
        dbapi_conn.create_function("callyear", 1, call_year, deterministic=True)


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: str  # text | enum | date_ms | date_iso | money | int | flag | number | day
    attr: str | None = None  # model attribute; None = derived
    filter: str | None = None  # None | multi | contains | range
    default: bool = True
    team_key: str | None = None  # user-field columns of a team field (contract v1.3); else None
    owner_user: str | None = None  # user-field columns of a personal field (contract v1.4)


def _c(key, label, kind, attr="same", filter=None, default=True):
    return Column(key, label, kind, key if attr == "same" else attr, filter, default)


CONTACT_COLUMNS = ("contact_email", "contact_name", "contact_role")
TEAM_COLUMNS = ("assigned_team", "assigned_team_label", "assigned_team_inherited")


def _common_tail(contact_default: bool) -> tuple[Column, ...]:
    return COMMON_TAIL_HEAD + (
        _c("contact_email", "Contact e-mail", "text", None, "contains", contact_default),
        _c("contact_name", "Contact name", "text", None, "contains", contact_default),
        _c("contact_role", "Contact role", "enum", None, "multi", contact_default),
        _c("assigned_team", "Team", "enum", None, "multi"),
        _c("assigned_team_label", "Team name", "text", None, None, False),
        _c("assigned_team_inherited", "Team inherited", "flag", None, "multi", False),
    ) + COMMON_TAIL_REST


COMMON_TAIL_HEAD = (
    _c("own_total_cost", "Our total cost", "money", None, "range", default=False),
    _c("own_requested_ec", "Requested EU contribution (own)", "money", None, "range",
       default=False),
    _c("granted_ec", "Granted EU contribution (own)", "money", None, "range"),
    _c("call_year", "Call year", "int", None, "range"),
    _c("own_role", "Role", "enum", None, "multi"),
)
COMMON_TAIL_REST = (
    _c("in_latest_import", "In latest import", "flag", None, "multi"),
    _c("first_imported_at", "First imported", "date_iso", filter="range", default=False),
    _c("source_changed_at", "Changed (imported)", "date_iso", filter="range", default=False),
    _c("record_version", "Version", "int", default=False),
    _c("internal_id", "Internal ID", "text", default=False),
)
COLUMNS: dict[EntityType, tuple[Column, ...]] = {
    EntityType.PROPOSALS: (
        _c("source_number", "Number", "text"),
        _c("acronym", "Acronym", "text"),
        _c("title", "Title", "text"),
        _c("status_code", "Status", "enum", filter="multi"),
        _c("phase", "Phase", "enum", filter="multi"),
        _c("program_code", "Programme", "enum", filter="multi"),
        _c("program_name", "Programme name", "text", "program_code", "contains", False),
        _c("funding_scheme", "Funding scheme", "enum", filter="multi"),
        _c("funding_scheme_name", "Funding scheme name", "text", "funding_scheme",
           "contains", False),
        _c("call_identifier", "Call", "text", filter="contains"),
        _c("call_title", "Call title", "text", "call_identifier", "contains", False),
        _c("topic", "Topic", "text", filter="contains"),
        _c("topic_title", "Topic title", "text", "topic", "contains", False),
        _c("submission_date", "Submitted", "date_ms", filter="range"),
        _c("call_closure_date", "Call closure", "date_ms", filter="range"),
        _c("requested_ec_contribution", "Requested EC contribution", "money", filter="range"),
        _c("total_cost", "Total cost", "money", filter="range"),
        _c("duration", "Duration", "int", filter="range", default=False),
        _c("number_of_partners", "Partners", "int", filter="range", default=False),
    ) + _common_tail(True),
    EntityType.PROJECTS: (
        _c("source_number", "Number", "text"),
        _c("acronym", "Acronym", "text"),
        _c("title", "Title", "text"),
        _c("status_code", "Status", "enum", filter="multi"),
        _c("phase", "Phase", "enum", filter="multi"),
        _c("program_code", "Programme", "enum", filter="multi"),
        _c("program_name", "Programme name", "text", "program_code", "contains", False),
        _c("funding_scheme", "Funding scheme", "enum", filter="multi"),
        _c("funding_scheme_name", "Funding scheme name", "text", "funding_scheme",
           "contains", False),
        _c("call_identifier", "Call", "text", filter="contains"),
        _c("call_title", "Call title", "text", "call_identifier", "contains", False),
        _c("topic", "Topic", "text", filter="contains"),
        _c("topic_title", "Topic title", "text", "topic", "contains", False),
        _c("start_date", "Start", "date_ms", filter="range"),
        _c("end_date", "End", "date_ms", filter="range", default=False),
        _c("effective_closure_date", "Effective closure", "date_ms", filter="range",
           default=False),
        _c("requested_ec_contribution", "Requested EC contribution", "money", filter="range"),
        _c("total_cost", "Total cost", "money", filter="range"),
        _c("duration", "Duration", "int", filter="range", default=False),
        _c("partner_rows", "Partners (listed)", "int", None, "range"),
    ) + _common_tail(False),
}


@dataclass(frozen=True)
class UserField:
    """A non-archived user field (contract ``field_definitions``) shown as an extra column."""

    id: str
    key: str
    label: str
    type: str
    team_key: str | None = None  # contract v1.3: NULL = global field
    owner_user: str | None = None  # contract v1.4: creator of a personal field


def load_user_fields(session: Session, entity: EntityType) -> tuple[UserField, ...]:
    rows = session.execute(
        select(FieldDefinition.id, FieldDefinition.key, FieldDefinition.label,
               FieldDefinition.type, FieldDefinition.team_key,
               FieldDefinition.owner_user)
        .where(FieldDefinition.entity_type == SINGULAR[entity], FieldDefinition.archived_at.is_(None))
        .order_by(FieldDefinition.key)
    )
    return tuple(UserField(*row) for row in rows)


def user_field_column(field_: UserField) -> Column:
    """number/date fields sort and filter by value (range); choice/user/bool are multi-select."""
    if field_.type == "number":
        kind, filter_ = "number", "range"
    elif field_.type == "date":
        kind, filter_ = "day", "range"
    elif field_.type in ENUM_FIELD_TYPES:
        kind, filter_ = "enum", "multi"
    else:
        kind, filter_ = "text", "contains"
    return Column(USER_FIELD_PREFIX + field_.key, field_.label, kind, field_.id, filter_, False,
                  field_.team_key, field_.owner_user)


def columns_for(entity: EntityType, user_fields: tuple[UserField, ...] = ()) -> tuple[Column, ...]:
    return COLUMNS[entity] + tuple(user_field_column(f) for f in user_fields)


def column_map(entity: EntityType, user_fields: tuple[UserField, ...] = ()) -> dict[str, Column]:
    return {column.key: column for column in columns_for(entity, user_fields)}


@dataclass
class Context:
    entity: EntityType
    organisation_key: str
    tz: ZoneInfo
    latest_run_id: str | None = None
    latest_finished_at: str | None = None

    @property
    def model(self):
        return MODELS[self.entity]


def make_context(
    session: Session, entity: EntityType, organisation_key: str, timezone: str
) -> Context:
    try:
        tz = ZoneInfo(timezone)
    except Exception as exc:
        raise FilterError(f"Unknown timezone {timezone!r}") from exc
    run = session.execute(
        select(ImportRun.id, ImportRun.finished_at)
        .where(
            ImportRun.entity_type == entity.value,
            ImportRun.organisation_key == organisation_key,
            ImportRun.status == "success",
        )
        .order_by(ImportRun.finished_at.desc())
        .limit(1)
    ).first()
    return Context(entity, organisation_key, tz, run[0] if run else None, run[1] if run else None)


# ----------------------------------------------------------------------------- expressions


def _own_partner_value(ctx: Context, column: str):
    partner, fk = PARTNERS[ctx.entity]
    return (
        select(getattr(partner, column))
        .where(getattr(partner, fk) == ctx.model.id, partner.source_key == ctx.organisation_key)
        .order_by(partner.id)
        .limit(1)
        .scalar_subquery()
    )


def _contact_value(ctx: Context, column: str):
    """Contact person column (``contact_email``/``contact_name``/``contact_role``).

    Proposal: the own partner row (smallest partner id, as for ``own_role``).  Project: the same
    value of the own partner row of ONE linked proposal, chosen deterministically: only proposals
    that are not merged (``merged_into IS NULL``; a merge re-points the links to the survivor, so a
    link to an absorbed proposal is ignored), the latest ``submission_date`` first (NULL last), then
    the lowest proposal id.  The proposal is chosen first: if it has no own row or no contact, the
    result is NULL (no fallback to another proposal).  A project without such a proposal has none."""
    if ctx.entity is EntityType.PROPOSALS:
        return _own_partner_value(ctx, column)
    chosen = (
        select(ProposalProjectLink.proposal_id)
        .join(Proposal, Proposal.id == ProposalProjectLink.proposal_id)
        .where(ProposalProjectLink.project_id == Project.id, Proposal.merged_into.is_(None))
        .order_by(cast(Proposal.submission_date, Integer).desc(), Proposal.id)
        .limit(1)
        .correlate(Project)
        .scalar_subquery()
    )
    return (
        select(getattr(ProposalPartner, column))
        .where(
            ProposalPartner.proposal_id == chosen,
            ProposalPartner.source_key == ctx.organisation_key,
        )
        .order_by(ProposalPartner.id)
        .limit(1)
        .correlate(Project)
        .scalar_subquery()
    )


def _own_known_team(entity_type: str, entity_id, outer):
    """The own team of a record if the row names an existing team (an unknown key = unassigned)."""
    return (
        select(RecordTeam.team_key)
        .where(
            RecordTeam.entity_type == entity_type,
            RecordTeam.entity_id == entity_id,
            RecordTeam.team_key.in_(select(Team.key)),
        )
        .limit(1)
        .correlate(outer)
        .scalar_subquery()
    )


def _assigned_team(ctx: Context):
    """(effective team key, inherited 'yes'/'no') of the record, contract v1.8.

    Own team if it names an existing team; a project without one takes the own team of ONE linked
    proposal (not merged, latest ``submission_date``, lowest id: the rule of ``_contact_value``)."""
    own = _own_known_team(SINGULAR[ctx.entity], ctx.model.id, ctx.model)
    if ctx.entity is EntityType.PROPOSALS:
        return own, literal("no")
    chosen = (
        select(ProposalProjectLink.proposal_id)
        .join(Proposal, Proposal.id == ProposalProjectLink.proposal_id)
        .where(ProposalProjectLink.project_id == Project.id, Proposal.merged_into.is_(None))
        .order_by(cast(Proposal.submission_date, Integer).desc(), Proposal.id)
        .limit(1)
        .correlate(Project)
        .scalar_subquery()
    )
    inherited = _own_known_team("proposal", chosen, Project)
    return (
        func.coalesce(own, inherited),
        case((own.is_(None) & inherited.is_not(None), "yes"), else_="no"),
    )


def _granted_ec(ctx: Context):
    """Requested EC contribution of the own partner row of the project (project: itself,
    proposal: the single linked project, otherwise NULL)."""
    if ctx.entity is EntityType.PROJECTS:
        return _own_partner_value(ctx, "requested_ec_contribution")
    other = aliased(ProposalProjectLink)
    return (
        select(ProjectPartner.requested_ec_contribution)
        .select_from(ProposalProjectLink)
        .join(
            ProjectPartner,
            (ProjectPartner.project_id == ProposalProjectLink.project_id)
            & (ProjectPartner.source_key == ctx.organisation_key),
        )
        .where(
            ProposalProjectLink.proposal_id == Proposal.id,
            select(func.count())
            .select_from(other)
            .where(other.proposal_id == Proposal.id)
            .correlate(Proposal)
            .scalar_subquery()
            == 1,
        )
        .order_by(ProjectPartner.id)
        .limit(1)
        .scalar_subquery()
    )


def inherited_source(ctx: Context, field_id: str, what):
    """Scalar subquery: ``what`` (``"value"`` or ``"proposal_id"``) of the proposal value a
    project inherits for its user field ``field_id`` (carry-over rule, ``contracts/schema.md``).

    Only when the project has exactly one link, that proposal is not merged, and it has a
    non-archived field with the same key and type holding a non-blank value."""
    link = aliased(ProposalProjectLink)
    other = aliased(ProposalProjectLink)
    proposal = aliased(Proposal)
    project_def = aliased(FieldDefinition)
    proposal_def = aliased(FieldDefinition)
    stored = aliased(EntityFieldValue)
    column = stored.value if what == "value" else link.proposal_id
    return (
        select(column)
        .select_from(link)
        .join(proposal, proposal.id == link.proposal_id)
        .join(project_def, project_def.id == field_id)
        .join(
            proposal_def,
            (proposal_def.entity_type == "proposal")
            & (proposal_def.key == project_def.key)
            & (proposal_def.type == project_def.type)
            & proposal_def.archived_at.is_(None),
        )
        .join(
            stored,
            (stored.entity_type == "proposal")
            & (stored.entity_id == link.proposal_id)
            & (stored.field_id == proposal_def.id),
        )
        .where(
            link.project_id == Project.id,
            proposal.merged_into.is_(None),
            func.nullif(func.trim(stored.value), "").is_not(None),
            select(func.count())
            .select_from(other)
            .where(other.project_id == Project.id)
            .correlate(Project)
            .scalar_subquery()
            == 1,
        )
        .order_by(link.id)
        .limit(1)
        .scalar_subquery()
    )


def raw_expr(column: Column, ctx: Context):
    """Display-level SQL expression (text stays text, numbers stay raw text)."""
    model = ctx.model
    key = column.key
    if key == "own_role":
        # Portal roles are upper case (COORDINATOR); show and filter them as "Coordinator".
        role = _own_partner_value(ctx, "role")
        return func.upper(func.substr(role, 1, 1)).concat(func.lower(func.substr(role, 2)))
    if key == "own_total_cost":
        return _own_partner_value(ctx, "total_cost")
    if key == "own_requested_ec":
        return _own_partner_value(ctx, "requested_ec_contribution")
    if key == "granted_ec":
        return _granted_ec(ctx)
    if key in CONTACT_COLUMNS:
        return func.nullif(func.trim(_contact_value(ctx, key)), "")
    if key == "assigned_team":
        return _assigned_team(ctx)[0]
    if key == "assigned_team_inherited":
        return _assigned_team(ctx)[1]
    if key == "assigned_team_label":
        label_of = aliased(Team)
        return (
            select(label_of.label)
            .where(label_of.key == _assigned_team(ctx)[0])
            .limit(1)
            .correlate(ctx.model)
            .scalar_subquery()
        )
    if key == "call_year":
        return func.callyear(classification_expr(model.call_identifier, "abbreviation"))
    if key == "partner_rows":
        partner, fk = PARTNERS[ctx.entity]
        return select(func.count()).where(getattr(partner, fk) == model.id).scalar_subquery()
    if key.startswith(USER_FIELD_PREFIX):  # column.attr holds the field id
        stored = (
            select(EntityFieldValue.value)
            .where(
                EntityFieldValue.entity_type == SINGULAR[ctx.entity],
                EntityFieldValue.entity_id == model.id,
                EntityFieldValue.field_id == column.attr,
            )
            .limit(1)
            .scalar_subquery()
        )
        own = func.nullif(func.trim(stored), "")
        if ctx.entity is EntityType.PROJECTS:  # effective value: own, else carried over
            return func.nullif(
                func.trim(func.coalesce(own, inherited_source(ctx, column.attr, "value"))), ""
            )
        return own
    if key == "in_latest_import":
        if ctx.latest_run_id is None:
            return literal_unknown()
        present = exists(
            select(RecordPresence.id).where(
                RecordPresence.run_id == ctx.latest_run_id,
                RecordPresence.entity_type == ctx.entity.value,
                RecordPresence.entity_id == model.id,
                RecordPresence.seen.is_(True),
            )
        )
        return case((present, "yes"), else_="no")
    attr = getattr(model, column.attr)
    if key in CLASSIFICATION_PARTS:
        return classification_expr(attr, CLASSIFICATION_PARTS[key])
    if column.kind in ("text", "enum"):
        return func.nullif(func.trim(attr), "")
    return attr


def classification_expr(attr, part: str):
    """SQL twin of ``domain.classification.classification_parts`` for one part.

    JSON object -> its ``abbreviation``/``description``; anything else is the code itself
    (description NULL). ``json_type`` is only evaluated for valid JSON (CASE short-circuits).
    """
    fallback = attr if part == "abbreviation" else None
    path = f"$.{part}"
    # Only scalar text/number parts count (booleans, nested objects and arrays are not codes).
    scalar = func.json_type(attr, path).in_(("text", "integer", "real"))
    extracted = case((scalar, func.json_extract(attr, path)), else_=None)
    as_object = case((func.json_type(attr) == "object", extracted), else_=fallback)
    inner = case((func.json_valid(attr) == 1, as_object), else_=fallback)
    return func.nullif(func.trim(inner), "")


def literal_unknown():
    from sqlalchemy import literal

    return literal("unknown")


def sort_expr(column: Column, ctx: Context):
    base = raw_expr(column, ctx)
    if column.kind == "date_ms" or column.kind == "int":
        return cast(base, Integer)
    if column.kind == "money":
        return cast(base, Float)
    if column.kind == "number":
        return func.unum(base)
    if column.kind == "day":
        return func.uday(base)
    if column.kind in ("text", "enum", "flag"):
        return func.lower(base)
    return base


def filter_expr(column: Column, ctx: Context):
    base = raw_expr(column, ctx)
    if column.kind in ("date_ms", "int"):
        return cast(base, Integer)
    if column.kind == "money":
        return cast(base, Float)
    if column.kind == "number":
        return func.unum(base)
    if column.kind == "day":
        return func.uday(base)
    return base


# ----------------------------------------------------------------------------- parsing


@dataclass
class Query:
    entity: EntityType
    search: str = ""
    multi: dict[str, list[str]] = field(default_factory=dict)
    contains: dict[str, str] = field(default_factory=dict)
    ranges: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    sort: str | None = None
    direction: str = "asc"
    page: int = 1
    page_size: int = 50
    columns: list[str] = field(default_factory=list)
    user_fields: tuple[UserField, ...] = ()


def default_sort(entity: EntityType) -> tuple[str, str]:
    return ("call_closure_date", "desc") if entity is EntityType.PROPOSALS else ("start_date", "desc")


def _parse_int(name: str, raw: str, low: int, high: int) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise FilterError(f"{name} must be an integer") from exc
    if not low <= value <= high:
        raise FilterError(f"{name} must be between {low} and {high}")
    return value


def parse_query(
    entity: EntityType,
    params: list[tuple[str, str]],
    default_page_size: int = 50,
    user_fields: tuple[UserField, ...] = (),
) -> Query:
    columns = column_map(entity, user_fields)
    query = Query(entity=entity, page_size=default_page_size, user_fields=user_fields)
    query.sort, query.direction = default_sort(entity)
    query.columns = [c.key for c in columns.values() if c.default]
    for key, value in params:
        value = value.strip()
        if key == "q":
            query.search = value[:200]
        elif key == "sort":
            if value not in columns:
                raise FilterError(f"Unknown sort column {value!r}")
            query.sort = value
        elif key == "dir":
            if value not in ("asc", "desc"):
                raise FilterError("dir must be asc or desc")
            query.direction = value
        elif key == "page":
            query.page = _parse_int("page", value, 1, 1_000_000)
        elif key == "page_size":
            query.page_size = _parse_int("page_size", value, 1, MAX_PAGE_SIZE)
        elif key == "columns":
            requested = [item for item in value.split(",") if item]
            unknown = [item for item in requested if item not in columns]
            if unknown or not requested:
                raise FilterError(f"Unknown or empty columns: {', '.join(unknown) or '(none)'}")
            query.columns = list(dict.fromkeys(requested))
        elif key.endswith("_contains") and key[: -len("_contains")] in columns:
            base = columns[key[: -len("_contains")]]
            if base.filter != "contains":
                raise FilterError(f"Column {base.key!r} does not support a contains filter")
            if value:
                query.contains[base.key] = value[:200]
        elif key.endswith(("_min", "_max")) and key[:-4] in columns:
            base = columns[key[:-4]]
            if base.filter != "range":
                raise FilterError(f"Column {base.key!r} does not support a range filter")
            low, high = query.ranges.get(base.key, (None, None))
            if value:
                if key.endswith("_min"):
                    low = value
                else:
                    high = value
            query.ranges[base.key] = (low, high)
        elif key in columns:
            if columns[key].filter != "multi":
                raise FilterError(f"Column {key!r} cannot be filtered this way")
            if value:
                query.multi.setdefault(key, []).append(value)
        else:
            raise FilterError(f"Unknown parameter {key!r}")
    return query

# ----------------------------------------------------------------------------- filtering


def _parse_day(name: str, raw: str) -> date:
    text = parse_day_text(raw)
    if text is None or text != raw:
        raise FilterError(f"{name}: expected a date as YYYY-MM-DD, got {raw!r}")
    return date.fromisoformat(text)


def _day_start_ms(day: date, tz: ZoneInfo) -> int:
    return int(datetime.combine(day, time.min, tzinfo=tz).timestamp() * 1000)


def _day_start_utc_iso(day: date, tz: ZoneInfo) -> str:
    moment = datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def _range_clauses(column: Column, ctx: Context, low: str | None, high: str | None) -> list:
    clauses = []
    if column.kind == "date_ms":
        expr = filter_expr(column, ctx)
        if low:
            clauses.append(expr >= _day_start_ms(_parse_day(column.key, low), ctx.tz))
        if high:  # inclusive day -> strictly before the next day's start
            clauses.append(expr < _day_start_ms(_parse_day(column.key, high) + timedelta(days=1), ctx.tz))
    elif column.kind == "date_iso":
        expr = func.substr(raw_expr(column, ctx), 1, 19)
        if low:
            clauses.append(expr >= _day_start_utc_iso(_parse_day(column.key, low), ctx.tz))
        if high:
            nxt = _parse_day(column.key, high) + timedelta(days=1)
            clauses.append(expr < _day_start_utc_iso(nxt, ctx.tz))
    elif column.kind == "money":
        expr = filter_expr(column, ctx)
        for raw, op in ((low, "ge"), (high, "le")):
            if not raw:
                continue
            try:
                number = float(Decimal(raw))
            except InvalidOperation as exc:
                raise FilterError(f"{column.key}: not a number: {raw!r}") from exc
            clauses.append(expr >= number if op == "ge" else expr <= number)
    elif column.kind == "day":  # user date field: plain calendar day, no time zone, inclusive
        expr = filter_expr(column, ctx)
        if low:
            clauses.append(expr >= _parse_day(column.key, low).isoformat())
        if high:
            clauses.append(expr <= _parse_day(column.key, high).isoformat())
    elif column.kind == "number":  # user number field
        expr = filter_expr(column, ctx)
        for raw, op in ((low, "ge"), (high, "le")):
            if not raw:
                continue
            number = parse_number(raw)
            if number is None:
                raise FilterError(f"{column.key}: not a number: {raw!r}")
            clauses.append(expr >= number if op == "ge" else expr <= number)
    else:  # int
        expr = filter_expr(column, ctx)
        for raw, op in ((low, "ge"), (high, "le")):
            if not raw:
                continue
            try:
                number = int(raw)
            except ValueError as exc:
                raise FilterError(f"{column.key}: not an integer: {raw!r}") from exc
            clauses.append(expr >= number if op == "ge" else expr <= number)
    return clauses


def _search_clause(ctx: Context, term: str):
    needle = fold_text(term)
    model = ctx.model
    parts = [
        func.ufold(getattr(model, attr)).contains(needle, autoescape=True)
        for attr in SEARCH_ATTRS
        if hasattr(model, attr)
    ]
    by_key = column_map(ctx.entity)
    parts.append(
        exists(
            select(EntityFieldValue.field_id)
            .join(FieldDefinition, FieldDefinition.id == EntityFieldValue.field_id)
            .where(
                EntityFieldValue.entity_type == SINGULAR[ctx.entity],
                EntityFieldValue.entity_id == model.id,
                FieldDefinition.archived_at.is_(None),
                func.ufold(EntityFieldValue.value).contains(needle, autoescape=True),
            )
        )
    )
    # Earlier acronyms of the record (``acronym_history``; entity_type is the plural name).
    parts.append(
        exists(
            select(AcronymHistory.id).where(
                AcronymHistory.entity_type == ctx.entity.value,
                AcronymHistory.entity_id == model.id,
                func.ufold(AcronymHistory.acronym).contains(needle, autoescape=True),
            )
        )
    )
    parts.extend(
        func.ufold(raw_expr(by_key[key], ctx)).contains(needle, autoescape=True)
        for key in (*CLASSIFICATION_PARTS, *CONTACT_COLUMNS)
    )
    partner, fk = PARTNERS[ctx.entity]
    parts.append(
        exists(
            select(partner.id).where(
                getattr(partner, fk) == model.id,
                or_(
                    func.ufold(partner.name).contains(needle, autoescape=True),
                    partner.source_key == term,
                ),
            )
        )
    )
    return or_(*parts)


def build_where(query: Query, ctx: Context, *, skip_multi: str | None = None) -> list:
    columns = column_map(query.entity, query.user_fields)
    # Records merged into another one are hidden (contract schema.md).
    clauses: list = [
        ctx.model.organisation_key == ctx.organisation_key,
        ctx.model.merged_into.is_(None),
    ]
    if query.search:
        clauses.append(_search_clause(ctx, query.search))
    for key, values in query.multi.items():
        if key == skip_multi:
            continue
        expr = raw_expr(columns[key], ctx)
        concrete = [v for v in values if v != BLANK]
        options = []
        if concrete:
            options.append(expr.in_(concrete))
        if BLANK in values:
            options.append(expr.is_(None))
        clauses.append(or_(*options))
    for key, text_value in query.contains.items():
        expr = raw_expr(columns[key], ctx)
        clauses.append(func.ufold(expr).contains(fold_text(text_value), autoescape=True))
    for key, (low, high) in query.ranges.items():
        clauses.extend(_range_clauses(columns[key], ctx, low, high))
    return clauses


# ----------------------------------------------------------------------------- execution


@dataclass
class Page:
    total: int
    rows: list[dict[str, Any]]
    page: int
    page_size: int
    columns: list[str]


def _ms_to_local(raw: Any, tz: ZoneInfo) -> str | None:
    if raw in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(int(raw) / 1000, UTC).astimezone(tz).strftime("%Y-%m-%d")
    except (ValueError, OverflowError, OSError):
        return str(raw)


def _iso_to_local(raw: Any, tz: ZoneInfo) -> str | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw).astimezone(tz).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(raw)


def display_value(column: Column, raw: Any, tz: ZoneInfo) -> Any:
    """Typed display value: dates as local text, money/int as numbers, rest as text."""
    if raw is None:
        return None
    if column.kind == "date_ms":
        return _ms_to_local(raw, tz)
    if column.kind == "date_iso":
        return _iso_to_local(raw, tz)
    if column.kind == "money":
        try:
            return float(Decimal(str(raw)))
        except InvalidOperation:
            return None
    if column.kind == "int":
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None
    if column.kind == "number":  # unparsable values stay visible as text
        number = parse_number(raw)
        return number if number is not None else str(raw)
    return str(raw)


def _select_columns(query: Query, ctx: Context, keys: list[str]):
    columns = column_map(query.entity, query.user_fields)
    return [ctx.model.id.label("_id")] + [
        raw_expr(columns[key], ctx).label(f"c_{index}") for index, key in enumerate(keys)
    ]


def _order(query: Query, ctx: Context):
    columns = column_map(query.entity, query.user_fields)
    sort_key, direction = (query.sort, query.direction)
    expr = sort_expr(columns[sort_key], ctx)
    ordering = desc(expr) if direction == "desc" else expr
    # NULLs always last; ties broken by source key so pages are stable.
    return [case((expr.is_(None), 1), else_=0), ordering, ctx.model.source_key, ctx.model.id]


def run_query(session: Session, query: Query, ctx: Context, *, limit_all: bool = False) -> Page:
    columns = column_map(query.entity, query.user_fields)
    keys = query.columns
    where = build_where(query, ctx)
    total = session.scalar(select(func.count()).select_from(ctx.model).where(*where)) or 0
    statement = select(*_select_columns(query, ctx, keys)).where(*where).order_by(*_order(query, ctx))
    if limit_all:
        if total > MAX_EXPORT_ROWS:
            raise FilterError(f"Too many rows to export ({total}); narrow the filter")
    else:
        statement = statement.limit(query.page_size).offset((query.page - 1) * query.page_size)
    rows = []
    for record in session.execute(statement):
        row = {"_id": record[0]}
        for index, key in enumerate(keys):
            row[key] = display_value(columns[key], record[index + 1], ctx.tz)
        rows.append(row)
    return Page(total, rows, query.page, query.page_size, keys)


def facets(session: Session, query: Query, ctx: Context) -> dict[str, list[dict[str, Any]]]:
    """Value counts per multi-select column, respecting all *other* active filters."""
    result: dict[str, list[dict[str, Any]]] = {}
    for column in columns_for(query.entity, query.user_fields):
        if column.filter != "multi":
            continue
        expr = raw_expr(column, ctx)
        statement = (
            select(expr.label("v"), func.count().label("n"))
            .where(*build_where(query, ctx, skip_multi=column.key))
            .group_by(expr)
        )
        items = [
            {"value": BLANK if value is None else str(value), "count": count}
            for value, count in session.execute(statement)
        ]
        items.sort(key=lambda item: (item["value"] == BLANK, -item["count"], item["value"].lower()))
        result[column.key] = items
    return result


def describe_filters(query: Query) -> list[tuple[str, str]]:
    """Human-readable filter list (used in the export's Filter sheet)."""
    labels = {c.key: c.label for c in columns_for(query.entity, query.user_fields)}
    lines: list[tuple[str, str]] = []
    if query.search:
        lines.append(("Search", query.search))
    for key, values in query.multi.items():
        lines.append((labels[key], " | ".join(values)))
    for key, value in query.contains.items():
        lines.append((labels[key], f"contains {value!r}"))
    for key, (low, high) in query.ranges.items():
        if low or high:
            lines.append((labels[key], f"{low or '…'} to {high or '…'}"))
    return lines
