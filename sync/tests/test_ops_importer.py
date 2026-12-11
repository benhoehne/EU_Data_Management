"""The portal importer must only touch portal tables: user data survives changed portal data."""
import copy

from conftest import load_fixture
from sqlalchemy import text

from portal_sync.domain.entities import EntityType
from portal_sync.services.ingest import ingest_payload

USER_TABLES = ("field_definitions", "entity_field_values", "edit_log", "applied_changesets",
               "match_candidates", "merge_log")


def snapshot_user_tables(session):
    return {t: sorted(map(repr, session.execute(text(f"SELECT * FROM {t}")).all()))
            for t in USER_TABLES}


def test_import_with_changed_portal_data_leaves_user_data_untouched(session, example_config):
    payload = load_fixture("proposals.json")
    ingest_payload(session, EntityType.PROPOSALS, payload, example_config)
    entity_id = session.execute(text("SELECT id FROM proposals ORDER BY id LIMIT 1")).scalar()
    pi = session.execute(text(
        "SELECT id FROM field_definitions WHERE entity_type='proposal' AND key='pi'")).scalar()
    session.execute(text(
        "INSERT INTO entity_field_values (entity_type, entity_id, field_id, value, value_version, "
        "updated_by, updated_at) VALUES ('proposal', :e, :f, 'Muster, Erika', 3, 'alice', 't')"),
        {"e": entity_id, "f": pi})
    session.execute(text(
        "INSERT INTO edit_log (op, author, at) VALUES ('set_value', 'alice', 't')"))
    session.commit()
    before = snapshot_user_tables(session)

    changed = copy.deepcopy(payload)
    roots = example_config.response_roots.for_entity("proposals")
    records = next(v for v in (changed.get(roots[0], {}) or {}).values() if isinstance(v, list))
    for record in records:
        record["title"] = record["title"] + " (retitled by the portal)"
        record["status"] = "GRANTED"
    outcome = ingest_payload(session, EntityType.PROPOSALS, changed, example_config)
    assert outcome.changed == len(records)  # portal data really did change
    assert snapshot_user_tables(session) == before
    assert session.execute(text(
        "SELECT value, value_version FROM entity_field_values WHERE entity_id=:e"),
        {"e": entity_id}).all() == [("Muster, Erika", 3)]
