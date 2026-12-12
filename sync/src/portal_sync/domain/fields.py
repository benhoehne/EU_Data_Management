"""Known API field names and mapping to internal columns (guide §2.6, §5)."""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from ..errors import SourceSchemaChangedError

COMMON_FIELDS = (
    "internalId", "number", "businessIdentifier", "acronym", "title",
    "status", "phase", "program", "fundingScheme", "call", "topic",
    "requestedEcContribution", "totalCost",
)

PROPOSAL_FIELDS = COMMON_FIELDS + (
    "submissionDate", "callClosureDate", "duration", "numberOfPartners",
    "proposalPartnerList",
)

PROJECT_FIELDS = COMMON_FIELDS + (
    "startDate", "endDate", "effectiveClosureDate", "duration",
    "partners", "summary", "keywords", "freeKeywords",
    "activityCodes", "projectTags", "numberOfPartners",
)

KNOWN_FIELDS = {
    "proposals": set(PROPOSAL_FIELDS),
    "projects": set(PROJECT_FIELDS),
}

# API (camelCase) -> internal column attribute. Identity fields are handled via
# identity resolution (identity.py) and are intentionally not repeated here.
SCALAR_FIELD_MAP = {
    "acronym": "acronym",
    "title": "title",
    "status": "status_code",
    "phase": "phase",
    "program": "program_code",
    "fundingScheme": "funding_scheme",
    "call": "call_identifier",
    "topic": "topic",
    "startDate": "start_date",
    "endDate": "end_date",
    "requestedEcContribution": "requested_ec_contribution",
    "totalCost": "total_cost",
    "duration": "duration",
    "submissionDate": "submission_date",
    "callClosureDate": "call_closure_date",
    "effectiveClosureDate": "effective_closure_date",
    "summary": "summary",
}

INT_FIELD_MAP = {"numberOfPartners": "number_of_partners"}

LIST_FIELD_MAP = {
    "keywords": "keywords",
    "freeKeywords": "free_keywords",
    "activityCodes": "activity_codes",
    "projectTags": "project_tags",
}


def _scalar(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    return str(value)


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_json_text(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def build_mapped_values(record: Mapping, identity: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "source_number": identity.source_number,
        "business_identifier": identity.business_identifier,
        "internal_id": identity.internal_id,
    }
    for api, column in SCALAR_FIELD_MAP.items():
        if api in record:
            values[column] = _scalar(record[api])
    for api, column in INT_FIELD_MAP.items():
        if api in record:
            values[column] = _as_int(record[api])
    for api, column in LIST_FIELD_MAP.items():
        if api in record:
            values[column] = _as_json_text(record[api])
    return values


PARTNER_LIST_FIELDS = {
    "proposals": "proposalPartnerList",
    "projects": "partners",
}
PARTNER_ID_FIELDS = ("internalId", "organisationId", "partnerId", "pic", "id")


def _contact_text(value: Any) -> str | None:
    """Whitespace-stripped scalar text; empty or non-scalar -> NULL."""
    if value is None or isinstance(value, (dict, list, bool)):
        return None
    text = str(value).strip()
    return text or None


def build_contact_values(partner: Mapping) -> dict[str, str | None]:
    """Contact person of a proposal partner entry (``contactInfo``, contract v1.7).

    ``contactInfo`` may be null or lack fields; every missing/blank part becomes NULL.  The name is
    ``"First Last"`` (either part may be missing; NULL when both are blank)."""
    info = partner.get("contactInfo")
    if not isinstance(info, Mapping):
        info = {}
    name = " ".join(
        part for part in (_contact_text(info.get("firstName")), _contact_text(info.get("lastName")))
        if part
    )
    return {
        "contact_email": _contact_text(info.get("email")),
        "contact_name": name or None,
        "contact_role": _contact_text(info.get("contactRole")),
    }


def build_partner_values(
    record: Mapping, entity_type: str, *, retain_raw_exports: bool = False
) -> list[dict[str, Any]]:
    """Validate and map the entity-specific partner list."""
    field_name = PARTNER_LIST_FIELDS[entity_type]
    raw_partners = record.get(field_name)
    if raw_partners is None:
        return []
    if not isinstance(raw_partners, list):
        raise SourceSchemaChangedError(f"{entity_type}: {field_name} must be a list")

    values: list[dict[str, Any]] = []
    for partner in raw_partners:
        if not isinstance(partner, Mapping):
            raise SourceSchemaChangedError(
                f"{entity_type}: every {field_name} entry must be an object"
            )
        organisation = partner.get("organisation")
        if not isinstance(organisation, Mapping):
            organisation = {}
        address = organisation.get("address")
        if not isinstance(address, Mapping):
            address = {}
        # Observed live structure: organisation.pic / organisation.legalName / partnerRole.
        # Flat keys remain as fallback for other shapes.
        candidates = (organisation.get("pic"),) + tuple(partner.get(k) for k in PARTNER_ID_FIELDS)
        source_key = next(
            (str(c).strip() for c in candidates if c is not None and str(c).strip()), None
        )
        name = (
            organisation.get("legalName")
            or organisation.get("businessName")
            or partner.get("name")
        )
        entry = {
            "source_key": source_key,
            "name": _scalar(name),
            "role": _scalar(partner.get("partnerRole") or partner.get("role")),
            "partner_status": _scalar(partner.get("partnerProjectStatus")),
            "country": _scalar(address.get("country")),
            "total_cost": _scalar(partner.get("totalCost")),
            "requested_ec_contribution": _scalar(partner.get("requestedEcContribution")),
            "data_json": (
                json.dumps(partner, sort_keys=True, ensure_ascii=False)
                if retain_raw_exports
                else None
            ),
        }
        if entity_type == "proposals":  # contact columns exist on proposal_partners only (0012)
            entry.update(build_contact_values(partner))
        values.append(entry)
    return values


def unknown_fields(record: Mapping, entity_type: str) -> set[str]:
    known = KNOWN_FIELDS.get(entity_type, set())
    return {key for key in record if key not in known}