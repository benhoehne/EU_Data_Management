from sqlalchemy import select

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