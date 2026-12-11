from portal_sync.config import find_config_file, load_config, resolve_local_path, sync_root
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


def test_custom_response_roots_are_loaded(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text(
        "[portal]\norganisation_id = \"TEST_ORG\"\n"
        "[response_roots]\nproposals = [\"custom\", \"rows\"]\n",
        encoding="utf-8",
    )
    assert load_config(config).response_roots.for_entity("proposals") == ["custom", "rows"]


def test_relative_paths_are_anchored_at_sync_root(example_config):
    root = sync_root()
    assert (root / "pyproject.toml").is_file()
    assert example_config.database_path() == root / "runtime" / "database" / "portal.sqlite3"
    assert example_config.browser_profile_path() == root / "runtime" / "browser_profile"


def test_relative_paths_do_not_depend_on_working_directory(example_config, tmp_path, monkeypatch):
    expected = example_config.database_path()
    monkeypatch.chdir(tmp_path)
    assert example_config.database_path() == expected
    assert resolve_local_path("runtime/x") == sync_root() / "runtime" / "x"


def test_absolute_paths_are_kept(example_config, tmp_path):
    absolute = tmp_path / "db" / "portal.sqlite3"
    example_config.database.path = str(absolute)
    assert example_config.database_path() == absolute
    assert resolve_local_path(absolute) == absolute


def test_default_config_lookup_finds_sync_runtime_config(tmp_path, monkeypatch):
    monkeypatch.delenv("PORTAL_SYNC_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)  # an unrelated directory must not matter
    found = find_config_file()
    assert found.parent in (sync_root() / "runtime", sync_root())
    assert found.name in ("config.toml", "config.example.toml")


def test_env_var_config_wins(tmp_path, monkeypatch):
    custom = tmp_path / "custom.toml"
    custom.write_text('[portal]\norganisation_id = "X"\n', encoding="utf-8")
    monkeypatch.setenv("PORTAL_SYNC_CONFIG", str(custom))
    assert find_config_file() == custom


def test_missing_config_raises(tmp_path):
    import pytest

    with pytest.raises(ConfigurationError):
        load_config(tmp_path / "does_not_exist.toml")

def test_shared_subfolder_must_be_the_app_folder_name():
    import pytest
    from pydantic import ValidationError

    from portal_sync.config import SharedConfig

    assert SharedConfig(root="/x").subfolder == "EU-Data-Explorer"
    with pytest.raises(ValidationError, match="EU-Data-Explorer"):
        SharedConfig(root="/x", subfolder="EU_Data")


def test_subfolder_whitespace_is_ignored_and_bad_config_is_a_clean_error(tmp_path):
    import pytest

    from portal_sync.config import SharedConfig, load_config
    from portal_sync.errors import ConfigurationError

    assert SharedConfig(root="/x", subfolder=" EU-Data-Explorer ").subfolder == "EU-Data-Explorer"
    bad = tmp_path / "config.toml"
    bad.write_text('[portal]\norganisation_id = "X"\n[shared]\nroot = "/x"\nsubfolder = "EU_Data"\n')
    with pytest.raises(ConfigurationError, match=r"\[shared\.subfolder\] .*EU-Data-Explorer"):
        load_config(bad)
    broken = tmp_path / "broken.toml"
    broken.write_text("[portal\n")
    with pytest.raises(ConfigurationError, match="not valid TOML"):
        load_config(broken)
