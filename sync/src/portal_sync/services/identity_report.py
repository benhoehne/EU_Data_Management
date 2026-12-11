"""Read-only proposal identity analysis over retained raw exports (plan v2, step A1).

Answers, from counts and shapes only (never record content): which identifier fields are
filled per proposal status, whether they are unique within a run, whether they are stable
across runs, whether a record's ``draftId`` points at an earlier ``internalId``, and whether
acronyms are reused. The report is evidence for decision D1; it does not decide anything.

Limits worth knowing: only records that passed identity validation are staged, so a batch
with a duplicate ``internalId`` is rejected at import and is never observable here; and
only runs imported with ``retain_raw_exports = true`` can be analysed.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.entities import EntityType
from ..persistence.models import ImportRun, StagingRecord

ID_FIELDS = ("internalId", "draftId", "number", "businessIdentifier")
NO_STATUS = "(no status)"

# Event labels (per record observation, in chronological run order).
BASELINE = "baseline_first_run"
STABLE = "internalId_stable"
NEW_DRAFTID_LINK = "new_internalId_draftId_matches_earlier_internalId"
NEW_NUMBER_LINK = "new_internalId_linked_by_number_or_businessIdentifier"
NEW_UNLINKED = "new_internalId_unlinked"

# Acronym reuse classes.
ACR_LINKED = "same_acronym_linked_records"
ACR_OTHER_CALL = "same_acronym_unlinked_other_call"
ACR_SAME_CALL = "same_acronym_unlinked_same_call"


@dataclass
class RunSnapshot:
    run_id: str
    started_at: str
    records: list[dict]


@dataclass
class IdentityReport:
    runs_analysed: int = 0
    runs_without_payload: int = 0
    record_observations: int = 0
    fill_by_status: dict[str, dict] = field(default_factory=dict)
    uniqueness: dict[str, dict] = field(default_factory=dict)
    stability: dict[str, int] = field(default_factory=dict)
    events: dict[str, int] = field(default_factory=dict)
    status_transitions: dict[str, int] = field(default_factory=dict)
    draftid: dict[str, int] = field(default_factory=dict)
    acronyms: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def value_shape(value: str) -> str:
    """Character-class pattern of an identifier, e.g. 'P-1001' -> 'A-9{4}'. No content kept."""
    classes = ["9" if ch.isdigit() else ("A" if ch.isalpha() else ch) for ch in value]
    out: list[str] = []
    i = 0
    while i < len(classes):
        j = i
        while j < len(classes) and classes[j] == classes[i]:
            j += 1
        out.append(classes[i] if j - i == 1 else f"{classes[i]}{{{j - i}}}")
        i = j
    return "".join(out)


def _acronym_key(record: Mapping) -> str | None:
    value = _text(record.get("acronym"))
    return value.casefold() if value else None


def analyse(runs: Sequence[RunSnapshot]) -> IdentityReport:
    report = IdentityReport(runs_analysed=len(runs))
    fills: dict[str, Counter] = defaultdict(Counter)
    shapes: dict[tuple[str, str], Counter] = defaultdict(Counter)
    dup_runs: dict[str, int] = {f: 0 for f in ID_FIELDS}
    dup_values: dict[str, int] = {f: 0 for f in ID_FIELDS}
    events: Counter = Counter()
    transitions: Counter = Counter()
    draftid: Counter = Counter()
    stability: Counter = Counter()

    seen_internal: dict[str, dict] = {}  # internalId -> last observed facts
    seen_alt: dict[tuple[str, str], str] = {}  # (field, value) -> internalId first seen with it
    acr_ids: dict[str, set[str]] = defaultdict(set)
    acr_calls: dict[tuple[str, str], set[str | None]] = defaultdict(set)
    parent: dict[str, str] = {}  # union-find over internalIds linked as one proposal

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    for index, run in enumerate(runs):
        run_internal = {_text(r.get("internalId")) for r in run.records} - {None}
        for fieldname in ID_FIELDS:
            counts = Counter(
                v for r in run.records if (v := _text(r.get(fieldname))) is not None
            )
            dups = [v for v, n in counts.items() if n > 1]
            if dups:
                dup_runs[fieldname] += 1
                dup_values[fieldname] += len(dups)

        for record in run.records:
            report.record_observations += 1
            status = _text(record.get("status")) or NO_STATUS
            fills[status]["records"] += 1
            for fieldname in ID_FIELDS:
                value = _text(record.get(fieldname))
                if value is not None:
                    fills[status][fieldname] += 1
                    shapes[(fieldname, status)][value_shape(value)] += 1

            iid = _text(record.get("internalId"))
            did = _text(record.get("draftId"))
            call = _text(record.get("call"))
            acr = _acronym_key(record)

            if did is not None and iid is not None and did == iid:
                draftid["draftId_equals_own_internalId"] += 1
            if iid is None:
                events["no_internalId"] += 1
                continue
            if acr:
                acr_ids[acr].add(iid)
                acr_calls[(acr, iid)].add(call)
            find(iid)

            if iid in seen_internal:
                prev = seen_internal[iid]
                events[STABLE] += 1
                if prev["status"] != status:
                    transitions[f"{prev['status']} -> {status}"] += 1
                    stability["status_changed_same_internalId"] += 1
                if prev["acronym"] != acr:
                    stability["acronym_changed_same_internalId"] += 1
                for fieldname in ("number", "businessIdentifier", "draftId"):
                    old, new = prev[fieldname], _text(record.get(fieldname))
                    if old is None and new is not None:
                        stability[f"{fieldname}_filled_later"] += 1
                    elif old is not None and new != old:
                        stability[f"{fieldname}_changed_or_cleared"] += 1
                    elif old is not None:
                        stability[f"{fieldname}_unchanged"] += 1
            elif index == 0:
                events[BASELINE] += 1
            else:
                linked = False
                if did is not None and did != iid and did in seen_internal:
                    events[NEW_DRAFTID_LINK] += 1
                    draftid["draftId_matches_earlier_internalId"] += 1
                    prev = seen_internal[did]
                    transitions[f"{prev['status']} -> {status} (new internalId)"] += 1
                    union(iid, did)
                    linked = True
                elif did is not None and did != iid and did in run_internal:
                    draftid["draftId_matches_internalId_in_same_run"] += 1
                elif did is not None and did != iid:
                    draftid["draftId_matches_no_known_internalId"] += 1
                if not linked:
                    for fieldname in ("number", "businessIdentifier"):
                        value = _text(record.get(fieldname))
                        other = seen_alt.get((fieldname, value)) if value else None
                        if other is not None and other != iid:
                            events[NEW_NUMBER_LINK] += 1
                            union(iid, other)
                            linked = True
                            break
                if not linked:
                    events[NEW_UNLINKED] += 1

            for fieldname in ("number", "businessIdentifier"):
                value = _text(record.get(fieldname))
                if value:
                    seen_alt.setdefault((fieldname, value), iid)
            seen_internal[iid] = {
                "status": status,
                "acronym": acr,
                "number": _text(record.get("number")),
                "businessIdentifier": _text(record.get("businessIdentifier")),
                "draftId": did,
            }

    for status, counter in sorted(fills.items()):
        entry: dict = {"records": counter["records"]}
        for fieldname in ID_FIELDS:
            entry[fieldname] = {
                "filled": counter[fieldname],
                "shapes": dict(shapes[(fieldname, status)].most_common(5)),
            }
        report.fill_by_status[status] = entry

    report.uniqueness = {
        f: {"runs_with_duplicates": dup_runs[f], "duplicate_values": dup_values[f]}
        for f in ID_FIELDS
    }
    report.events = dict(events)
    report.status_transitions = dict(transitions)
    report.stability = dict(stability)
    report.draftid = dict(draftid)

    acr_class: Counter = Counter()
    for acr, ids in acr_ids.items():
        if len(ids) < 2:
            continue
        if len({find(i) for i in ids}) == 1:
            acr_class[ACR_LINKED] += 1
            continue
        calls = {c for i in ids for c in acr_calls[(acr, i)]}
        acr_class[ACR_SAME_CALL if len(calls) <= 1 else ACR_OTHER_CALL] += 1
    # an internalId that carried more than one acronym over time = renamed
    per_id: dict[str, set[str]] = defaultdict(set)
    for acr, ids in acr_ids.items():
        for i in ids:
            per_id[i].add(acr)
    report.acronyms = {
        "acronyms_with_multiple_internalIds": sum(acr_class.values()),
        **dict(acr_class),
        "internalIds_with_renamed_acronym": sum(1 for n in per_id.values() if len(n) > 1),
    }

    transitioned = any(
        t.upper().startswith("DRAFT") and "SUBMITTED" in t.upper() for t in transitions
    )
    if len(runs) < 2:
        report.notes.append("only one run: stability across runs cannot be assessed yet")
    if not transitioned:
        report.notes.append(
            "no Draft -> Submitted transition observed yet; the D1 evidence is incomplete"
        )
    return report


def load_runs(session: Session, organisation_key: str) -> tuple[list[RunSnapshot], int]:
    """Successful proposal runs, oldest first, with retained records.

    The second value counts successful runs that have no retained payload.
    """
    runs = session.scalars(
        select(ImportRun)
        .where(
            ImportRun.entity_type == EntityType.PROPOSALS.value,
            ImportRun.organisation_key == organisation_key,
            ImportRun.status == "success",
        )
        .order_by(ImportRun.started_at, ImportRun.id)
    ).all()
    snapshots: list[RunSnapshot] = []
    without = 0
    for run in runs:
        payloads = session.scalars(
            select(StagingRecord.record_json).where(
                StagingRecord.run_id == run.id, StagingRecord.record_json.is_not(None)
            )
        ).all()
        if not payloads:
            without += 1
            continue
        snapshots.append(RunSnapshot(run.id, run.started_at, [json.loads(p) for p in payloads]))
    return snapshots, without


NO_RETAINED_MESSAGE = (
    "No retained raw exports found for proposals. Set `retain_raw_exports = true` in the "
    "[import] section of your local config and import (or fetch) again; runs imported "
    "before that cannot be analysed afterwards."
)


def format_report(report: IdentityReport) -> str:
    lines = [
        "proposal identity report (counts and shapes only)",
        f"runs analysed: {report.runs_analysed} "
        + f"(successful runs without retained payload: {report.runs_without_payload})",
        f"record observations: {report.record_observations}",
        "",
        "fill by status (filled / records; top value shapes):",
    ]
    for status, entry in report.fill_by_status.items():
        lines.append(f"  {status}: {entry['records']} records")
        for fieldname in ID_FIELDS:
            info = entry[fieldname]
            shape_text = ", ".join(f"{k} x{v}" for k, v in info["shapes"].items()) or "-"
            lines.append(f"    {fieldname}: {info['filled']}/{entry['records']}  [{shape_text}]")
    lines += ["", "uniqueness within a run (runs with duplicates / duplicate values):"]
    for fieldname, info in report.uniqueness.items():
        lines.append(f"  {fieldname}: {info['runs_with_duplicates']} / {info['duplicate_values']}")

    def section(title: str, data: Mapping[str, int]) -> None:
        lines.append("")
        lines.append(title)
        if data:
            lines.extend(f"  {k}: {v}" for k, v in sorted(data.items()))
        else:
            lines.append("  (none)")

    section("identity events across runs:", report.events)
    section("status transitions:", report.status_transitions)
    section("stability of fields for a stable internalId:", report.stability)
    section("draftId relations:", report.draftid)
    section("acronym reuse:", report.acronyms)
    if report.notes:
        lines += ["", "notes:"] + [f"  - {n}" for n in report.notes]
    lines += ["", "This report is evidence only; decision D1 is taken by the owner."]
    return "\n".join(lines)
