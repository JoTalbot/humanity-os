"""Tab manager for the agent fleet browsers (project infrastructure).

Monitors open tabs in both profile browsers and closes unneeded ones.
Keeps: active agent chats (from state.json), arena.ai and Google-account pages.
Grace: a tab is closed only if it was already present in the previous snapshot
at least GRACE_SEC seconds ago (protects in-flight agent tabs during setup).
Usage: python ops/tab_manager.py [--now] (--now: immediate cleanup, grace = 0)
"""

import json
import pathlib
import sys
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

SNAP = pathlib.Path("/tmp/tab_manager_snap.json")
KEEP_DOMAINS = ("arena.ai", "accounts.google.com", "myaccount.google.com")
GRACE_SEC = 0 if "--now" in sys.argv else 900
now = time.time()


def agent_chats():
    urls = set()
    for path in pathlib.Path.home().glob(".local/share/hermes-*-agent*/state.json"):
        try:
            state = json.loads(path.read_text())
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(state, dict):
            chat_url = state.get("chat_url")
            if isinstance(chat_url, str) and chat_url:
                urls.add(chat_url)
    return urls


prev = {}
if SNAP.exists():
    try:
        prev = json.loads(SNAP.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError):
        prev = {}
if not isinstance(prev, dict):
    prev = {}

keep = agent_chats()
cur = {}
closed = []
for port in (9226, 9224):
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(
                f"http://127.0.0.1:{port}", timeout=45000
            )
            context = browser.contexts[0]
            seen = set()
            kept = 0
            for page in list(context.pages):
                url = (page.url or "").split("#")[0]
                key = f"{port}|{url}"
                try:
                    if not url or url == "about:blank":
                        page.close()
                        closed.append("blank")
                        continue
                    if key in seen:
                        page.close()
                        closed.append(url[:55])
                        continue
                    seen.add(key)
                    if any(domain in url for domain in KEEP_DOMAINS):
                        cur[key] = prev.get(key, now)
                        kept += 1
                        continue
                    if any(url.startswith(chat_url) for chat_url in keep):
                        cur[key] = prev.get(key, now)
                        kept += 1
                        continue
                    first_seen = prev.get(key)
                    if first_seen is not None and now - float(first_seen) > GRACE_SEC:
                        page.close()
                        closed.append(url[:55])
                        continue
                    cur[key] = first_seen if first_seen is not None else now
                    kept += 1
                except (PlaywrightError, OSError, TypeError, ValueError):
                    continue
            print(f"port {port}: kept {kept}")
    except (PlaywrightError, OSError, IndexError) as error:
        print(f"port {port}: ERR {type(error).__name__}")

SNAP.write_text(json.dumps(cur), encoding="utf-8")
print(f"closed {len(closed)}: {closed[:10]}")
