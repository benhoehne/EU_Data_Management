"""Application configuration loading and validation (guide §4)."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .errors import ConfigurationError

DEFAULT_CONFIG_FILENAMES = ("runtime/config.toml", "config.toml", "config.example.toml")


def sync_root() -> Path:
    """The ``sync/`` folder of the monorepo (the one containing ``pyproject.toml``).

    Relative paths in the config (database, browser profile, ...) and the default config
    lookup are anchored here, so ``portal-sync`` behaves the same from every working
    directory and ``runtime/`` always lives in ``sync/runtime/``. Falls back to the
    current directory when the package is not run from a source checkout.
    """
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "pyproject.toml").is_file():
        return candidate
    return Path.cwd()


def resolve_local_path(value: str | Path) -> Path:
    """Make a configured path absolute: relative paths are anchored at :func:`sync_root`."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else sync_root() / path


class PortalPaths(BaseModel):
    proposal_list: str = "/organisations/{organisation_id}/proposals"
    proposal_export: str = "/organisations/{organisation_id}/proposals/export"
    project_list: str = "/organisations/{organisation_id}/projects"
    project_export: str = "/organisations/{organisation_id}/projects/export/"


class PortalUi(BaseModel):
    """Portal web-UI routes and control names used by `fetch --auto` (verified by discovery).

    Controls are located by accessible role and exact name, which is more stable than
    the generated CSS classes. Adjust the texts here if the portal wording changes.
    """

    base_url: str = "https://ec.europa.eu/info/funding-tenders/opportunities/portal"
    proposals_path: str = "/screen/myarea/organisations/{organisation_id}/proposals"
    projects_path: str = "/screen/myarea/organisations/{organisation_id}/projects"
    download_button: str = "Download"
    download_json_item: str = "Download Json"
    step_timeout_seconds: int = 50


class PortalConfig(BaseModel):
    organisation_id: str
    portal_url: str = (
        "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/myarea/organisations"
    )
    api_base: str = "https://api.tech.ec.europa.eu/sediaods/production/api/V1"
    paths: PortalPaths = Field(default_factory=PortalPaths)
    ui: PortalUi = Field(default_factory=PortalUi)

    def render(self, template: str) -> str:
        return template.format(organisation_id=self.organisation_id)

    def ui_url(self, entity_type: str) -> str:
        path = self.ui.proposals_path if entity_type == "proposals" else self.ui.projects_path
        return self.ui.base_url.rstrip("/") + self.render(path)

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
    # Optional installed browser channel for Playwright (e.g. "chrome", "msedge").
    # None uses the Chromium build installed by `playwright install chromium`.
    browser_channel: str | None = None
    timeout_seconds: int = 120
    # How long to wait for the human to log in and click export.
    interactive_timeout_seconds: int = 900


class ImportConfig(BaseModel):
    allow_physical_deletes: bool = False
    retain_raw_exports: bool = False
    min_records: int = 1
    shrink_ratio: float = 0.5


class IdentityConfig(BaseModel):
    """Record identity (plan step A2 / decision D1)."""

    # D1 is open: link a record whose ``draftId`` equals the ``internalId`` of an existing
    # record to that record (same UUID, version +1) instead of creating a new one. OFF until
    # the A1 evidence has been signed off at G1.
    link_by_draft_id: bool = False


class MatchingConfig(BaseModel):
    """Candidate generation (step A3). Thresholds are provisional until gateway G2."""

    min_score: dict[str, float] = {
        "same_proposal": 0.5,
        "duplicate": 0.5,
        "resubmission": 0.5,
        "proposal_project": 0.5,
    }
    # Title/acronym similarity (0..1) needed to call two records "similar".
    min_title_similarity: float = 0.6
    # Records without PI only get low-score suggestions, capped here (never auto-applied).
    missing_pi_max_score: float = 0.3
    missing_pi_min_score: float = 0.1
    # Deadlines (call closure) within this many days count as "close".
    deadline_days: int = 14


class UiConfig(BaseModel):
    """Local data-explorer UI (read-only; always bound to the loopback interface)."""

    port: int = 8765
    # Portal dates are epoch milliseconds; day boundaries are interpreted in this zone.
    timezone: str = "Europe/Brussels"
    default_page_size: int = 50


class SharedConfig(BaseModel):
    """Shared folder the Explorer app reads (plan A6). ``root`` is a per-machine setting."""

    root: str
    subfolder: str = "EU-Data-Explorer"
    keep_snapshots: int = Field(default=5, ge=2)
    signing_key: str = "runtime/keys/minisign.key"
    changeset_quarantine_hours: int = Field(default=24, ge=0)
    # lowest app that reads contract v1 and trusts the production key (first release 0.0.2)
    min_app_version: str = "0.0.2"
    # GitHub repository whose releases `release mirror` copies into releases/ (D7 fallback).
    releases_repo: str = "benhoehne/EU_Data_Management"
    # Guard 6: allowed relative size change against the previous snapshot (0.5 = +-50 %).
    size_tolerance: float = Field(default=0.5, gt=0)
    # Guard 3 uses [import].shrink_ratio.

    @field_validator("subfolder")
    @classmethod
    def _app_subfolder(cls, value: str) -> str:
        value = value.strip()  # a stray space in the TOML is not a different folder
        # The Explorer app always reads <root>/EU-Data-Explorer (plan D10); any other name
        # publishes where no app looks (seen 2026-12-11 with subfolder = "EU_Data").
        if value != "EU-Data-Explorer":
            raise ValueError(
                f"[shared] subfolder must be 'EU-Data-Explorer' (is {value!r}): the Explorer app "
                "always looks for that folder name below the shared root; rename the folder and "
                "remove the setting or set it to 'EU-Data-Explorer'"
            )
        return value

    def root_path(self) -> Path:
        return Path(self.root).expanduser()

    def signing_key_path(self) -> Path:
        return resolve_local_path(self.signing_key)


class AppConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    portal: PortalConfig
    response_roots: ResponseRoots = Field(default_factory=ResponseRoots)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    acquisition: AcquisitionConfig = Field(default_factory=AcquisitionConfig)
    ui: UiConfig = Field(default_factory=UiConfig)
    shared: SharedConfig | None = None
    matching: MatchingConfig = Field(default_factory=MatchingConfig)
    import_: ImportConfig = Field(default_factory=ImportConfig, alias="import")
    identity: IdentityConfig = Field(default_factory=IdentityConfig)

    def database_path(self) -> Path:
        return resolve_local_path(self.database.path)

    def browser_profile_path(self) -> Path:
        return resolve_local_path(self.acquisition.browser_profile)


def find_config_file() -> Path:
    env_path = os.environ.get("PORTAL_SYNC_CONFIG")
    candidates: list[Path] = []
    if env_path:
        candidates.append(Path(env_path))
    # sync/ first (works from any directory), then the current directory (legacy layout).
    for base in (sync_root(), Path.cwd()):
        for name in DEFAULT_CONFIG_FILENAMES:
            candidate = base / name
            if candidate not in candidates:
                candidates.append(candidate)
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
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigurationError(f"{target}: not valid TOML: {exc}") from exc
    try:
        return AppConfig.model_validate(data)
    except ValidationError as exc:
        details = "; ".join(
            f"[{'.'.join(str(p) for p in err['loc'])}] {err['msg'].removeprefix('Value error, ')}"
            for err in exc.errors())
        raise ConfigurationError(f"{target}: {details}") from exc