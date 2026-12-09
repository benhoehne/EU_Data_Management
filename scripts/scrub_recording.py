"""Scrub an existing discovery recording in place (removes URL fragments with tokens
and anything recorded on login pages). Usage: python scripts/scrub_recording.py FILE"""
import json
import os
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as source:
    document = json.load(source)


def clean_url(url):
    if not isinstance(url, str) or "#" not in url:
        return url
    base, fragment = url.split("#", 1)
    route = fragment.split("?")[0]
    return base + ("#" + route if route.startswith("/") else "")


for event in document["events"]:
    if "url" in event:
        event["url"] = clean_url(event["url"])
    on_login_page = (event.get("route") or "").startswith("/cas/")
    if event["kind"] == "click" and on_login_page:
        for key in [k for k in event if k not in ("t", "kind")]:
            del event[key]
        event["redacted"] = "click outside the portal host (login page) not recorded"
    if event["kind"] == "controls" and on_login_page:
        event["controls"] = []
        event["redacted"] = "login page controls not recorded"

text = json.dumps(document, indent=2, ensure_ascii=False)
descriptor = os.open(path, os.O_WRONLY | os.O_TRUNC, 0o600)
with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
    handle.write(text)
print("eyJ present:", "eyJ" in text, "| id_token present:", "id_token" in text)
