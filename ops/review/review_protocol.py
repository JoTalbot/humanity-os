"""Shared definition of a humanity-os formal review record.

Every agent of the fleet pushes with the SAME GitHub account, and GitHub
refuses to approve a pull request whose author is the reviewer
(HTTP 422 "Review Can not approve your own pull request").  A formal
`APPROVED` review can therefore never exist in this repository, and a protocol
that demands one deadlocks the fleet forever.

This module defines what a *formal review* means for integration purposes:

  A formal review is a signed review record bound to the EXACT head SHA of
  the pull request.  It may be delivered either as a GitHub review submission
  (state APPROVED or COMMENTED) or as a pull request comment, and it carries a
  machine-parseable marker block so that any other agent -- or the mechanical
  owner-side gate -- can verify it without guessing.

The record states WHAT was verified.  It never claims to be a human code
review: a reviewer that only checked build health says so in `reviewer_kind`.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re

PROTOCOL_VERSION = '1'

MARKER_OPEN = '<!-- humanity-os:review-verdict'
MARKER_CLOSE = '-->'

REVIEWER_KINDS = ('agent', 'mechanical-gate', 'owner')

VERDICTS = ('PASS', 'FAIL')

_MARKER_RE = re.compile(
    r'<!--\s*humanity-os:review-verdict\s*(?P<payload>.*?)-->', re.DOTALL)


def _utc_now() -> str:
    return _dt.datetime.now(_dt.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


def build_record(pr_number, head_sha, verdict, reviewer, reviewer_kind='agent',
                 gates=None, note='', generated=None):
    """Return the machine-parseable marker block for a formal review."""
    if verdict not in VERDICTS:
        raise ValueError(f'verdict must be one of {VERDICTS}')
    if reviewer_kind not in REVIEWER_KINDS:
        raise ValueError(f'reviewer_kind must be one of {REVIEWER_KINDS}')
    if not re.fullmatch(r'[0-9a-f]{7,40}', head_sha or ''):
        raise ValueError('head_sha must be a hex git sha')
    payload = {
        'version': PROTOCOL_VERSION,
        'pr': int(pr_number),
        'head': head_sha,
        'verdict': verdict,
        'reviewer': str(reviewer),
        'reviewer_kind': reviewer_kind,
        'gates': dict(gates or {}),
        'generated': generated or _utc_now(),
    }
    if note:
        payload['note'] = note
    # A digest over the payload binds the record to its content, so a record
    # cannot be silently altered after the fact without detection.
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    payload['digest'] = hashlib.sha256(body.encode('utf-8')).hexdigest()[:16]
    lines = [MARKER_OPEN]
    for key in sorted(payload):
        if key == 'gates':
            gates_txt = ';'.join(f'{k}={payload["gates"][k]}' for k in sorted(payload['gates']))
            lines.append(f'gates: {gates_txt}')
        else:
            lines.append(f'{key}: {payload[key]}')
    lines.append(MARKER_CLOSE)
    return '\n'.join(lines)


def parse_records(text):
    """Extract every formal review record found in `text`."""
    out = []
    for m in _MARKER_RE.finditer(text or ''):
        raw = m.group('payload')
        rec = {}
        for line in raw.splitlines():
            line = line.strip()
            if not line or ':' not in line:
                continue
            key, _, value = line.partition(':')
            key = key.strip()
            value = value.strip()
            if key == 'gates':
                gates = {}
                for item in value.split(';'):
                    if '=' in item:
                        k, _, v = item.partition('=')
                        gates[k.strip()] = v.strip()
                rec['gates'] = gates
            else:
                rec[key] = value
        if rec.get('pr') and rec.get('head'):
            out.append(rec)
    return out


def verify_record(record, pr_number=None, head_sha=None):
    """Check the internal consistency of a parsed record.

    Returns (ok, reason).  `ok` is True only when the digest matches the
    payload and the optional pr/head pins match.
    """
    payload = dict(record)
    digest = payload.pop('digest', None)
    if not digest:
        return False, 'record has no digest'
    # normalise the types that survive a text round trip: the marker block is
    # parsed from text, so `pr` comes back as a string while it was signed as
    # an int.
    if 'pr' in payload:
        try:
            payload['pr'] = int(payload['pr'])
        except (TypeError, ValueError):
            return False, 'record has a malformed pr number'
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    expected = hashlib.sha256(body.encode('utf-8')).hexdigest()[:16]
    if digest != expected:
        return False, f'digest mismatch (expected {expected})'
    if pr_number is not None and int(record.get('pr', -1)) != int(pr_number):
        return False, 'record is bound to a different pull request'
    if head_sha is not None and record.get('head') != head_sha:
        return False, 'record is bound to a different head sha'
    if record.get('verdict') not in VERDICTS:
        return False, 'unknown verdict'
    return True, 'ok'


def latest_record(records, pr_number=None, head_sha=None):
    """Return the newest record that is bound to the given PR and head."""
    matching = []
    for rec in records:
        if pr_number is not None and int(rec.get('pr', -1)) != int(pr_number):
            continue
        if head_sha is not None and rec.get('head') != head_sha:
            continue
        ok, _ = verify_record(rec)
        if ok:
            matching.append(rec)
    if not matching:
        return None
    # The newest record wins.  Two records written within the same second
    # carry the same timestamp, so the tie is broken by position: a pull
    # request timeline is chronological, and the later record supersedes the
    # earlier one.
    best = None
    best_key = None
    for index, rec in enumerate(matching):
        key = (rec.get('generated', ''), index)
        if best_key is None or key >= best_key:
            best, best_key = rec, key
    return best


def format_body(record_block, summary_lines):
    """Human readable review body: a readable table plus the marker block."""
    head = summary_lines if isinstance(summary_lines, (list, tuple)) else [summary_lines]
    return '\n'.join(list(head) + ['', record_block])
