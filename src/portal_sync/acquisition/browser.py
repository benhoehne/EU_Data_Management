"""Browser acquisition (guide §8).

The browser performs the regular EU Login and token handling. This module only
listens for the *exact* export responses (never the normal list endpoints),
validates status and content type, and hands the parsed JSON to the offline
pipeline. It never reads, stores or replays tokens, cookies or request headers.

Live flow: a visible browser window with a persistent profile opens the portal.
The human logs in, selects the organisation and triggers the exports; automated
UI navigation is deliberately not attempted until the real DOM is verified.

Diagnostics only contain sanitised information: the organisation id is replaced
by a placeholder and only query *keys* are kept, never values, headers or bodies.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from ..domain.entities import EntityType
from ..errors import (
    AccessDeniedError,
    AuthRequiredError,
    ConfigurationError,
    PortalSyncError,
    SourceSchemaChangedError,
    SourceUnavailableError,
)
from .base import AcquiredExport

EXPORT_PATH_NAMES = {
    EntityType.PROPOSALS: "proposal_export",
    EntityType.PROJECTS: "project_export",
}
MAX_OBSERVED_CALLS = 60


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
    """Programmatic capture: register the listener, then trigger the export."""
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


@dataclass(frozen=True)
class ObservedCall:
    """Sanitised record of an API call (no values, headers or bodies)."""

    method: str
    status: int
    path: str
    query_keys: tuple[str, ...]
    near_miss: bool

    def describe(self) -> str:
        query = f"?{','.join(self.query_keys)}=…" if self.query_keys else ""
        flag = "  <-- same path as an export, but not an exact match" if self.near_miss else ""
        return f"{self.method} {self.status} {self.path}{query}{flag}"


@dataclass
class AcquisitionResult:
    exports: dict[EntityType, AcquiredExport] = field(default_factory=dict)
    errors: dict[EntityType, PortalSyncError] = field(default_factory=dict)
    observed: list[ObservedCall] = field(default_factory=list)


class ExportCapture:
    """Collects exact-match export responses from a browser context."""

    def __init__(self, targets: dict[EntityType, str], organisation_id: str) -> None:
        self.targets = targets
        self.organisation_id = organisation_id
        self.api_netloc = urlsplit(next(iter(targets.values()))).netloc if targets else ""
        self.payloads: dict[EntityType, dict] = {}
        self.failures: dict[EntityType, PortalSyncError] = {}
        self.terminal: set[EntityType] = set()
        self.observed: list[ObservedCall] = []
        # Exports whose URL is an exact match except for the organisation id.
        self.other_organisation: set[EntityType] = set()

    def resolved(self) -> set[EntityType]:
        return set(self.payloads) | self.terminal

    def _foreign_organisation(self, response) -> tuple[EntityType | None, str]:
        """Detect an export call for a *different* organisation id than configured.

        Returns the entity and the foreign id found in the path (empty if none).
        """
        if response.request.method != "GET":
            return None, ""
        parts = urlsplit(response.url)
        for entity, url in self.targets.items():
            target = urlsplit(url)
            template = target.path.replace(self.organisation_id, "\0")
            if "\0" not in template or parts.query != target.query:
                continue
            prefix, _, suffix = template.partition("\0")
            if not (parts.path.startswith(prefix) and parts.path.endswith(suffix)):
                continue
            middle = parts.path[len(prefix) : len(parts.path) - len(suffix)]
            if middle and "/" not in middle and middle != self.organisation_id:
                return entity, middle
        return None, ""

    def _observe(self, response, near_miss_paths: set[str]) -> None:
        if len(self.observed) >= MAX_OBSERVED_CALLS:
            return
        parts = urlsplit(response.url)
        path = parts.path
        foreign_entity, foreign_id = self._foreign_organisation(response)
        near_miss = path.rstrip("/") in near_miss_paths
        if foreign_entity is not None:
            path = path.replace(foreign_id, "{other_organisation_id}")
            near_miss = True
        call = ObservedCall(
            method=response.request.method,
            status=response.status,
            path=path.replace(self.organisation_id, "{organisation_id}"),
            query_keys=tuple(sorted(parse_qs(parts.query, keep_blank_values=True))),
            near_miss=near_miss,
        )
        if call not in self.observed:
            self.observed.append(call)

    async def handle(self, response) -> None:
        """Playwright response callback; must never raise."""
        entity: EntityType | None = None
        try:
            if urlsplit(response.url).netloc != self.api_netloc:
                return
            near_miss_paths = {urlsplit(url).path.rstrip("/") for url in self.targets.values()}
            self._observe(response, near_miss_paths)
            foreign_entity, _ = self._foreign_organisation(response)
            if foreign_entity is not None:
                self.other_organisation.add(foreign_entity)
            entity = next(
                (kind for kind, url in self.targets.items() if matches_export(response, url)),
                None,
            )
            if entity is None or entity in self.payloads or entity in self.terminal:
                return
            await self._handle_export(entity, response)
        except Exception as exc:  # noqa: BLE001 - a listener must not break the browser
            if entity is not None and entity not in self.payloads:
                self.failures[entity] = SourceUnavailableError(
                    f"{entity.value}: unexpected capture error ({type(exc).__name__})"
                )

    async def _handle_export(self, entity: EntityType, response) -> None:
        status = response.status
        if status == 403:
            self.failures[entity] = AccessDeniedError(
                f"{entity.value}: access denied (HTTP 403); check organisation rights"
            )
            self.terminal.add(entity)
            return
        if status == 401:
            self.failures[entity] = AuthRequiredError(
                f"{entity.value}: not authenticated (HTTP 401); log in and trigger the export again"
            )
            return
        if status != 200:
            self.failures[entity] = SourceUnavailableError(
                f"{entity.value}: export failed with HTTP {status}"
            )
            return
        content_type = response.headers.get("content-type", "").lower()
        if "application/json" not in content_type:
            self.failures[entity] = AuthRequiredError(
                f"{entity.value}: export response is not JSON (likely a login page); "
                "log in and trigger the export again"
            )
            return
        try:
            payload = await response.json()
        except Exception:  # noqa: BLE001 - body unavailable or invalid JSON
            self.failures[entity] = SourceUnavailableError(
                f"{entity.value}: export response body is not readable JSON"
            )
            return
        if not isinstance(payload, dict):
            self.failures[entity] = SourceSchemaChangedError(
                f"{entity.value}: top-level export JSON is not an object"
            )
            self.terminal.add(entity)
            return
        self.payloads[entity] = payload
        self.failures.pop(entity, None)

    async def wait(
        self, needed: Iterable[EntityType], timeout_seconds: float, closed: asyncio.Event
    ) -> None:
        needed_set = set(needed)
        deadline = time.monotonic() + timeout_seconds
        while not needed_set <= self.resolved():
            if closed.is_set() or time.monotonic() >= deadline:
                return
            await asyncio.sleep(0.25)

    async def wait_answered(
        self, entity: EntityType, timeout_seconds: float, closed: asyncio.Event
    ) -> None:
        """Return once ``entity`` got any definite answer (success or failure)."""
        deadline = time.monotonic() + timeout_seconds
        while entity not in self.payloads and entity not in self.failures:
            if entity in self.terminal or closed.is_set() or time.monotonic() >= deadline:
                return
            await asyncio.sleep(0.1)

    def build_result(
        self, needed: Iterable[EntityType], timeout_seconds: float, browser_closed: bool
    ) -> AcquisitionResult:
        result = AcquisitionResult(observed=list(self.observed))
        for entity in needed:
            if entity in self.payloads:
                result.exports[entity] = AcquiredExport(
                    entity_type=entity, payload=self.payloads[entity], meta={"source": "browser"}
                )
            elif entity in self.failures:
                result.errors[entity] = self.failures[entity]
            elif entity in self.other_organisation:
                result.errors[entity] = ConfigurationError(
                    f"{entity.value}: the portal exported a different organisation than "
                    "portal.organisation_id in your config. Set it to the organisation id "
                    "shown in the portal URL (.../organisations/<id>/...) and run again."
                )
            elif browser_closed:
                result.errors[entity] = SourceUnavailableError(
                    f"{entity.value}: browser was closed before the export was captured"
                )
            else:
                result.errors[entity] = SourceUnavailableError(
                    f"{entity.value}: no matching export response within "
                    f"{int(timeout_seconds)} s (not logged in, wrong organisation, "
                    "or export not triggered)"
                )
        return result


async def wait_for_enter(closed: asyncio.Event, timeout: float) -> bool:
    """Wait for the user to press Enter; False if the browser closes or time runs out.

    Uses a daemon thread so a pending ``input()`` can never keep the process alive.
    """
    import threading

    loop = asyncio.get_running_loop()
    pressed: asyncio.Future = loop.create_future()

    def read() -> None:
        try:
            input()
        except EOFError:
            return  # no terminal: never treated as confirmation
        try:
            loop.call_soon_threadsafe(lambda: pressed.done() or pressed.set_result(True))
        except RuntimeError:
            return  # the event loop already finished; nobody is waiting any more

    threading.Thread(target=read, daemon=True).start()
    closed_waiter = asyncio.ensure_future(closed.wait())
    try:
        done, _ = await asyncio.wait(
            {pressed, closed_waiter}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
        )
    finally:
        closed_waiter.cancel()
    return pressed in done and not closed.is_set()


class BrowserAcquirer:
    """Assisted live acquisition in a visible, persistent browser profile."""

    def __init__(self, config, notify: Callable[[str], None] | None = None) -> None:
        self.config = config
        self.notify = notify or (lambda _message: None)

    def _require_organisation(self) -> None:
        organisation_id = self.config.portal.organisation_id.strip()
        if not organisation_id or organisation_id.startswith("<"):
            raise ConfigurationError(
                "portal.organisation_id is not set; edit your local config (runtime/config.toml)"
            )

    def targets(self, entities: Iterable[EntityType]) -> dict[EntityType, str]:
        return {
            entity: self.config.portal.endpoint(EXPORT_PATH_NAMES[entity]) for entity in entities
        }

    def acquire(self, entities: Iterable[EntityType], auto: bool = False) -> AcquisitionResult:
        import importlib.util

        needed = list(entities)
        self._require_organisation()
        if importlib.util.find_spec("playwright") is None:
            raise SourceUnavailableError(
                "playwright is not installed; run `pip install -e '.[browser]'` and "
                "`python -m playwright install chromium`"
            )
        return asyncio.run(self._acquire(needed, auto))

    def login(self) -> None:
        """Open the persistent profile so the human can log in; returns when closed."""
        import importlib.util

        if importlib.util.find_spec("playwright") is None:
            raise SourceUnavailableError(
                "playwright is not installed; run `pip install -e '.[browser]'` and "
                "`python -m playwright install chromium`"
            )
        asyncio.run(self._login())

    async def _login(self) -> None:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright

        acquisition = self.config.acquisition
        profile = Path(acquisition.browser_profile)
        profile.mkdir(parents=True, exist_ok=True)
        profile.chmod(0o700)
        closed = asyncio.Event()
        async with async_playwright() as playwright:
            try:
                context = await playwright.chromium.launch_persistent_context(
                    str(profile),
                    channel=acquisition.browser_channel,
                    headless=False,
                    no_viewport=True,
                )
            except PlaywrightError as exc:
                raise SourceUnavailableError(
                    f"Could not start the browser: {type(exc).__name__}. "
                    "Is it installed, and is the profile free?"
                ) from exc
            context.on("close", lambda *_: closed.set())
            page = context.pages[0] if context.pages else await context.new_page()
            try:
                await page.goto(self.config.portal.portal_url, wait_until="commit")
            except PlaywrightError:
                pass
            self.notify("Log in in the browser window, then close the window to finish.")
            try:
                await asyncio.wait_for(
                    closed.wait(), timeout=float(acquisition.interactive_timeout_seconds)
                )
            except TimeoutError:
                pass
            finally:
                if not closed.is_set():
                    try:
                        await context.close()
                    except PlaywrightError:
                        pass

    async def _pick_page(self, context):
        """Prefer the tab the user logged in with (tokens live per tab/session)."""
        portal_host = urlsplit(self.config.portal.portal_url).netloc
        pages = [p for p in context.pages if not p.is_closed()]
        on_portal = [p for p in pages if urlsplit(p.url).netloc == portal_host]
        if on_portal:
            return on_portal[-1]
        return pages[0] if pages else await context.new_page()

    async def _drive_ui(
        self, context, capture: ExportCapture, needed: list[EntityType],
        closed: asyncio.Event, per_export_timeout: float,
    ) -> None:
        """Open the portal's own list page and use its Download > Download Json menu.

        Verified by discovery: the portal page itself calls the export API (with the
        header the API requires), so nothing is read or replayed from the session.
        Controls are found by role and exact name; any failure is reported per step
        and the caller falls back to the manual flow.
        """
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import TimeoutError as PlaywrightTimeout

        ui = self.config.portal.ui
        step_ms = ui.step_timeout_seconds * 1000
        page = await self._pick_page(context)
        for entity in needed:
            if closed.is_set():
                return
            if entity in capture.payloads:
                continue
            capture.failures.pop(entity, None)
            self.notify(f"Opening the portal's {entity.value} page ...")
            try:
                await page.goto(self.config.portal.ui_url(entity.value), wait_until="domcontentloaded")
                button = page.get_by_role("button", name=ui.download_button, exact=True)
                await button.wait_for(state="visible", timeout=step_ms)
                await button.click(timeout=step_ms)
                item = page.get_by_role("menuitem", name=ui.download_json_item, exact=True)
                await item.click(timeout=step_ms)
            except PlaywrightTimeout:
                self.notify(
                    f"{entity.value}: could not find or click '{ui.download_button}' > "
                    f"'{ui.download_json_item}' within {ui.step_timeout_seconds} s (login "
                    "expired, no access to this organisation, or the portal layout changed)."
                )
                continue
            except PlaywrightError as exc:
                first_line = (str(exc).splitlines() or [type(exc).__name__])[0]
                self.notify(f"{entity.value}: UI step failed: {first_line}")
                continue
            await capture.wait_answered(entity, per_export_timeout, closed)
            failure = capture.failures.get(entity)
            if failure is not None and entity not in capture.payloads:
                self.notify(str(failure))

    async def _acquire(self, needed: list[EntityType], auto: bool = False) -> AcquisitionResult:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright

        acquisition = self.config.acquisition
        profile = Path(acquisition.browser_profile)
        profile.mkdir(parents=True, exist_ok=True)
        profile.chmod(0o700)  # the profile holds the live session: keep it private

        capture = ExportCapture(self.targets(needed), self.config.portal.organisation_id)
        closed = asyncio.Event()
        timeout = float(acquisition.interactive_timeout_seconds)

        async with async_playwright() as playwright:
            try:
                context = await playwright.chromium.launch_persistent_context(
                    str(profile),
                    channel=acquisition.browser_channel,
                    headless=False,
                    no_viewport=True,
                )
            except PlaywrightError as exc:
                raise SourceUnavailableError(
                    "Could not start the browser: "
                    f"{str(exc).splitlines()[0] if str(exc) else type(exc).__name__}. "
                    "Is it installed (`python -m playwright install chromium`)? "
                    "Is the same profile already open in another window?"
                ) from exc

            context.on("response", capture.handle)
            context.on("close", lambda *_: closed.set())
            closed_by_user = False
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                try:
                    await page.goto(self.config.portal.portal_url, wait_until="commit")
                except PlaywrightError:
                    self.notify(
                        "Could not open the portal start page automatically; "
                        "please navigate to it manually in the browser window."
                    )
                if auto:
                    self.notify(
                        "Browser is open. Log in with EU Login (no need to select an "
                        "organisation), then come back here and press Enter."
                    )
                    if await wait_for_enter(closed, timeout):
                        await self._drive_ui(
                            context, capture, needed, closed,
                            float(acquisition.timeout_seconds),
                        )
                        if not capture.resolved() >= set(needed) and not closed.is_set():
                            self.notify(
                                "Automatic UI steps did not deliver every export. Falling "
                                "back to manual: trigger the missing export(s) in the browser: "
                                + ", ".join(e.value for e in needed if e not in capture.resolved())
                                + f". Waiting up to {int(timeout)} s."
                            )
                else:
                    self.notify(
                        "Browser is open. Log in with EU Login, select your organisation and "
                        "trigger the export of the organisation-wide list(s): "
                        + ", ".join(entity.value for entity in needed)
                        + f". Waiting up to {int(timeout)} s."
                    )
                await capture.wait(needed, timeout, closed)
            finally:
                closed_by_user = closed.is_set()
                if not closed.is_set():
                    try:
                        await context.close()
                    except PlaywrightError:
                        pass
        return capture.build_result(needed, timeout, browser_closed=closed_by_user)
