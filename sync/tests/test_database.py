from sqlalchemy import inspect, select, text

from portal_sync.domain.entities import EntityType
from portal_sync.persistence import database, repositories
from portal_sync.persistence.models import Proposal

NEWER_TABLES = {
    "export_runs", "excel_export_states", "field_definitions", "entity_field_values",
    "edit_log", "applied_changesets", "match_candidates", "merge_log", "publish_log",
    "entity_aliases", "acronym_history", "handover_log", "teams", "team_members", "held_operations", "record_teams",
}


def _add_row(session):
    session.add(
        Proposal(
            id="x", organisation_key="TEST_ORG", source_key="K", source_hash="h",
            normalizer_version="canonical-v1", record_version=1,
            first_imported_at="2024-01-01T00:00:00+00:00",
        )
    )
    session.commit()


def test_new_database_uses_versioned_migrations(tmp_path):
    engine = database.make_engine(tmp_path / "new.sqlite3")
    database.upgrade_db(engine)
    database.upgrade_db(engine)
    assert inspect(engine).has_table("excel_export_states")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0013"
        assert connection.scalar(text("PRAGMA user_version")) == 1


def test_legacy_create_all_database_is_stamped_and_upgraded(tmp_path):
    from portal_sync.persistence.models import Base

    engine = database.make_engine(tmp_path / "legacy.sqlite3")
    legacy_metadata = type(Base.metadata)()
    for table in Base.metadata.tables.values():
        if table.name not in NEWER_TABLES:
            table.to_metadata(legacy_metadata)
    legacy_metadata.create_all(engine)
    # The original MVP schema predates the derived partner columns (migration 0003).
    with engine.begin() as connection:
        for table in ("proposal_partners", "project_partners"):
            for column in ("partner_status", "country", "total_cost", "requested_ec_contribution"):
                connection.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
        # ... the contact columns of migration 0012 (proposal_partners only) ...
        for column in ("contact_email", "contact_name", "contact_role"):
            connection.execute(text(f"ALTER TABLE proposal_partners DROP COLUMN {column}"))
        # ... the link provenance of migration 0007 ...
        connection.execute(text("DROP TABLE proposal_links"))
        for column in ("link_source", "candidate_id", "created_at"):
            connection.execute(text(f"ALTER TABLE proposal_project_links DROP COLUMN {column}"))
        # ... and the match columns / annotation tables replaced by migration 0005.
        for table in ("proposals", "projects"):
            connection.execute(text(f"ALTER TABLE {table} DROP COLUMN merged_into"))
        for table, fk in (("proposal_annotations", "proposal_id"), ("project_annotations", "project_id")):
            connection.execute(text(
                f"CREATE TABLE {table} (id VARCHAR(36) PRIMARY KEY, {fk} VARCHAR(36) NOT NULL, "
                "key VARCHAR(255) NOT NULL, value TEXT, created_at VARCHAR(40) NOT NULL, "
                "updated_at VARCHAR(40))"
            ))
        connection.execute(text(
            "INSERT INTO proposals (id, organisation_key, source_key, source_hash, "
            "normalizer_version, record_version, first_imported_at) VALUES "
            "('x', 'TEST_ORG', 'K', 'h', 'canonical-v1', 1, '2024-01-01T00:00:00+00:00')"
        ))
        connection.execute(text(
            "INSERT INTO proposal_annotations VALUES ('a1', 'x', 'owner', 'alice', 't', NULL)"
        ))

    database.upgrade_db(engine)
    assert inspect(engine).has_table("export_runs")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0013"
        assert connection.scalar(text("SELECT COUNT(*) FROM proposals")) == 1
        # annotation carried over into a user field
        assert connection.scalar(text(
            "SELECT v.value FROM entity_field_values v JOIN field_definitions d "
            "ON d.id = v.field_id WHERE d.key = 'owner' AND v.entity_id = 'x'"
        )) == "alice"


def test_backup_and_restore(tmp_path):
    db_path = tmp_path / "db.sqlite3"
    engine = database.make_engine(db_path)
    database.upgrade_db(engine)
    factory = database.make_session_factory(engine)
    with factory() as session:
        _add_row(session)
        assert repositories.count_entities(session, EntityType.PROPOSALS, "TEST_ORG") == 1

    backup_path = database.backup_database(db_path, tmp_path / "backup.sqlite3")
    restored = tmp_path / "restored.sqlite3"
    database.restore_database(backup_path, restored)

    engine2 = database.make_engine(restored)
    factory2 = database.make_session_factory(engine2)
    with factory2() as session:
        rows = session.scalars(select(Proposal)).all()
        assert len(rows) == 1
        assert rows[0].source_key == "K"
