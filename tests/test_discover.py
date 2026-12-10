import asyncio
import importlib.util
import json
import sys
from types import SimpleNamespace

import pytest

from portal_sync.acquisition.discover import DiscoveryRecorder, mask, safe_url, write_private_json
from portal_sync.acquisition.discover_js import RECORDER_JS


def test_safe_url_drops_query_values_but_keeps_keys_and_route():
    url = "https://x.example/a/b?token=SECRET&page=2#/org/list?id=SECRET2"
    result = safe_url(url)
    assert "SECRET" not in result
    assert result == "https://x.example/a/b?page,token=…#/org/list"


def test_mask_replaces_organisation_in_nested_values_and_keys():
    doc = {"ORG1": ["/o/ORG1/p", {"u": "ORG1"}]}
    assert mask(doc, "ORG1") == {"{organisation_id}": ["/o/{organisation_id}/p", {"u": "{organisation_id}"}]}


def test_private_json_is_written(tmp_path):
    out = tmp_path / "d" / "flow.json"
    write_private_json(out, {"a": 1})
    assert json.loads(out.read_text()) == {"a": 1}


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows does not expose POSIX permission bits via os.stat"
)
def test_private_json_has_owner_only_permissions(tmp_path):
    out = tmp_path / "d" / "flow.json"
    write_private_json(out, {"a": 1})
    assert out.stat().st_mode & 0o777 == 0o600


def make_recorder(example_config):
    example_config.portal.organisation_id = "SECRETORG"
    return DiscoveryRecorder(example_config)


def fake_response(url, status=200, method="GET", resource="xhr", ctype="application/json"):
    return SimpleNamespace(
        url=url, status=status, headers={"content-type": ctype},
        request=SimpleNamespace(method=method, resource_type=resource),
    )


API = "https://api.tech.ec.europa.eu/sediaods/production/api/V1/organisations/SECRETORG"


def test_exact_exports_are_flagged_and_document_is_masked(example_config):
    recorder = make_recorder(example_config)
    recorder.on_response(fake_response(f"{API}/proposals/export"))
    recorder.on_response(fake_response(f"{API}/projects?secret=1"))
    recorder.on_response(fake_response("https://cdn.example/app.js", resource="script"))
    document = recorder.document()
    assert document["exportsMatched"] == ["proposals"]
    text = json.dumps(document)
    assert "SECRETORG" not in text and "secret=1" not in text
    requests = [e for e in document["events"] if e["kind"] == "request"]
    assert [r["exportMatch"] for r in requests] == ["proposals", None]
    assert len(requests) == 2  # script from another host is not recorded


def test_event_cap_counts_dropped_events(example_config):
    recorder = make_recorder(example_config)
    for _ in range(2005):
        recorder._add("click")
    assert len(recorder.events) == 2000
    assert recorder.dropped == 5


PAGE = """<html><body>
<button id="export-btn" data-testid="export-all" aria-label="Export all">Export</button>
<a href="/list?secret=1#/orgs?token=ABC">Organisation proposals</a>
<table><tr><td>Confidential Project Name
  <button class="row-btn" title="Edit Confidential Project Name">Edit Confidential</button>
</td></tr></table>
<input type="text" id="search" value="my private search">
</body></html>"""


@pytest.mark.skipif(
    importlib.util.find_spec("playwright") is None, reason="playwright not installed"
)
def test_recorder_js_redacts_row_text_and_reads_no_form_values():
    from playwright.async_api import async_playwright

    async def scenario():
        clicks = []
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context = await browser.new_context()
            await context.expose_binding("__psRecord", lambda _s, payload: clicks.append(payload))
            await context.add_init_script(RECORDER_JS)
            page = await context.new_page()
            await page.route("https://portal.invalid/**", lambda r: r.fulfill(
                status=200, content_type="text/html", body=PAGE))
            await page.goto("https://portal.invalid/start")
            controls = await page.evaluate("window.__psControls()")
            await page.click("#export-btn")
            await page.click(".row-btn")
            await browser.close()
        return clicks, controls

    clicks, controls = asyncio.run(scenario())
    everything = json.dumps({"clicks": clicks, "controls": controls})
    assert "Confidential" not in everything
    assert "private search" not in everything
    assert "ABC" not in everything and "secret=1" not in everything
    export_click = json.loads(clicks[0])["target"]
    assert export_click["id"] == "export-btn"
    assert export_click["testIds"] == {"data-testid": "export-all"}
    assert export_click["text"] == "Export"
    row_click = json.loads(clicks[1])["target"]
    assert row_click["inTableRow"] is True
    assert row_click["text"].startswith("<redacted")
    labels = [c["text"] for c in controls["controls"]]
    assert "Export" in labels and "Organisation proposals" in labels
