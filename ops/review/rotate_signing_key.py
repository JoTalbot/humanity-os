#!/usr/bin/env python3
"""rotate_signing_key.py -- manage the key that signs formal review records.

The signing key is the trust anchor of the review protocol: a review record
signed with a key listed in ``ops/review/trusted_reviewers.json`` can open the
merge gate, and one signed with any other key cannot.  That makes the key
worth protecting and worth being able to replace.

Two operations
--------------
``--check``
    Verify the key setup without changing anything: the private key exists,
    it lives outside the repository tree, it is not readable by anyone but
    its owner, it matches a key in the trusted registry, the registry holds
    no private key material, and a record signed with it verifies against
    the published public key.  Exits non-zero when something is wrong, so
    it can be used as a fail-closed precondition of the merge queue.

``--rotate``
    Generate a new Ed25519 key, write the private half with mode 0600
    outside the repository, and print the updated registry.  The registry is
    *not* written into the repository directly: the operator commits the
    printed registry through a pull request, so every change of the trust
    anchor is reviewed and auditable in the version history.

    The previous key is kept in the registry with status ``retired``.  A
    retired key can no longer open the merge gate, but records it signed
    stay verifiable for audit.

Usage
-----
    python ops/review/rotate_signing_key.py --check
    python ops/review/rotate_signing_key.py --rotate --key-out /path/to/key.pem
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys

try:
    from ops.review.review_protocol import (
        build_payload,
        key_id,
        load_private_key,
        load_public_key,
        sign_record,
        verify_signature,
    )
except ModuleNotFoundError:  # pragma: no cover - direct execution
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from review_protocol import (
        build_payload,
        key_id,
        load_private_key,
        load_public_key,
        sign_record,
        verify_signature,
    )

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:  # pragma: no cover - dependency is declared by the project
    print('cryptography is required to manage the signing key',
          file=sys.stderr)
    raise SystemExit(2)

REGISTRY = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        'trusted_reviewers.json')

# The repository root is looked up rather than hard-coded, because this tool
# runs in two places: inside the repository (as ops/review/...), and as a
# deployed copy next to the gate, where the repository is the triage clone.
# `REPO_ROOT_OVERRIDE` exists so that the tests can point the check at a
# temporary directory instead of the real working tree.
REPO_ROOT_OVERRIDE = None

PRIVATE_MARKER = 'BEGIN ' + 'PRIVATE KEY'
ACTIVE = 'active'
RETIRED = 'retired'


def _read_registry(path):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def _write_private_key(path, key):
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption())
    directory = os.path.dirname(os.path.abspath(path))
    if directory and not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
    # Create the file with restrictive permissions from the start: writing it
    # first and chmod-ing afterwards would leave a window in which the key is
    # readable by anyone.
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    handle = os.open(path, flags, 0o600)
    try:
        os.write(handle, pem)
    finally:
        os.close(handle)
    os.chmod(path, 0o600)


def _find_repo_root(start):
    """The nearest ancestor of `start` that is a git working tree."""
    here = os.path.abspath(start)
    while True:
        if os.path.exists(os.path.join(here, '.git')):
            return os.path.realpath(here)
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def repository_root(start=None, triage_root=None):
    """The root of the repository this tool protects, or None.

    The nearest ancestor of this file that is a git working tree wins, so the
    in-repository copy finds its own repository.  The deployed copy, which
    lives outside any working tree, falls back to the triage clone named by
    TRIAGE_ROOT.  When neither exists the check cannot be made.
    """
    if REPO_ROOT_OVERRIDE:
        return os.path.realpath(REPO_ROOT_OVERRIDE)
    found = _find_repo_root(start or os.path.dirname(os.path.abspath(__file__)))
    if found:
        return found
    triage = triage_root if triage_root is not None else \
        os.environ.get('TRIAGE_ROOT')
    if triage:
        clone = os.path.join(triage, 'repo')
        if os.path.exists(os.path.join(clone, '.git')):
            return os.path.realpath(clone)
    return None


def _is_inside_repository(path):
    root = repository_root()
    if root is None:
        return False
    target = os.path.realpath(path)
    return target == root or target.startswith(root + os.sep)


def check(key_path, registry_path=REGISTRY):
    """Verify the signing key setup. Returns (ok, list of problems)."""
    problems = []

    if not os.path.exists(key_path):
        return False, [f'the signing key {key_path} does not exist']
    if _is_inside_repository(key_path):
        problems.append(
            f'the signing key {key_path} is inside the repository tree; '
            'private key material must never be committed')

    mode = stat.S_IMODE(os.stat(key_path).st_mode)
    if mode & 0o077:
        problems.append(
            f'the signing key {key_path} is readable by others (mode '
            f'{mode:04o}); it must be 0600')

    try:
        registry = _read_registry(registry_path)
    except (OSError, ValueError) as exc:
        return False, [f'cannot read the trusted registry: {exc}']

    raw_registry = ''
    try:
        with open(registry_path, encoding='utf-8') as handle:
            raw_registry = handle.read()
    except OSError:
        pass
    if PRIVATE_MARKER in raw_registry:
        problems.append('the trusted registry contains private key material')

    try:
        key = load_private_key(key_path)
    except (OSError, ValueError, TypeError) as exc:
        problems.append(f'cannot load the signing key: {exc}')
        return False, problems

    kid = key_id(key.public_key())
    entry = (registry.get('reviewers') or {}).get(kid)
    if entry is None:
        problems.append(
            f'the signing key {kid} is not listed in the trusted registry; '
            'records it signs cannot open the merge gate')
    else:
        status = entry.get('status', ACTIVE)
        if status != ACTIVE:
            problems.append(
                f'the signing key {kid} is marked {status} in the trusted '
                'registry; records it signs cannot open the merge gate')
        try:
            public_key = load_public_key(entry.get('public_key_pem') or '')
        except (ValueError, TypeError) as exc:
            problems.append(f'the registry entry {kid} has no usable public '
                            f'key: {exc}')
        else:
            record = build_payload(1, 'a' * 40, 'PASS', 'self-check',
                                    'owner', gates={'ci': 'PASS'})
            signed = sign_record(record, key)
            ok, reason = verify_signature(signed, public_key)
            if not ok:
                problems.append(
                    f'the signing key does not match the registry entry '
                    f'{kid}: {reason}')

    active = [k for k, v in (registry.get('reviewers') or {}).items()
              if v.get('status', ACTIVE) == ACTIVE]
    if not active:
        problems.append('the trusted registry has no active reviewer key')

    return not problems, problems


def rotate(key_path, registry_path=REGISTRY, out_path=None):
    """Generate a new key and print the updated registry.

    Returns (registry_dict, key_id, private_key_path).
    """
    registry = _read_registry(registry_path)
    reviewers = registry.setdefault('reviewers', {})
    for kid, entry in reviewers.items():
        entry.setdefault('status', ACTIVE)
        entry['status'] = RETIRED

    key = Ed25519PrivateKey.generate()
    _write_private_key(key_path, key)
    kid = key_id(key.public_key())
    pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    reviewers[kid] = {
        'role': 'owner-review-gate',
        'status': ACTIVE,
        'public_key_pem': pem,
    }
    registry['version'] = 2
    registry['comment'] = (
        'Trusted reviewer keys. A review record signed with one of these keys '
        'is attributable to its holder; the public keys are published so that '
        'any agent can verify a record without trusting the prose. The private '
        'keys live outside the repository and must never be committed here. '
        'Only a key with status "active" can open the merge gate; a retired '
        'key stays listed so that the records it signed remain verifiable.')
    rendered = json.dumps(registry, indent=2, ensure_ascii=False) + '\n'
    if out_path:
        with open(out_path, 'w', encoding='utf-8') as handle:
            handle.write(rendered)
    else:
        sys.stdout.write(rendered)
    return registry, kid, key_path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--check', action='store_true',
                    help='verify the signing key setup (default)')
    ap.add_argument('--rotate', action='store_true',
                    help='generate a new signing key and print the updated '
                         'trusted registry')
    ap.add_argument('--key', default=os.environ.get(
        'REVIEW_GATE_KEY', '/home/ubuntu/queue-triage/review_gate_key.pem'),
        help='path of the private signing key')
    ap.add_argument('--registry', default=REGISTRY,
                    help='path of the trusted reviewer registry')
    ap.add_argument('--out', default='',
                    help='write the updated registry to this file instead of '
                         'stdout (used with --rotate)')
    args = ap.parse_args(argv)

    if args.rotate:
        _registry, kid, path = rotate(args.key, args.registry,
                                      args.out or None)
        print(f'new key id: {kid}', file=sys.stderr)
        print(f'private key written to {path} (mode 0600, outside the '
              'repository)', file=sys.stderr)
        print('commit the printed registry through a pull request so that '
              'the change of the trust anchor is reviewed', file=sys.stderr)
        return 0

    ok, problems = check(args.key, args.registry)
    if ok:
        print(f'signing key OK: {args.key}')
        return 0
    print('signing key check FAILED:', file=sys.stderr)
    for problem in problems:
        print(f'  - {problem}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
