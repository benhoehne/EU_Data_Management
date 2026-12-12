"""Constants and schema loading for the shared contract (contracts/, step A5)."""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from ..config import sync_root
from ..errors import ConfigurationError

CONTRACT_SCHEMA_VERSION = 1  # PRAGMA user_version of a published snapshot
CHANGESET_FORMAT_VERSION = 1
MANIFEST_FORMAT_VERSION = 1

# Tables that may appear in a published snapshot (whitelist, guard 5). Everything else in the
# master (staging, import bookkeeping, sync_*, publish_log, alembic_version, ...) is dropped.
PUBLISHED_TABLES = (
    "proposals",
    "projects",
    "proposal_partners",
    "project_partners",
    "proposal_project_links",
    "proposal_links",
    "field_definitions",
    "entity_field_values",
    "edit_log",
    "applied_changesets",
    "match_candidates",
    "merge_log",
)
# Added by parallel steps (A2 alias table). Published when present in the master.
# ``acronym_history`` (0004) feeds the acronym-history search of the app (contract v1.1, additive).
OPTIONAL_PUBLISHED_TABLES = (
    "proposal_aliases", "project_aliases", "entity_aliases", "acronym_history",
    # contract v1.3 (migration 0009): teams and their members; apps without them ignore them
    "teams", "team_members",
    # contract v1.5 (migration 0011): operations held for the operator (value-vs-value clashes)
    "held_operations",
    # contract v1.8 (migration 0013): the team of a proposal or project
    "record_teams",
)
# Columns that must never reach the shared folder.  ``source_hash`` and ``source_key`` are
# deliberately KEPT: the hash contains no business data and lets ``recover`` restore the change
# detection (no version bump after recovery); the key is needed by the app (contracts/schema.md).
STRIPPED_COLUMNS = {
    "proposals": ("source_payload_json",),
    "projects": ("source_payload_json",),
    "proposal_partners": ("data_json",),
    "project_partners": ("data_json",),
}
ENTITY_TABLES = {"proposal": "proposals", "project": "projects"}


def contracts_dir() -> Path:
    path = sync_root().parent / "contracts"
    if not path.is_dir():
        raise ConfigurationError(
            f"contracts/ folder not found next to sync/ ({path}); run portal-sync from a "
            "checkout of the monorepo"
        )
    return path


@cache
def load_schema(name: str) -> dict:
    return json.loads((contracts_dir() / name).read_text(encoding="utf-8"))


def validator(name: str):
    from jsonschema import Draft202012Validator

    return Draft202012Validator(load_schema(name))
