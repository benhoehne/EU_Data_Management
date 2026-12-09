"""Domain error classes (guide §8)."""
from __future__ import annotations


class PortalSyncError(Exception):
    """Base class for expected application errors."""

    code = "UNKNOWN"
    exit_code = 1


class ConfigurationError(PortalSyncError):
    code = "CONFIGURATION"
    exit_code = 2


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