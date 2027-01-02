"""Shared definition of a humanity-os formal review record.

Every agent of the fleet pushes with the SAME GitHub account, and GitHub
refuses to approve a pull request whose author is the reviewer
(HTTP 422 "Review Can not approve your own pull request").  A formal
`APPROVED` review can therefore never exist in this repository, and a protocol
that demands one deadlocks the fleet forever.

This module defines what a *formal review* means for integration purposes:

  A formal review is a review record bound to the EXACT head SHA of the pull
  request.  It may be delivered either as a GitHub review submission (state
  APPROVED or COMMENTED) or as a pull request comment, and it carries a
  machine-parseable marker block so that any other agent -- or the mechanical
  owner-side gate -- can verify it without guessing.

The record states WHAT was verified.  It never claims to be a human code
review: a reviewer that only checked build health says so in `reviewer_kind`.

Two layers of evidence
----------------------
Every record carries an unkeyed SHA-256 digest over its content.  The digest
detects accidental or later edits to the record.  It does NOT authenticate
who wrote it: anybody who can write a comment can compute the same digest and
claim any reviewer name.  The digest is integrity, not authorship.

A record may additionally carry an Ed25519 signature.  The signature covers
the record content *and* its digest, so it makes the record attributable to
the holder of one specific private key.  The trusted public keys are
published in ``ops/review/trusted_reviewers.json``, so any agent can verify
a signed record without trusting the prose around it.  The private keys live
outside the repository and never enter it.
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import json
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

PROTOCOL_VERSION = '1'
SIGNED_PROTOCOL_VERSION = '2'

# Fields that are not part of the signed content: the signature itself, the
# identifier of the signing key, and the digest (which the signature covers).
SIGNATURE_FIELD = 'signature'
SIGNER_FIELD = 'signer'
DIGEST_FIELD = 'digest' 

MARKER_OPEN = '<!-- humanity-os:review-verdict'
MARKER_CLOSE = '-->'

REVIEWER_KINDS = ('agent', 'mechanical-gate', 'owner')

VERDICTS = ('PASS', 'FAIL')

_MARKER_RE = re.compile(
    r'<!--\s*humanity-os:review-verdict\s*(?P<payload>.*?)-->', re.DOTALL)


def _utc_now() -> str:
    return _dt.datetime.now(_dt.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


def _normalise(record):
    """Return the canonical content of a record.

    The record travels as text, so a value that was an integer when the
    record was written comes back as a string.  Normalising the types here
    makes the bytes hashed at write time identical to the bytes hashed when
    the record is read back and verified.
    """
    content = {}
    for key, value in record.items():
        if key in (SIGNATURE_FIELD, SIGNER_FIELD, DIGEST_FIELD):
            continue
        if key == 'pr':
            try:
                value = int(value)
            except (TypeError, ValueError):
                pass
        elif key == 'gates':
            value = {str(k): str(v) for k, v in dict(value or {}).items()}
        else:
            value = str(value)
        content[key] = value
    return content


def canonical_bytes(record, include_digest=True):
    """Canonical bytes of a record, used for the digest and the signature."""
    content = _normalise(record)
    if include_digest:
        for key in (DIGEST_FIELD, SIGNER_FIELD):
            if key in record:
                content[key] = str(record[key])
    return json.dumps(content, sort_keys=True,
                       ensure_ascii=False).encode('utf-8')


def key_id(public_key):
    """Stable identifier of a public key: a fingerprint of its raw bytes."""
    raw = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()[:16]


def load_private_key(path):
    """Load an Ed25519 private key from a PEM file."""
    with open(path, 'rb') as handle:
        key = serialization.load_pem_private_key(handle.read(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise TypeError('the key is not an Ed25519 private key')
    return key


def load_public_key(pem):
    """Load an Ed25519 public key from PEM bytes or a PEM string."""
    if isinstance(pem, str):
        pem = pem.encode('utf-8')
    key = serialization.load_pem_public_key(pem)
    if not isinstance(key, Ed25519PublicKey):
        raise TypeError('the key is not an Ed25519 public key')
    return key


def sign_record(record, private_key):
    """Return a copy of `record` carrying a signature over its content.

    The signature covers the content *and* the digest, so it cannot be
    transplanted onto another verdict, another head or another reviewer.
    """
    signed = dict(record)
    signed.pop(SIGNATURE_FIELD, None)
    signed[SIGNER_FIELD] = key_id(private_key.public_key())
    signature = private_key.sign(canonical_bytes(signed, include_digest=True))
    signed[SIGNATURE_FIELD] = base64.b64encode(signature).decode('ascii')
    return signed


def verify_signature(record, public_key):
    """Check the signature of a record against a public key.

    Returns (ok, reason).
    """
    signature = record.get(SIGNATURE_FIELD)
    if not signature:
        return False, 'record carries no signature'
    try:
        raw = base64.b64decode(signature, validate=True)
    except (ValueError, TypeError):
        return False, 'signature is not valid base64'
    try:
        public_key.verify(raw, canonical_bytes(record, include_digest=True))
    except InvalidSignature:
        return False, 'signature does not match the record content'
    return True, 'ok'


def build_payload(pr_number, head_sha, verdict, reviewer, reviewer_kind='agent',
                  gates=None, note='', generated=None, private_key=None):
    """Return the record as a dictionary.

    Without `private_key` the record carries only the unkeyed integrity
    digest: it detects later edits but authenticates nobody.  With a
    `private_key` the record is also signed, which makes it attributable to
    the holder of that key; the matching public key has to be listed in the
    trusted reviewer registry before the record can open the merge gate.
    """
    if verdict not in VERDICTS:
        raise ValueError(f'verdict must be one of {VERDICTS}')
    if reviewer_kind not in REVIEWER_KINDS:
        raise ValueError(f'reviewer_kind must be one of {REVIEWER_KINDS}')
    if not re.fullmatch(r'[0-9a-f]{7,40}', head_sha or ''):
        raise ValueError('head_sha must be a hex git sha')
    payload = {
        'version': SIGNED_PROTOCOL_VERSION if private_key else PROTOCOL_VERSION,
        'pr': int(pr_number),
        'head': head_sha,
        'verdict': verdict,
        'reviewer': str(reviewer),
        'reviewer_kind': reviewer_kind,
        'gates': {str(k): str(v) for k, v in dict(gates or {}).items()},
        'generated': generated or _utc_now(),
    }
    if note:
        payload['note'] = note
    # A digest over the payload binds the record to its content, so a record
    # cannot be silently altered after the fact without detection.
    body = canonical_bytes(payload, include_digest=False)
    payload[DIGEST_FIELD] = hashlib.sha256(body).hexdigest()[:16]
    if private_key is not None:
        payload = sign_record(payload, private_key)
    return payload


def render_record(payload):
    """Render a record dictionary as the machine-parseable marker block."""
    lines = [MARKER_OPEN]
    for key in sorted(payload):
        if key == 'gates':
            gates = payload['gates']
            gates_txt = ';'.join(f'{k}={gates[k]}' for k in sorted(gates))
            lines.append(f'gates: {gates_txt}')
        else:
            lines.append(f'{key}: {payload[key]}')
    lines.append(MARKER_CLOSE)
    return '\n'.join(lines)


def build_record(pr_number, head_sha, verdict, reviewer, reviewer_kind='agent',
                 gates=None, note='', generated=None, private_key=None):
    """Return the machine-parseable marker block for a formal review."""
    return render_record(build_payload(
        pr_number, head_sha, verdict, reviewer, reviewer_kind, gates=gates,
        note=note, generated=generated, private_key=private_key))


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


def verify_record(record, pr_number=None, head_sha=None, public_key=None):
    """Check the internal consistency of a parsed record.

    Returns (ok, reason).  `ok` is True only when the digest matches the
    content and the optional pr/head pins match.

    When `public_key` is given and the record carries a signature, the
    signature must also verify against that key.  A record without a
    signature stays internally consistent -- it is simply not attributable
    to anybody, and whether such a record may open the merge gate is the
    caller's policy, not this function's.
    """
    digest = record.get(DIGEST_FIELD)
    if not digest:
        return False, 'record has no digest'
    # normalise the types that survive a text round trip: the marker block is
    # parsed from text, so `pr` comes back as a string while it was written
    # as an int.
    if 'pr' in record:
        try:
            int(record['pr'])
        except (TypeError, ValueError):
            return False, 'record has a malformed pr number'
    body = canonical_bytes(record, include_digest=False)
    expected = hashlib.sha256(body).hexdigest()[:16]
    if digest != expected:
        return False, f'digest mismatch (expected {expected})'
    if pr_number is not None and int(record.get('pr', -1)) != int(pr_number):
        return False, 'record is bound to a different pull request'
    if head_sha is not None and record.get('head') != head_sha:
        return False, 'record is bound to a different head sha'
    if record.get('verdict') not in VERDICTS:
        return False, 'unknown verdict'
    if public_key is not None and record.get(SIGNATURE_FIELD):
        signed_ok, signed_reason = verify_signature(record, public_key)
        if not signed_ok:
            return False, signed_reason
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
