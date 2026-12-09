"""Browser acquisition scaffold (guide §8).

MVP: the browser performs regular EU Login and token handling; this adapter
only registers an export-response listener and hands the JSON to the offline
pipeline. Playwright is imported lazily so the offline pipeline stays usable
without it installed. UI navigation (``trigger_export``) remains to be
implemented and tested.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from ..domain.entities import EntityType
from ..errors import SourceUnavailableError
from .base import AcquiredExport


def matches_export(response, expected_url: str) -> bool:
    """Exact endpoint match (scheme/host/path/query) for a GET export response."""
    actual = urlsplit(response.url)
    expected = urlsplit(expected_url)
    return (
        response.request.method == "GET"
        and actual.scheme == expected.scheme
        and actual.netloc == expected.netloc
        and actual.path == expected.path
        and actual.query == expected.query
    )


async def capture_export(page, expected_url: str, trigger_export, timeout_ms: int = 120_000):
    async with page.expect_response(
        lambda response: matches_export(response, expected_url),
        timeout=timeout_ms,
    ) as pending:
        await trigger_export()

    response = await pending.value
    if response.status != 200:
        raise SourceUnavailableError(f"Export failed: HTTP {response.status}")

    content_type = response.headers.get("content-type", "").lower()
    if "application/json" not in content_type:
        raise SourceUnavailableError("Unexpected export response type")

    return await response.json()


class BrowserAcquirer:
    def __init__(self, config) -> None:
        self.config = config

    def acquire(self, entity_type: EntityType, trigger_export) -> AcquiredExport:
        import importlib.util

        if importlib.util.find_spec("playwright") is None:  # pragma: no cover
            raise SourceUnavailableError(
                "playwright is not installed; install the `browser` extra "
                "(`pip install portal-sync[browser]`)"
            )

        # TODO(step 7): open protected profile, ensure login, select organisation,
        # register the export listener before triggering the export action.
        raise SourceUnavailableError(
            "Browser UI navigation (trigger_export) is not implemented yet (guide §8)"
        )