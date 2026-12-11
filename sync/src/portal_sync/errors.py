"""Domain error classes (guide §8)."""
from __future__ import annotations


class PortalSyncError(Exception):
    """Base class for expected application errors."""

    code = "UNKNOWN"
    exit_code = 1


class ConfigurationError(PortalSyncError):
    code = "CONFIGURATION"
    exit_code = 2


class SchemaBehindError(ConfigurationError):
    """The master's schema is not at the code's head revision (behind, or newer than this code)."""

    code = "SCHEMA_BEHIND"


class AuthRequiredError(PortalSyncError):
    code = "AUTH_REQUIRED"
    exit_code = 10


class AccessDeniedError(PortalSyncError):
    code = "ACCESS_DENIED"
    exit_code = 11


class SourceSchemaChangedError(PortalSyncError):
    code = "SOURCE_SCHEMA_CHANGED"
    exit_code = 20


class SourceValidationError(PortalSyncError):
    """The batch contains invalid or ambiguous records and must not be applied."""

    code = "SOURCE_VALIDATION"
    exit_code = 23


class SourceIncompleteError(PortalSyncError):
    code = "SOURCE_INCOMPLETE"
    exit_code = 21


class SourceUnavailableError(PortalSyncError):
    code = "SOURCE_UNAVAILABLE"
    exit_code = 22


class SharedFolderError(PortalSyncError):
    """Preflight/publish problem with the shared folder (unreachable, foreign or unsynced files)."""

    code = "SHARED_FOLDER"
    exit_code = 30


class GuardError(PortalSyncError):
    """A publish guard failed: nothing was published."""

    code = "PUBLISH_GUARD"
    exit_code = 31


class PublishError(PortalSyncError):
    code = "PUBLISH_FAILED"
    exit_code = 32


class LockError(PortalSyncError):
    code = "LOCKED"
    exit_code = 33


class RecoveryError(PortalSyncError):
    code = "RECOVERY"
    exit_code = 34



class StaleMasterError(PortalSyncError):
    """The shared folder is ahead of this master: another machine published since hand-over."""

    code = "STALE_MASTER"
    exit_code = 35


class HandedOverError(PortalSyncError):
    """This local master was handed over to another machine and must not write any more."""

    code = "HANDED_OVER"
    exit_code = 36


class HandoverError(PortalSyncError):
    """A ``handover export/import`` step was refused (nothing was changed)."""

    code = "HANDOVER"
    exit_code = 37


class ReleaseMirrorError(PortalSyncError):
    """``release mirror`` refused (download failed, signature/checksum mismatch, ...): nothing written."""

    code = "RELEASE_MIRROR"
    exit_code = 38
