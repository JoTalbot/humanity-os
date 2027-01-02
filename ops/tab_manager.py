"""Tab manager for the agent fleet browsers (project infrastructure).

Monitors open tabs in both profile browsers and closes unneeded ones.
Keeps: active agent chats (from state.json — matched by normalised URL and
by chat id, so %-encoded URLs like 'local-chatgpt%3A…' compare equal to
their decoded form), arena.ai and Google-account pages.
Grace: a tab (including about:blank) is closed only if it was already
present in the previous snapshot at least GRACE_SEC seconds ago
(protects in-flight agent tabs during setup and freshly created tabs).
Usage: python ops/tab_manager.py [--now] (--now: immediate cleanup, grace = 0)
"""

import json
import pathlib
import sys
import time
from urllib.parse import unquote, urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

SNAP = pathlib.Path("/tmp/tab_manager_snap.json")
KEEP_DOMAINS = ("arena.ai", "accounts.google.com", "myaccount.google.com")
GRACE_SEC = 0 if "--now" in sys.argv else 1800
now = time.time()


def norm(u):
    p = urlparse(unquote(u or ""))
    return p.netloc.lower(), p.path.rstrip("/")


def chat_id(u):
    path = norm(u)[1]
    return path.split("/c/", 1)[1] if "/c/" in path else ""


def agent_chats():
    urls, chats = set(), set()
    for path in pathlib.Path.home().glob(".local/share/hermes-*-agent*/state.json"):
        try:
            state = json.loads(path.read_text())
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(state, dict):
            chat_url = state.get("chat_url")
            if isinstance(chat_url, str) and chat_url:
                urls.add(norm(chat_url))
                cid = chat_id(chat_url)
                if cid:
                    chats.add(cid)
    return urls, chats


prev = {}
if SNAP.exists():
    try:
        prev = json.loads(SNAP.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError):
        prev = {}
if not isinstance(prev, dict):
    prev = {}

keep_urls, keep_chats = agent_chats()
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
                nu = norm(url)
                url_key = f"{port}|{nu[0]}{nu[1]}"
                # Per-tab grace key: page guid is stable for a tab's lifetime, so
                # a fresh tab never inherits the age of a dead same-URL tab.
                guid = getattr(getattr(page, "_impl_obj", None), "_guid", None) or str(id(page))
                key = f"{url_key}|{guid}"
                try:
                    if not url or url == "about:blank":
                        # Blank tabs are usually agent tabs just created and not
                        # yet navigated: give them the same grace as any other tab.
                        if GRACE_SEC == 0:
                            page.close()
                            closed.append("blank")
                            continue
                        first_seen = prev.get(key)
                        if first_seen is not None and now - float(first_seen) > GRACE_SEC:
                            page.close()
                            closed.append("blank")
                            continue
                        cur[key] = first_seen if first_seen is not None else now
                        kept += 1
                        continue
                    if url_key in seen and nu[0] not in KEEP_DOMAINS and nu[0] != "chatgpt.com":
                        # Never dedupe-close chatgpt/arena tabs: each agent holds
                        # its own instance tab and same-URL tabs are NOT redundant.
                        page.close()
                        closed.append(url[:55])
                        continue
                    seen.add(url_key)
                    if nu[0] in KEEP_DOMAINS:
                        cur[key] = prev.get(key, now)
                        kept += 1
                        continue
                    if nu in keep_urls:
                        cur[key] = prev.get(key, now)
                        kept += 1
                        continue
                    cid = chat_id(url)
                    if cid and cid in keep_chats:
                        cur[key] = prev.get(key, now)
                        kept += 1
                        continue
                    if any(
                        nu[0] == w[0]
                        and (nu[1] == w[1] or nu[1].startswith(w[1] + "/"))
                        for w in keep_urls
                    ):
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
