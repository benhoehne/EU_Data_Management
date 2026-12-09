from portal_sync.config import load_config
from portal_sync.errors import ConfigurationError


def test_load_example_config(example_config):
    assert example_config.portal.organisation_id == "TEST_ORG"
    assert example_config.portal.api_base.endswith("/api/V1")
    assert example_config.import_.retain_raw_exports is False


def test_endpoints_compose(example_config):
    base = example_config.portal.api_base
    assert example_config.portal.endpoint("proposal_export") == (
        base + "/organisations/TEST_ORG/proposals/export"
    )
    # Trailing slash of the project-export path is preserved (guide §2.3).
    assert example_config.portal.endpoint("project_export") == (
        base + "/organisations/TEST_ORG/projects/export/"
    )


def test_missing_config_raises(tmp_path):
    import pytest

    with pytest.raises(ConfigurationError):
        load_config(tmp_path / "does_not_exist.toml")