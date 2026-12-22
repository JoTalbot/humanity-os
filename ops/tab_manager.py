#!/usr/bin/env python3
"""Tab manager for the agent fleet browsers (project infrastructure).

Monitors open tabs in both profile browsers and closes unneeded ones.
Keeps: active agent chats (from state.json), arena.ai and Google-account pages.
Grace: a tab is closed only if it was already present in the previous snapshot
at least GRACE_SEC seconds ago (protects in-flight agent tabs during setup).
Usage: tab_manager.py [--now]   (--now: immediate cleanup, grace = 0)
"""
import json, time, pathlib, sys
from playwright.sync_api import sync_playwright

SNAP = pathlib.Path('/tmp/tab_manager_snap.json')
KEEP_DOMAINS = ('arena.ai', 'accounts.google.com', 'myaccount.google.com')
GRACE_SEC = 0 if '--now' in sys.argv else 900
now = time.time()


def agent_chats():
    urls = set()
    for p in pathlib.Path.home().glob('.local/share/hermes-*-agent*/state.json'):
        try:
            s = json.loads(p.read_text())
            if s.get('chat_url'):
                urls.add(s['chat_url'])
        except Exception:
            pass
    return urls


prev = {}
if SNAP.exists():
    try:
        prev = json.loads(SNAP.read_text())
    except Exception:
        prev = {}

keep = agent_chats()
cur = {}
closed = []
for port in (9226, 9224):
    try:
        with sync_playwright() as pw:
            b = pw.chromium.connect_over_cdp(f'http://127.0.0.1:{port}', timeout=45000)
            ctx = b.contexts[0]
            seen = set()
            kept = 0
            for pg in list(ctx.pages):
                u = (pg.url or '').split('#')[0]
                key = f'{port}|{u}'
                try:
                    if not u or u == 'about:blank:':
                        pg.close(); closed.append('blank'); continue
                    if not u or u == 'about:blank':
                        pg.close(); closed.append('blank'); continue
                    if key in seen:
                        pg.close(); closed.append(u[:55]); continue
                    seen.add(key)
                    if any(d in u for d in KEEP_DOMAINS):
                        cur[key] = prev.get(key, now); kept += 1; continue
                    if any(u.startswith(k) for k in keep if k):
                        cur[key] = prev.get(key, now); kept += 1; continue
                    first = prev.get(key)
                    if first is not None and now - float(first) > GRACE_SEC:
                        pg.close(); closed.append(u[:55]); continue
                    cur[key] = first if first is not None else now
                    kept += 1
                except Exception:
                    pass
            print(f'port {port}: kept {kept}')
    except Exception as e:
        print(f'port {port}: ERR {type(e).__name__}')

SNAP.write_text(json.dumps(cur))
print(f'closed {len(closed)}: {closed[:10]}')
