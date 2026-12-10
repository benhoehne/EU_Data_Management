from sqlalchemy import inspect, select, text

from portal_sync.domain.entities import EntityType
from portal_sync.persistence import database, repositories
from portal_sync.persistence.models import Proposal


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
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0003"


def test_legacy_create_all_database_is_stamped_and_upgraded(tmp_path):
    from portal_sync.persistence.models import Base

    engine = database.make_engine(tmp_path / "legacy.sqlite3")
    legacy_metadata = type(Base.metadata)()
    for table in Base.metadata.tables.values():
        if table.name not in {"export_runs", "excel_export_states"}:
            table.to_metadata(legacy_metadata)
    legacy_metadata.create_all(engine)
    # The original MVP schema predates the derived partner columns (migration 0003).
    with engine.begin() as connection:
        for table in ("proposal_partners", "project_partners"):
            for column in ("partner_status", "country", "total_cost", "requested_ec_contribution"):
                connection.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
    factory = database.make_session_factory(engine)
    with factory() as session:
        _add_row(session)

    database.upgrade_db(engine)
    assert inspect(engine).has_table("export_runs")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0003"
        assert connection.scalar(text("SELECT COUNT(*) FROM proposals")) == 1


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