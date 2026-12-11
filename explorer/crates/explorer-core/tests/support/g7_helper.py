"""Operator side of the G7 rehearsal (tests/g7_rehearsal.rs). Synthetic data only.

    g7_helper.py init     WORK    fresh master (real migrations), test key pair, portal import,
                                  `fields apply`, first `cycle`
    g7_helper.py cycle    WORK    one `cycle` (all phases, no fetch)
    g7_helper.py weekly   WORK    one `cycle --fetch` whose fetcher imports changed portal data
    g7_helper.py dump     WORK    user data + record state of the current master, as JSON
    g7_helper.py recover  WORK    fresh master from the PUBLISHED snapshot (`recover --from-snapshot`),
                                  which is the master of every later command

Every command prints one JSON document. WORK is a temp directory chosen by the test; the shared
folder is WORK/shared (the app subfolder is EU-Data-Explorer), the signing key is a throw-away
test key in WORK/keys. Nothing outside WORK is read or written (no sync/runtime).
"""
from __future__ import annotations

import copy
import json
import sqlite3
import sys
from pathlib import Path

from portal_sync.config import AppConfig
from portal_sync.domain.entities import EntityType
from portal_sync.ops.cycle import run_cycle
from portal_sync.ops.fields_apply import run_fields_apply
from portal_sync.ops.layout import SharedLayout, read_current
from portal_sync.ops.matching_hooks import load_hooks
from portal_sync.ops.recover import recover_from_snapshot
from portal_sync.persistence import database
from portal_sync.publishing import minisign
from portal_sync.publishing.fixture import extended_path
from portal_sync.services.ingest import ingest_payload

FIXTURES = Path(__file__).resolve().parents[5] / "sync" / "tests" / "fixtures"

FIELDS_TOML = """\
[[field]]
key = "review_state"
label = "Review state"
type = "choice"
entity_types = ["proposal", "project"]
choices = ["open", "in_review", "done"]

[[field]]
key = "remark"
label = "Remark"
type = "text"
entity_types = ["proposal", "project"]
"""

DUP_CALL = "HORIZON-E2E-2026"
SOLAR_NUMBER = "3030303030303030"


def _fixture(name: str, root: str, listkey: str) -> list[dict]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))[root][listkey]


def proposals_payload(week: int) -> dict:
    """Week 0: fixture proposals + two proposals of the same call (similar, not equal titles: no candidate without a PI); week 1: retitled ALPHA and one new proposal."""
    records = copy.deepcopy(_fixture("proposals.json", "proposalList", "odsOrganisationProposal"))
    solar = {"internalId": "E2E-1", "businessIdentifier": "SEP-9000001", "acronym": "SOLARNET",
             "number": SOLAR_NUMBER, "title": "Solar grid integration for rural networks",
             "status": "DRAFT", "call": DUP_CALL, "topic": DUP_CALL + "-01",
             "callClosureDate": "2026-09-15", "requestedEcContribution": 400000}
    solar2 = {"internalId": "E2E-2", "businessIdentifier": "SEP-9000002", "acronym": "SOLARGRID",
              "title": "Solar grid design for rural villages", "status": "SUBMITTED",
              "call": DUP_CALL, "topic": DUP_CALL + "-01", "callClosureDate": "2026-09-15",
              "requestedEcContribution": 400000}
    records += [solar, solar2]
    if week >= 1:
        records[0]["title"] = "Alpha proposal (retitled by the portal)"
        records.append({"internalId": "P-1003", "number": "4040404040404040",
                        "businessIdentifier": "SEP-3333333", "acronym": "DELTA",
                        "title": "Delta proposal", "status": "DRAFT", "call": "HORIZON-CL1-2024",
                        "topic": "HORIZON-CL1-2024-03", "requestedEcContribution": 90000,
                        "totalCost": 100000})
    return {"proposalList": {"odsOrganisationProposal": records}}


def projects_payload(week: int) -> dict:
    """Week 0: fixture project + one whose number equals SOLARNET's; week 1: + one for BETA."""
    base = _fixture("projects.json", "projectList", "odsUserProject")[0]
    records = [copy.deepcopy(base)]

    def project(internal_id: str, number: str, acronym: str) -> dict:
        rec = copy.deepcopy(base)
        rec.update(internalId=internal_id, number=number, acronym=acronym,
                   businessIdentifier=f"BID-{internal_id}", title=f"{acronym} project")
        return rec

    records.append(project("PRJ-3001", SOLAR_NUMBER, "SOLARPRJ"))
    if week >= 1:  # a project appears for the existing proposal with this number (BETA)
        records.append(project("PRJ-2002", "2020202020202020", "BETAPRJ"))
    return {"projectList": {"odsUserProject": records}}


class Env:
    def __init__(self, work: Path):
        self.work = work
        self.path = work / "env.json"
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {}

    def save(self) -> None:
        self.path.write_text(json.dumps(self.state))

    @property
    def master(self) -> Path:
        return Path(self.state["master"])

    def cfg(self) -> AppConfig:
        return AppConfig.model_validate({
            "portal": {"organisation_id": "SYNTH_ORG"},
            "database": {"path": str(self.master)},
            "shared": {"root": str(self.work / "shared"),
                       "signing_key": str(self.work / "keys" / "minisign.key"),
                       "size_tolerance": 0.5, "changeset_quarantine_hours": 0},
        })

    def kwargs(self) -> dict:
        w = self.work
        return {"lock_path": w / "cycle.lock", "archive_dir": w / "changesets",
                "backup_dir": w / "backup", "work_root": w / "tmp"}

    def layout(self) -> SharedLayout:
        return SharedLayout(self.work / "shared", "EU-Data-Explorer")


def import_week(env: Env, factory, week: int) -> str:
    cfg = env.cfg()
    lines = []
    for entity, payload in ((EntityType.PROPOSALS, proposals_payload(week)),
                            (EntityType.PROJECTS, projects_payload(week))):
        with factory() as session:
            outcome = ingest_payload(session, entity, payload, cfg, run_kind="browser_fetch")
        lines.append(f"{entity.value}: +{outcome.new} ~{outcome.changed} ={outcome.unchanged}")
    return "; ".join(lines)


def run(env: Env, *, fetch_week: int | None = None) -> dict:
    fetcher = (lambda factory: import_week(env, factory, fetch_week)) if fetch_week else None
    report = run_cycle(env.cfg(), hooks=load_hooks(), fetch=fetch_week is not None,
                       fetcher=fetcher, **env.kwargs())
    state = read_current(env.layout(), env.state["public_key_file"])
    return {
        "exit_code": report.exit_code,
        "phases": [{"n": p.number, "status": p.status, "detail": p.detail}
                   for p in report.phases],
        "seq": state.manifest["seq"] if state.ok else None,
        "snapshot": state.manifest["snapshot"] if state.ok else None,
        "published": report.manifest["seq"] if report.manifest else None,
        "text": report.render(),
    }


def dump(env: Env) -> dict:
    con = sqlite3.connect(env.master)

    def q(sql: str) -> list:
        return [list(r) for r in con.execute(sql)]

    out = {
        "field_definitions": q("SELECT id, entity_type, key, type, choices_json, archived_at "
                               "FROM field_definitions ORDER BY id"),
        "values": q("SELECT entity_id, field_id, value, value_version FROM entity_field_values "
                    "ORDER BY 1, 2"),
        # candidate / merge ids are random: the content is what has to survive a recovery
        "candidates": q("SELECT id, kind, left_id, right_id, status, decided_by FROM "
                        "match_candidates ORDER BY 1"),
        "merges": q("SELECT id, survivor_id, merged_id, merged_by, undone_by FROM merge_log "
                    "ORDER BY 1"),
        "merged_into": q("SELECT id, merged_into FROM proposals WHERE merged_into IS NOT NULL"),
        "links": q("SELECT proposal_id, project_id, link_source FROM proposal_project_links "
                   "ORDER BY 1, 2"),
    }
    con.close()
    return out


def init(env: Env) -> dict:
    work = env.work
    keys = work / "keys"
    pair = minisign.generate_keypair()
    minisign.write_keypair(keys / "minisign.key", keys / "minisign.pub", pair)
    master = work / "master" / "portal.sqlite3"
    master.parent.mkdir(parents=True)
    engine = database.make_engine(master)
    database.upgrade_db(engine)
    engine.dispose()
    (work / "shared").mkdir()
    env.state.update(master=str(master), public_key_file=pair.public_key_file(),
                     public_key=pair.public_key_base64())
    env.save()

    engine = database.make_engine(master)
    try:
        import_summary = import_week(env, database.make_session_factory(engine), 0)
    finally:
        engine.dispose()
    fields = work / "fields.toml"
    fields.write_text(FIELDS_TOML, encoding="utf-8")
    lines = run_fields_apply(env.cfg(), fields, lock_path=work / "cycle.lock",
                             work_root=work / "tmp")
    result = run(env)
    result.update(import_summary=import_summary, fields_apply=lines,
                  public_key=pair.public_key_base64())
    return result


def recover(env: Env) -> dict:
    state = read_current(env.layout(), env.state["public_key_file"])
    assert state.ok, state.detail
    snapshot = env.layout().snapshot_path(state.manifest["snapshot"])
    assert extended_path(snapshot).exists()
    new_master = env.work / "master2" / "portal.sqlite3"
    env.state["master"] = str(new_master)  # the lost master is gone: the new one takes over
    cfg = env.cfg()
    result = recover_from_snapshot(cfg, snapshot, backup_dir=env.work / "backup")
    env.save()
    return {"counts": result.counts, "notes": result.notes, "master": str(result.target)}


def resolve_held(env: Env) -> dict:
    """Operator decision on every open hold: `portal-sync conflicts resolve <id> --keep held`."""
    from portal_sync.ops.held import list_held, resolve_held as resolve_one

    engine = database.make_engine(env.master)
    try:
        with database.make_session_factory(engine)() as session:
            lines = [resolve_one(session, h.id, keep="held") for h in list_held(session)]
            session.commit()
    finally:
        engine.dispose()
    return {"resolved": lines}


def main(argv: list[str]) -> int:
    cmd, env = argv[1], Env(Path(argv[2]))
    if cmd == "init":
        out = init(env)
    elif cmd == "cycle":
        out = run(env)
    elif cmd == "weekly":
        out = run(env, fetch_week=1)
    elif cmd == "dump":
        out = dump(env)
    elif cmd == "recover":
        out = recover(env)
    elif cmd == "resolve_held":
        out = resolve_held(env)
    else:
        raise SystemExit(f"unknown command {cmd}")
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
