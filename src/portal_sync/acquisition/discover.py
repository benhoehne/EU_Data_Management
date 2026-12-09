"""Discovery mode: record how a human reaches the exports (guide §8).

Purpose: learn the portal's real controls so the click-through can be automated
against verified selectors instead of guesses. The recording is a timeline of
clicks, navigations, API calls and the controls visible after each step.

Privacy: no response bodies, request/response headers, cookies, tokens, form
values or table-row text are recorded; URL query values are dropped; the
organisation id is masked everywhere. The output file is written with mode 0600
under the git-ignored runtime directory.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ..domain.entities import EntityType
from ..errors import SourceUnavailableError
from .browser import EXPORT_PATH_NAMES, matches_export
from .discover_js import RECORDER_JS

SNAPSHOT_DELAY_SECONDS = 1.2
MAX_EVENTS = 2000


def mask(value: Any, organisation_id: str) -> Any:
    """Recursively replace the organisation id in all strings."""
    if not organisation_id:
        return value
    if isinstance(value, str):
        return value.replace(organisation_id, "{organisation_id}")
    if isinstance(value, list):
        return [mask(item, organisation_id) for item in value]
    if isinstance(value, dict):
        return {mask(k, organisation_id): mask(v, organisation_id) for k, v in value.items()}
    return value


def safe_url(url: str) -> str:
    """Scheme, host, path and a route-only hash; never query values."""
    parts = urlsplit(url)
    # Only route-like fragments ("#/path") are kept. OAuth redirects put tokens in the
    # fragment ("#id_token=..."), so every other fragment is dropped entirely.
    route = parts.fragment.split("?")[0]
    fragment = f"#{route}" if route.startswith("/") else ""
    keys = ",".join(sorted(parse_qs(parts.query, keep_blank_values=True)))
    query = f"?{keys}=…" if keys else ""
    return f"{parts.scheme}://{parts.netloc}{parts.path}{query}{fragment}"


class DiscoveryRecorder:
    def __init__(self, config, notify=None) -> None:
        self.config = config
        self.notify = notify or (lambda _m: None)
        self.organisation_id = config.portal.organisation_id.strip()
        self.targets = {
            entity: config.portal.endpoint(name) for entity, name in EXPORT_PATH_NAMES.items()
        }
        self.api_netloc = urlsplit(next(iter(self.targets.values()))).netloc
        self.portal_netloc = urlsplit(config.portal.portal_url).netloc
        self.started = time.monotonic()
        self.events: list[dict[str, Any]] = []
        self.dropped = 0
        self.recording_errors = 0
        self.pending: dict[int, asyncio.Future] = {}
        self.exports_matched: set[EntityType] = set()

    def _add(self, kind: str, **data: Any) -> None:
        if len(self.events) >= MAX_EVENTS:
            self.dropped += 1
            return
        self.events.append({"t": round(time.monotonic() - self.started, 2), "kind": kind, **data})

    def on_click(self, source, payload: str) -> None:
        page = getattr(source, "page", None) if not isinstance(source, dict) else source.get("page")
        # Login pages (other hosts) can show account names or passkey labels: never record them.
        if page is None or urlsplit(page.url).netloc != self.portal_netloc:
            self._add("click", redacted="click outside the portal host (login page) not recorded")
            return
        try:
            self._add("click", **json.loads(payload))
        except ValueError:
            self._add("click", error="unreadable click payload")
        if page is not None:
            self.schedule_snapshot(page, "after-click")

    def on_navigation(self, frame) -> None:
        try:
            if frame.parent_frame is None:
                self._add("navigation", url=safe_url(frame.url))
                self.schedule_snapshot(frame.page, "navigation")
        except Exception:  # noqa: BLE001 - recording must never break the browser
            self.recording_errors += 1

    def on_response(self, response) -> None:
        try:
            parts = urlsplit(response.url)
            request = response.request
            if parts.netloc != self.api_netloc and request.resource_type not in {
                "xhr", "fetch", "document",
            }:
                return
            matched = next(
                (e for e, url in self.targets.items() if matches_export(response, url)), None
            )
            if matched is not None:
                self.exports_matched.add(matched)
            self._add(
                "request",
                method=request.method,
                status=response.status,
                resource=request.resource_type,
                url=safe_url(response.url),
                contentType=(response.headers.get("content-type", "").split(";")[0] or None),
                exportMatch=matched.value if matched else None,
            )
        except Exception:  # noqa: BLE001 - recording must never break the browser
            self.recording_errors += 1

    def schedule_snapshot(self, page, reason: str) -> None:
        key = id(page)
        previous = self.pending.get(key)
        if previous and not previous.done():
            previous.cancel()
        self.pending[key] = asyncio.ensure_future(self._snapshot(page, reason))

    async def _snapshot(self, page, reason: str) -> None:
        try:
            await asyncio.sleep(SNAPSHOT_DELAY_SECONDS)
            if urlsplit(page.url).netloc != self.portal_netloc:
                return  # never describe controls of login pages
            snapshot = await page.evaluate("window.__psControls && window.__psControls()")
            if snapshot:
                self._add("controls", reason=reason, **snapshot)
        except Exception:  # noqa: BLE001 - page may be navigating or closed
            self.recording_errors += 1

    def document(self) -> dict[str, Any]:
        doc = {
            "recordedAt": datetime.now(UTC).isoformat(),
            "organisationMasked": True,
            "exportsMatched": sorted(e.value for e in self.exports_matched),
            "droppedEvents": self.dropped,
            "recordingErrors": self.recording_errors,
            "events": self.events,
        }
        return mask(doc, self.organisation_id)


def write_private_json(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2, ensure_ascii=False)
    path.chmod(0o600)


async def run_discovery(config, notify, out_path: Path) -> DiscoveryRecorder:
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright

    recorder = DiscoveryRecorder(config, notify)
    acquisition = config.acquisition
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
                f"Could not start the browser ({type(exc).__name__}); is it installed and the "
                "profile free?"
            ) from exc
        context.on("close", lambda *_: closed.set())
        context.on("response", recorder.on_response)
        context.on("page", lambda page: page.on("framenavigated", recorder.on_navigation))
        await context.expose_binding("__psRecord", recorder.on_click)
        await context.add_init_script(RECORDER_JS)
        page = context.pages[0] if context.pages else await context.new_page()
        page.on("framenavigated", recorder.on_navigation)
        try:
            await page.goto(config.portal.portal_url, wait_until="commit")
        except PlaywrightError:
            notify("Could not open the portal start page; navigate there manually.")
        notify(
            "Discovery is recording. Log in, select your organisation and click through to the "
            "organisation-wide proposals and projects lists and their export buttons, exactly "
            "as you would manually. Close the browser window when finished."
        )
        try:
            await asyncio.wait_for(
                closed.wait(), timeout=float(acquisition.interactive_timeout_seconds)
            )
        except TimeoutError:
            notify("Time limit reached; closing the browser.")
        finally:
            for task in recorder.pending.values():
                task.cancel()
            if not closed.is_set():
                try:
                    await context.close()
                except PlaywrightError:
                    pass

    write_private_json(out_path, recorder.document())
    return recorder
