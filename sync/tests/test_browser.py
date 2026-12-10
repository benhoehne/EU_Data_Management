import asyncio
import importlib.util
import json
from types import SimpleNamespace

import pytest

from portal_sync.acquisition.browser import ExportCapture, matches_export
from portal_sync.domain.entities import EntityType
from portal_sync.errors import (
    AccessDeniedError,
    AuthRequiredError,
    SourceSchemaChangedError,
    SourceUnavailableError,
)
from portal_sync.services.parser import describe_shape

API = "https://api.tech.ec.europa.eu/sediaods/production/api/V1/organisations/TEST_ORG"
PROPOSAL_EXPORT = f"{API}/proposals/export"
PROJECT_EXPORT = f"{API}/projects/export/"
TARGETS = {EntityType.PROPOSALS: PROPOSAL_EXPORT, EntityType.PROJECTS: PROJECT_EXPORT}
ENVELOPE = {"proposalList": {"odsOrganisationProposal": [{"internalId": "P-1"}]}}


class FakeResponse:
    def __init__(self, url, status=200, content_type="application/json", body=None, method="GET"):
        self.url = url
        self.status = status
        self.headers = {"content-type": content_type}
        self.request = SimpleNamespace(method=method)
        self._body = ENVELOPE if body is None else body

    async def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def run(capture, response):
    asyncio.run(capture.handle(response))


def make_capture():
    return ExportCapture(dict(TARGETS), "TEST_ORG")


def test_exact_export_is_captured():
    capture = make_capture()
    run(capture, FakeResponse(PROPOSAL_EXPORT))
    assert capture.payloads[EntityType.PROPOSALS] == ENVELOPE
    assert capture.resolved() == {EntityType.PROPOSALS}


def test_project_export_requires_trailing_slash():
    capture = make_capture()
    run(capture, FakeResponse(f"{API}/projects/export"))
    assert not capture.payloads
    assert any(call.near_miss for call in capture.observed)
    run(capture, FakeResponse(PROJECT_EXPORT, body={"projectList": {}}))
    assert EntityType.PROJECTS in capture.payloads


@pytest.mark.parametrize(
    "url",
    [
        f"{API}/proposals",
        f"{API}/proposals/export?page=1",
        f"{API.replace('TEST_ORG', 'OTHER_ORG')}/proposals/export",
        API.replace("/V1/", "/v1/") + "/proposals/export",
    ],
)
def test_lookalike_urls_are_rejected(url):
    capture = make_capture()
    run(capture, FakeResponse(url))
    assert not capture.payloads
    assert not capture.failures


def test_non_get_is_ignored():
    capture = make_capture()
    run(capture, FakeResponse(PROPOSAL_EXPORT, method="POST"))
    assert not capture.payloads


def test_other_hosts_are_ignored_and_not_observed():
    capture = make_capture()
    run(capture, FakeResponse("https://example.org/anything"))
    assert not capture.observed


def test_organisation_id_is_masked_in_observations():
    capture = make_capture()
    run(capture, FakeResponse(f"{API}/proposals"))
    described = capture.observed[0].describe()
    assert "TEST_ORG" not in described
    assert "{organisation_id}" in described


def test_export_of_other_organisation_is_reported_as_configuration_error():
    from portal_sync.errors import ConfigurationError

    capture = make_capture()
    other = API.replace("TEST_ORG", "OTHER_ORG")
    run(capture, FakeResponse(f"{other}/proposals/export"))
    assert not capture.payloads
    described = capture.observed[0].describe()
    assert "OTHER_ORG" not in described
    assert "{other_organisation_id}" in described
    assert "not an exact match" in described
    result = capture.build_result([EntityType.PROPOSALS, EntityType.PROJECTS], 1, True)
    assert isinstance(result.errors[EntityType.PROPOSALS], ConfigurationError)
    assert "organisation_id" in str(result.errors[EntityType.PROPOSALS])
    # the other entity was never seen: still the generic message
    assert "closed" in str(result.errors[EntityType.PROJECTS])


def test_login_page_is_auth_required_and_retryable():
    capture = make_capture()
    run(capture, FakeResponse(PROPOSAL_EXPORT, content_type="text/html"))
    assert isinstance(capture.failures[EntityType.PROPOSALS], AuthRequiredError)
    assert capture.resolved() == set()
    run(capture, FakeResponse(PROPOSAL_EXPORT))  # user logs in and retries
    assert EntityType.PROPOSALS in capture.payloads
    assert EntityType.PROPOSALS not in capture.failures


def test_http_401_is_retryable_but_403_is_terminal():
    capture = make_capture()
    run(capture, FakeResponse(PROPOSAL_EXPORT, status=401))
    assert isinstance(capture.failures[EntityType.PROPOSALS], AuthRequiredError)
    assert capture.resolved() == set()
    run(capture, FakeResponse(PROPOSAL_EXPORT, status=403))
    assert isinstance(capture.failures[EntityType.PROPOSALS], AccessDeniedError)
    assert capture.resolved() == {EntityType.PROPOSALS}


def test_server_error_and_unreadable_json_are_unavailable():
    capture = make_capture()
    run(capture, FakeResponse(PROPOSAL_EXPORT, status=500))
    assert isinstance(capture.failures[EntityType.PROPOSALS], SourceUnavailableError)
    run(capture, FakeResponse(PROJECT_EXPORT, body=ValueError("bad json")))
    assert isinstance(capture.failures[EntityType.PROJECTS], SourceUnavailableError)


def test_non_object_json_is_schema_error():
    capture = make_capture()
    run(capture, FakeResponse(PROPOSAL_EXPORT, body=[1, 2]))
    assert isinstance(capture.failures[EntityType.PROPOSALS], SourceSchemaChangedError)
    assert capture.resolved() == {EntityType.PROPOSALS}


def test_first_success_wins_and_later_duplicates_are_ignored():
    capture = make_capture()
    run(capture, FakeResponse(PROPOSAL_EXPORT))
    run(capture, FakeResponse(PROPOSAL_EXPORT, body={"other": 1}))
    assert capture.payloads[EntityType.PROPOSALS] == ENVELOPE


def test_build_result_reports_each_missing_entity():
    capture = make_capture()
    run(capture, FakeResponse(PROPOSAL_EXPORT))
    result = capture.build_result(list(TARGETS), timeout_seconds=5, browser_closed=False)
    assert set(result.exports) == {EntityType.PROPOSALS}
    assert "no matching export response" in str(result.errors[EntityType.PROJECTS])
    closed = capture.build_result(list(TARGETS), timeout_seconds=5, browser_closed=True)
    assert "browser was closed" in str(closed.errors[EntityType.PROJECTS])


def test_matches_export_requires_exact_query():
    assert not matches_export(FakeResponse(PROPOSAL_EXPORT + "?x=1"), PROPOSAL_EXPORT)


def test_describe_shape_never_exposes_values():
    shape = describe_shape({"a": {"b": [{"secret": "token-value", "n": 1}]}})
    text = json.dumps(shape)
    assert "token-value" not in text
    assert "secret" in text and "str" in text


CORS = {"access-control-allow-origin": "*"}


@pytest.mark.skipif(
    importlib.util.find_spec("playwright") is None, reason="playwright not installed"
)
def test_capture_with_real_chromium_events():
    from playwright.async_api import async_playwright

    async def scenario():
        capture = make_capture()
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context = await browser.new_context()
            context.on("response", capture.handle)

            async def export_ok(route):
                await route.fulfill(
                    status=200, content_type="application/json",
                    body=json.dumps(ENVELOPE), headers=CORS,
                )

            async def login_html(route):
                await route.fulfill(
                    status=200, content_type="text/html", body="<html>login</html>", headers=CORS
                )

            await context.route(PROPOSAL_EXPORT, export_ok)
            await context.route(PROJECT_EXPORT, login_html)
            await context.route("https://portal.invalid/**", login_html)
            page = await context.new_page()
            await page.goto("https://portal.invalid/")
            await page.evaluate(
                "async ([a, b]) => { await fetch(a); await fetch(b); }",
                [PROPOSAL_EXPORT, PROJECT_EXPORT],
            )
            await asyncio.sleep(0.5)
            await browser.close()
        return capture

    capture = asyncio.run(scenario())
    assert capture.payloads[EntityType.PROPOSALS] == ENVELOPE
    assert isinstance(capture.failures[EntityType.PROJECTS], AuthRequiredError)


def test_placeholder_organisation_is_refused(example_config):
    from portal_sync.acquisition.browser import BrowserAcquirer
    from portal_sync.errors import ConfigurationError

    example_config.portal.organisation_id = "<ORGANISATION_ID>"
    with pytest.raises(ConfigurationError, match="organisation_id"):
        BrowserAcquirer(example_config).acquire([EntityType.PROPOSALS])


def test_targets_use_configured_exact_urls(example_config):
    from portal_sync.acquisition.browser import BrowserAcquirer

    targets = BrowserAcquirer(example_config).targets(list(EntityType))
    assert targets[EntityType.PROPOSALS].endswith("/organisations/TEST_ORG/proposals/export")
    assert targets[EntityType.PROJECTS].endswith("/organisations/TEST_ORG/projects/export/")


needs_playwright = pytest.mark.skipif(
    importlib.util.find_spec("playwright") is None, reason="playwright not installed"
)


def test_wait_answered_returns_on_failure_without_waiting_for_timeout():
    import time

    capture = make_capture()
    run(capture, FakeResponse(PROPOSAL_EXPORT, content_type="text/html"))

    async def go():
        start = time.monotonic()
        await capture.wait_answered(EntityType.PROPOSALS, 30, asyncio.Event())
        return time.monotonic() - start

    assert asyncio.run(go()) < 2


def test_wait_for_enter_returns_false_when_browser_closes(monkeypatch):
    from portal_sync.acquisition.browser import wait_for_enter

    monkeypatch.setattr("builtins.input", lambda *a: __import__("time").sleep(5))

    async def go():
        closed = asyncio.Event()
        asyncio.get_running_loop().call_later(0.2, closed.set)
        return await wait_for_enter(closed, 10)

    assert asyncio.run(go()) is False


def test_wait_for_enter_true_on_enter_and_false_on_eof(monkeypatch):
    from portal_sync.acquisition.browser import wait_for_enter

    monkeypatch.setattr("builtins.input", lambda *a: "")
    assert asyncio.run(wait_for_enter(asyncio.Event(), 5)) is True

    def eof(*a):
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    assert asyncio.run(wait_for_enter(asyncio.Event(), 0.5)) is False


PORTAL = "https://ec.europa.eu/info/funding-tenders/opportunities/portal"
PROPOSALS_PAGE = f"{PORTAL}/screen/myarea/organisations/TEST_ORG/proposals"
PROJECTS_PAGE = f"{PORTAL}/screen/myarea/organisations/TEST_ORG/projects"


def portal_html(export_url, with_download=True, menu_label="Download Json"):
    """Fake of the real structure: EUI button 'Download' -> menu item 'Download Json'."""
    if not with_download:
        return "<html><body><button>Actions</button></body></html>"
    return f"""<html><body>
<button class="eui-button" onclick="document.getElementById('m').style.display='block'">Download</button>
<div id="m" style="display:none"><button role="menuitem" onclick="fetch('{export_url}')">{menu_label}</button>
<button role="menuitem">Download Excel</button></div></body></html>"""


def _drive(example_config, pages, api, needed, timeout_s=2):
    """Run _drive_ui against a fake portal + mocked export API in real Chromium."""
    from playwright.async_api import async_playwright

    from portal_sync.acquisition.browser import BrowserAcquirer

    example_config.portal.ui.step_timeout_seconds = timeout_s
    messages, visited = [], []

    async def scenario():
        acquirer = BrowserAcquirer(example_config, notify=messages.append)
        capture = ExportCapture(acquirer.targets(needed), "TEST_ORG")
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context = await browser.new_context()
            context.on("response", capture.handle)
            def make_server(url, html):
                async def serve(route):
                    visited.append(url)
                    await route.fulfill(status=200, content_type="text/html", body=html)

                return serve

            for url, html in pages.items():
                await context.route(url, make_server(url, html))
            for url, handler in api.items():
                await context.route(url, handler)
            await context.new_page()
            await acquirer._drive_ui(context, capture, needed, asyncio.Event(), 5)
            await browser.close()
        return capture

    return asyncio.run(scenario()), messages, visited


async def api_ok(route):
    await route.fulfill(
        status=200, content_type="application/json", body=json.dumps(ENVELOPE), headers=CORS
    )


@needs_playwright
def test_drive_ui_clicks_through_both_pages_and_captures_exports(example_config):
    capture, _, visited = _drive(
        example_config,
        {PROPOSALS_PAGE: portal_html(PROPOSAL_EXPORT), PROJECTS_PAGE: portal_html(PROJECT_EXPORT)},
        {PROPOSAL_EXPORT: api_ok, PROJECT_EXPORT: api_ok},
        [EntityType.PROPOSALS, EntityType.PROJECTS],
    )
    assert set(capture.payloads) == {EntityType.PROPOSALS, EntityType.PROJECTS}
    assert visited == [PROPOSALS_PAGE, PROJECTS_PAGE]


@needs_playwright
def test_drive_ui_reports_missing_control_instead_of_hanging(example_config):
    import time

    start = time.monotonic()
    capture, messages, _ = _drive(
        example_config,
        {PROPOSALS_PAGE: portal_html(PROPOSAL_EXPORT, with_download=False)},
        {},
        [EntityType.PROPOSALS],
    )
    assert time.monotonic() - start < 15
    assert not capture.payloads
    assert any("could not find or click" in m for m in messages)


@needs_playwright
def test_drive_ui_requires_exact_menu_item_name(example_config):
    capture, messages, _ = _drive(
        example_config,
        {PROPOSALS_PAGE: portal_html(PROPOSAL_EXPORT, menu_label="Download Json file")},
        {PROPOSAL_EXPORT: api_ok},
        [EntityType.PROPOSALS],
    )
    assert not capture.payloads
    assert any("could not find or click" in m for m in messages)


@needs_playwright
def test_drive_ui_reports_api_rejection_after_click(example_config):
    async def unauthorised(route):
        await route.fulfill(status=401, content_type="application/json", body="{}", headers=CORS)

    capture, messages, _ = _drive(
        example_config,
        {PROPOSALS_PAGE: portal_html(PROPOSAL_EXPORT)},
        {PROPOSAL_EXPORT: unauthorised},
        [EntityType.PROPOSALS],
    )
    assert isinstance(capture.failures[EntityType.PROPOSALS], AuthRequiredError)
    assert any("401" in m for m in messages)


def test_ui_urls_use_configured_organisation(example_config):
    assert example_config.portal.ui_url("proposals") == PROPOSALS_PAGE
    assert example_config.portal.ui_url("projects") == PROJECTS_PAGE
