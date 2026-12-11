import sys
from pathlib import Path

import pytest

# Make the src/ package importable regardless of installation.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from portal_sync.config import load_config
from portal_sync.persistence import database

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_fixture(name: str):
    return __import__("json").loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def fixture_db(tmp_path_factory):
    """The deterministic contract fixture database (built once with the real migrations)."""
    from ops_support import load_builder

    out = tmp_path_factory.mktemp("contract") / "fixture.sqlite3"
    load_builder().build(out)
    return out


@pytest.fixture
def env(tmp_path, fixture_db):
    from ops_support import make_env

    return make_env(tmp_path, fixture_db)


@pytest.fixture
def engine(tmp_path):
    eng = database.make_engine(tmp_path / "test.sqlite3")
    database.upgrade_db(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine):
    factory = database.make_session_factory(engine)
    with factory() as s:
        yield s


@pytest.fixture
def example_config():
    cfg = load_config(Path(__file__).resolve().parents[1] / "config.example.toml")
    cfg.portal.organisation_id = "TEST_ORG"
    return cfg