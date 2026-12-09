"""Application configuration loading and validation (guide §4)."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .errors import ConfigurationError

DEFAULT_CONFIG_FILENAMES = ("config.toml", "config.example.toml")


class PortalPaths(BaseModel):
    proposal_list: str = "/organisations/{organisation_id}/proposals"
    proposal_export: str = "/organisations/{organisation_id}/proposals/export"
    project_list: str = "/organisations/{organisation_id}/projects"
    project_export: str = "/organisations/{organisation_id}/projects/export/"


class PortalConfig(BaseModel):
    organisation_id: str
    portal_url: str = (
        "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/myarea/organisations"
    )
    api_base: str = "https://api.tech.ec.europa.eu/sediaods/production/api/V1"
    paths: PortalPaths = Field(default_factory=PortalPaths)

    def render(self, template: str) -> str:
        return template.format(organisation_id=self.organisation_id)

    def endpoint(self, name: str) -> str:
        template = getattr(self.paths, name)
        return self.api_base.rstrip("/") + self.render(template)


class ResponseRoots(BaseModel):
    proposals: list[str] = ["proposalList", "odsOrganisationProposal"]
    projects: list[str] = ["projectList", "odsUserProject"]

    def for_entity(self, entity_type: str) -> list[str]:
        return list(self.proposals if entity_type == "proposals" else self.projects)


class DatabaseConfig(BaseModel):
    path: str = "runtime/database/portal.sqlite3"


class AcquisitionConfig(BaseModel):
    mode: str = "browser"
    browser_profile: str = "runtime/browser_profile"
    timeout_seconds: int = 120


class ImportConfig(BaseModel):
    allow_physical_deletes: bool = False
    retain_raw_exports: bool = False
    min_records: int = 1
    shrink_ratio: float = 0.5


class AppConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    portal: PortalConfig
    response_roots: ResponseRoots = Field(default_factory=ResponseRoots)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    acquisition: AcquisitionConfig = Field(default_factory=AcquisitionConfig)
    import_: ImportConfig = Field(default_factory=ImportConfig, alias="import")

    def database_path(self) -> Path:
        return Path(self.database.path)


def find_config_file() -> Path:
    env_path = os.environ.get("PORTAL_SYNC_CONFIG")
    candidates: list[Path] = []
    if env_path:
        candidates.append(Path(env_path))
    candidates.extend(Path.cwd() / name for name in DEFAULT_CONFIG_FILENAMES)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ConfigurationError(
        "No config file found (looked for: " + ", ".join(str(c) for c in candidates) + ")"
    )


def load_config(path: str | Path | None = None) -> AppConfig:
    target = Path(path) if path is not None else find_config_file()
    if not target.is_file():
        raise ConfigurationError(f"Config file not found: {target}")
    data = tomllib.loads(target.read_text(encoding="utf-8"))
    return AppConfig.model_validate(data)