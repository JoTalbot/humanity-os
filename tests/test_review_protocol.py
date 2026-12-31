"""Tests for the formal review protocol (``ops/review/review_protocol.py``).

The protocol defines what a formal review is for integration purposes and how
a review record is bound to the exact head SHA of a pull request.  These tests
pin the properties the merge gate relies on:

* a record round-trips through its text form,
* a record verifies only for the PR and the head SHA it was signed for,
* any edit of a signed field invalidates the digest,
* records for other heads are never returned as a match.
"""
from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from ops.review.review_protocol import (
    build_payload,
    build_record,
    key_id,
    latest_record,
    load_private_key,
    parse_records,
    sign_record,
    verify_record,
    verify_signature,
)

SHA = 'a7cf3f8ca2d035dbfcb515e9275b831beaf36f05'
OTHER_SHA = 'b' * 40


def _record(pr=2792, head=SHA, verdict='PASS', reviewer='agent-4',
            kind='agent', gates=None, generated=None):
    return build_record(pr, head, verdict, reviewer, kind,
                        gates=gates or {'ci': 'PASS'},
                        generated=generated)


def test_record_round_trips_through_text():
    block = _record()
    records = parse_records(block)
    assert len(records) == 1
    assert records[0]['pr'] == '2792'
    assert records[0]['head'] == SHA
    assert records[0]['verdict'] == 'PASS'
    assert records[0]['reviewer'] == 'agent-4'
    assert records[0]['reviewer_kind'] == 'agent'
    assert records[0]['gates'] == {'ci': 'PASS'}


def test_record_verifies_for_its_own_pr_and_head():
    records = parse_records(_record())
    ok, reason = verify_record(records[0], pr_number=2792, head_sha=SHA)
    assert ok, reason


def test_record_does_not_verify_for_another_head():
    records = parse_records(_record())
    ok, _ = verify_record(records[0], pr_number=2792, head_sha=OTHER_SHA)
    assert not ok


def test_record_does_not_verify_for_another_pr():
    records = parse_records(_record())
    ok, _ = verify_record(records[0], pr_number=2791, head_sha=SHA)
    assert not ok


def test_tampered_verdict_is_detected():
    records = parse_records(_record())
    tampered = dict(records[0], verdict='FAIL')
    ok, _ = verify_record(tampered, pr_number=2792, head_sha=SHA)
    assert not ok


def test_tampered_reviewer_is_detected():
    records = parse_records(_record())
    tampered = dict(records[0], reviewer='someone-else')
    ok, _ = verify_record(tampered, pr_number=2792, head_sha=SHA)
    assert not ok


def test_broken_digest_is_detected():
    records = parse_records(_record())
    broken = dict(records[0], digest='0' * 16)
    ok, _ = verify_record(broken, pr_number=2792, head_sha=SHA)
    assert not ok


def test_text_without_marker_yields_no_records():
    assert parse_records('just an ordinary comment') == []
    assert parse_records('') == []


def test_latest_record_is_bound_to_the_requested_head():
    records = parse_records(_record())
    assert latest_record(records, 2792, SHA) is not None
    assert latest_record(records, 2792, OTHER_SHA) is None


def test_latest_record_picks_the_newest_of_several():
    older = _record(verdict='FAIL', generated='2020-01-01T00:00:00Z')
    newer = _record(verdict='PASS', generated='2026-12-28T03:20:41Z')
    records = parse_records(older + '\n' + newer)
    found = latest_record(records, 2792, SHA)
    assert found is not None
    assert found['verdict'] == 'PASS'


def test_record_is_deterministic():
    first = _record(generated='2026-12-28T03:20:41Z')
    second = _record(generated='2026-12-28T03:20:41Z')
    assert first == second


def test_invalid_inputs_are_rejected():
    with pytest.raises(ValueError):
        build_record(1, 'not-a-sha', 'PASS', 'agent-4', 'agent')
    with pytest.raises(ValueError):
        build_record(1, SHA, 'MAYBE', 'agent-4', 'agent')
    with pytest.raises(ValueError):
        build_record(1, SHA, 'PASS', 'agent-4', 'robot')


def test_cli_helper_prints_a_verifiable_record(capsys):
    """The agent-facing entry point must emit a record that verifies."""
    from ops.review.make_record import main

    assert main(['--pr', '2792', '--head', SHA, '--verdict', 'PASS',
                 '--reviewer', 'agent-4', '--gates', 'ci=PASS,lint=PASS']) == 0
    out = capsys.readouterr().out
    records = parse_records(out)
    assert len(records) == 1
    ok, reason = verify_record(records[0], pr_number=2792, head_sha=SHA)
    assert ok, reason
    assert records[0]['gates'] == {'ci': 'PASS', 'lint': 'PASS'}


def test_cli_helper_rejects_a_malformed_gate():
    from ops.review.make_record import main

    with pytest.raises(SystemExit):
        main(['--pr', '1', '--head', SHA, '--verdict', 'PASS',
              '--reviewer', 'agent-4', '--gates', 'ci'])


def test_formal_review_requires_authenticated_non_author_approval(monkeypatch):
    """A self-authored marker/comment is never an independent approval."""
    from ops.review import review_gate

    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}
    reviews = [{
        'state': 'APPROVED', 'commit_id': SHA,
        'user': {'login': 'independent-reviewer'},
        'submitted_at': '2026-12-28T04:00:00Z',
    }]
    monkeypatch.setattr(review_gate, 'gh_json', lambda path: reviews)
    status, detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'PASS', detail
    assert 'independent-reviewer' in detail


def test_formal_review_rejects_comment_marker_even_if_it_claims_pass(monkeypatch):
    from ops.review import review_gate

    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}
    reviews = [{
        'state': 'COMMENTED', 'commit_id': SHA,
        'user': {'login': 'pr-author'},
        'body': _record(verdict='PASS'),
        'submitted_at': '2026-12-28T04:00:00Z',
    }]
    monkeypatch.setattr(review_gate, 'gh_json', lambda path: reviews)
    status, detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL'
    assert 'no non-author GitHub APPROVED' in detail


def test_formal_review_rejects_author_and_stale_head_approvals(monkeypatch):
    from ops.review import review_gate

    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}
    reviews = [
        {'state': 'APPROVED', 'commit_id': SHA,
         'user': {'login': 'pr-author'}, 'submitted_at': '2026-12-28T04:00:00Z'},
        {'state': 'APPROVED', 'commit_id': OTHER_SHA,
         'user': {'login': 'independent-reviewer'},
         'submitted_at': '2026-12-28T04:01:00Z'},
    ]
    monkeypatch.setattr(review_gate, 'gh_json', lambda path: reviews)
    status, detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL', detail


def test_latest_non_approval_supersedes_same_reviewers_approval(monkeypatch):
    from ops.review import review_gate

    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}
    reviews = [
        {'state': 'APPROVED', 'commit_id': SHA,
         'user': {'login': 'independent-reviewer'},
         'submitted_at': '2026-12-28T04:00:00Z'},
        {'state': 'CHANGES_REQUESTED', 'commit_id': SHA,
         'user': {'login': 'independent-reviewer'},
         'submitted_at': '2026-12-28T04:01:00Z'},
    ]
    monkeypatch.setattr(review_gate, 'gh_json', lambda path: reviews)
    status, detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL', detail


def test_existing_records_uses_github_timeline_order_for_equal_seconds(monkeypatch):
    from ops.review import review_gate

    generated = '2026-12-28T04:00:00Z'
    earlier_comment = _record(verdict='FAIL', generated=generated)
    later_review = _record(verdict='PASS', generated=generated)

    def fake_gh_json(path):
        if '/reviews?' in path:
            return [{'id': 20, 'submitted_at': '2026-12-28T04:00:02Z',
                     'body': later_review}]
        return [{'id': 19, 'created_at': '2026-12-28T04:00:01Z',
                 'body': earlier_comment}]

    monkeypatch.setattr(review_gate, 'gh_json', fake_gh_json)
    records = review_gate.existing_records(2792, SHA)
    assert latest_record(records, 2792, SHA)['verdict'] == 'PASS'


def test_ruff_parser_fails_closed_on_execution_and_json_errors():
    from ops.review.review_gate import parse_ruff_findings

    assert parse_ruff_findings('', 2, '/tmp/work') is None
    assert parse_ruff_findings('not-json', 0, '/tmp/work') is None
    assert parse_ruff_findings('{}', 0, '/tmp/work') is None
    assert parse_ruff_findings('[]', 1, '/tmp/work') is None
    assert parse_ruff_findings('[{}]', 0, '/tmp/work') is None


def test_ruff_parser_accepts_findings_and_normalizes_relative_paths():
    import json

    from ops.review.review_gate import parse_ruff_findings

    relative = [{'filename': 'pkg/a.py', 'code': 'F401',
                 'message': 'unused import'}]
    absolute = [{'filename': '/tmp/work/pkg/a.py', 'code': 'F401',
                 'message': 'unused import'}]
    expected = {('pkg/a.py', 'F401', 'unused import')}
    assert parse_ruff_findings(json.dumps(relative), 1, '/tmp/work') == expected
    assert parse_ruff_findings(json.dumps(absolute), 1, '/tmp/work') == expected


def test_lint_gate_scans_the_whole_repository_and_compares_full_paths():
    """The lint gate must match the CI workflow (`ruff check .`).

    Scanning only src/ and tests/ would miss findings in benchmarks/, and
    comparing by basename would confuse two files that share a name.
    """
    import inspect

    from ops.review import review_gate

    source = inspect.getsource(review_gate.gate_lint)
    assert "'--output-format=json', '.'" in source, 'lint gate must scan the whole repo'
    assert 'os.path.relpath' in source, 'findings must be compared by full path'
    assert 'os.path.basename' not in source, 'basename matching is not allowed'


# --------------------------------------------------------------- signatures

def _key():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    return Ed25519PrivateKey.generate()


def _signed(key, pr=2792, head=SHA, verdict='PASS', gates=None):
    rec = build_payload(pr, head, verdict, 'owner-review-gate',
                        'mechanical-gate', gates=gates or {'ci': 'PASS'})
    return sign_record(rec, key)


def test_signature_verifies_under_the_matching_key():
    key = _key()
    signed = _signed(key)
    ok, reason = verify_signature(signed, key.public_key())
    assert ok, reason
    assert signed['signer'] == key_id(key.public_key())


def test_signature_is_bound_to_the_record_content():
    """A signature must not survive an edit of the verdict."""
    key = _key()
    signed = _signed(key)
    tampered = dict(signed)
    tampered['verdict'] = 'FAIL'
    ok, _ = verify_signature(tampered, key.public_key())
    assert not ok


def test_signature_is_bound_to_the_digest():
    key = _key()
    signed = _signed(key)
    tampered = dict(signed)
    tampered['digest'] = '0' * 16
    ok, _ = verify_signature(tampered, key.public_key())
    assert not ok


def test_signature_is_bound_to_the_head():
    key = _key()
    signed = _signed(key)
    tampered = dict(signed)
    tampered['head'] = OTHER_SHA
    ok, _ = verify_signature(tampered, key.public_key())
    assert not ok


def test_signature_does_not_verify_under_another_key():
    key = _key()
    signed = _signed(key)
    ok, _ = verify_signature(signed, _key().public_key())
    assert not ok


def test_unsigned_record_carries_no_signer():
    rec = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                       'mechanical-gate')
    assert 'signer' not in rec
    assert 'signature' not in rec


def test_signed_record_survives_the_text_round_trip():
    key = _key()
    block = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', gates={'ci': 'PASS'},
                         private_key=key)
    rec = parse_records(block)[0]
    ok, reason = verify_signature(rec, key.public_key())
    assert ok, reason
    assert rec['signer'] == key_id(key.public_key())
    assert rec['verdict'] == 'PASS'


def test_signed_record_verifies_as_a_whole():
    key = _key()
    block = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', private_key=key)
    rec = parse_records(block)[0]
    ok, reason = verify_record(rec, pr_number=2792, head_sha=SHA,
                               public_key=key.public_key())
    assert ok, reason


def test_a_signed_record_reports_a_broken_signature():
    key = _key()
    block = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', private_key=key)
    rec = parse_records(block)[0]
    rec['signature'] = 'AAAA'
    ok, reason = verify_record(rec, pr_number=2792, head_sha=SHA,
                               public_key=key.public_key())
    assert not ok
    assert 'signature' in reason


# ------------------------------------------------------- gate: signed records

def _registry_file(tmp_path, key, name='trusted_reviewers.json'):
    """Write a real trusted reviewer registry and return its path.

    The tests use the production loader rather than a stub, so the registry
    format itself is covered too.
    """
    import json

    from cryptography.hazmat.primitives import serialization
    pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    data = {'version': 1, 'reviewers': {
        key_id(key.public_key()): {'public_key_pem': pem}}}
    path = tmp_path / name
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')
    return str(path)


def test_gate_accepts_a_signed_record_from_a_trusted_key(monkeypatch,
                                                          tmp_path):
    from ops.review import review_gate

    key = _key()
    block = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', gates={'ci': 'PASS'},
                         private_key=key)
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    monkeypatch.setattr(review_gate, 'gh_json', lambda path: [])
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        _registry_file(tmp_path, key))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: parse_records(block))

    status, detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'PASS', detail
    assert 'signed review PASS' in detail


def test_gate_rejects_an_unsigned_record_that_claims_pass(monkeypatch,
                                                           tmp_path):
    """A marker without a signature is evidence, never an approval."""
    from ops.review import review_gate

    key = _key()
    block = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', gates={'ci': 'PASS'})
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    monkeypatch.setattr(review_gate, 'gh_json', lambda path: [])
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        _registry_file(tmp_path, key))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: parse_records(block))

    status, detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL'
    assert 'no non-author GitHub APPROVED' in detail


def test_gate_rejects_a_record_signed_with_an_untrusted_key(monkeypatch,
                                                            tmp_path):
    from ops.review import review_gate

    key = _key()
    other = _key()
    block = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', private_key=key)
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    monkeypatch.setattr(review_gate, 'gh_json', lambda path: [])
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        _registry_file(tmp_path, other))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: parse_records(block))

    status, _detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL'


def test_gate_rejects_a_tampered_signed_record(monkeypatch, tmp_path):
    from ops.review import review_gate

    key = _key()
    block = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', private_key=key)
    rec = parse_records(block)[0]
    rec['verdict'] = 'FAIL'
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    monkeypatch.setattr(review_gate, 'gh_json', lambda path: [])
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        _registry_file(tmp_path, key))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: [rec])

    status, _detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL'


def test_gate_rejects_a_signed_fail_record(monkeypatch, tmp_path):
    """A signed FAIL must not open the gate."""
    from ops.review import review_gate

    key = _key()
    block = build_record(2792, SHA, 'FAIL', 'owner-review-gate',
                         'mechanical-gate', private_key=key)
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    monkeypatch.setattr(review_gate, 'gh_json', lambda path: [])
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        _registry_file(tmp_path, key))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: parse_records(block))

    status, detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL'
    assert 'FAIL' in detail


def test_a_later_signed_fail_supersedes_an_earlier_signed_pass(monkeypatch,
                                                               tmp_path):
    from ops.review import review_gate

    key = _key()
    earlier = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                           'mechanical-gate',
                           generated='2026-12-28T04:00:00Z',
                           private_key=key)
    later = build_record(2792, SHA, 'FAIL', 'owner-review-gate',
                         'mechanical-gate',
                         generated='2026-12-28T05:00:00Z',
                         private_key=key)
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    monkeypatch.setattr(review_gate, 'gh_json', lambda path: [])
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        _registry_file(tmp_path, key))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: (parse_records(earlier)
                                               + parse_records(later)))

    status, detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL'
    assert 'FAIL' in detail


def test_a_signed_record_for_another_head_does_not_open_the_gate(monkeypatch,
                                                                 tmp_path):
    from ops.review import review_gate

    key = _key()
    block = build_record(2792, OTHER_SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', private_key=key)
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    monkeypatch.setattr(review_gate, 'gh_json', lambda path: [])
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        _registry_file(tmp_path, key))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: parse_records(block))

    status, _detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL'


def test_github_approval_still_wins_over_a_signed_record(monkeypatch,
                                                          tmp_path):
    """The strongest form keeps priority: a real GitHub APPROVED review."""
    from ops.review import review_gate

    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}
    reviews = [{
        'state': 'APPROVED', 'commit_id': SHA,
        'user': {'login': 'independent-reviewer'},
        'submitted_at': '2026-12-28T04:00:00Z',
    }]
    monkeypatch.setattr(review_gate, 'gh_json', lambda path: reviews)
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        str(tmp_path / 'missing-registry.json'))
    monkeypatch.setattr(review_gate, 'existing_records', lambda n, h: [])

    status, detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'PASS', detail
    assert 'independent-reviewer' in detail


def test_trusted_reviewer_registry_is_versioned_in_the_repository():
    """The registry of accepted signers must be auditable, not a local file."""
    import json

    path = Path(__file__).resolve().parents[1] / 'ops' / 'review' / \
        'trusted_reviewers.json'
    assert path.is_file(), 'the trusted reviewer registry must be committed'
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['reviewers'], 'the registry must list at least one key'
    private_marker = 'BEGIN ' + 'PRIVATE KEY'
    for entry in data['reviewers'].values():
        assert 'BEGIN PUBLIC KEY' in entry['public_key_pem']
        assert private_marker not in entry['public_key_pem']


def test_the_private_key_is_not_committed():
    """No private key material may ever enter the repository."""

    root = Path(__file__).resolve().parents[1]
    marker = 'BEGIN ' + 'PRIVATE KEY'
    for path in list(root.rglob('*.pem')) + list(root.rglob('*.key')):
        text = path.read_text(encoding='utf-8', errors='ignore')
        assert marker not in text, f'private key committed: {path}'
    for path in root.rglob('trusted_reviewers.json'):
        text = path.read_text(encoding='utf-8', errors='ignore')
        assert marker not in text


def test_a_dry_run_does_not_report_an_unsigned_record_as_passing(monkeypatch,
                                                                 tmp_path,
                                                                 capsys):
    """The dry-run report must use the same checks as the real run.

    Reporting a PASS for a record that the real gate would reject would be
    a false statement about the state of the queue.
    """
    from ops.review import review_gate

    key = _key()
    unsigned = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                            'mechanical-gate')
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    def fake_gh_json(path):
        if path.startswith('repos/JoTalbot/humanity-os/pulls/2792/reviews'):
            return []
        return pr

    monkeypatch.setattr(review_gate, 'gh_json', fake_gh_json)
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        _registry_file(tmp_path, key))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: parse_records(unsigned))
    monkeypatch.setattr(review_gate, 'evaluate',
                        lambda p, mb, dl, require_review: (
                            {'exact-head CI': ('PASS', '')}, 'PASS'))
    monkeypatch.setattr(review_gate, 'submit_review',
                        lambda *a, **k: ('dry-run', ''))
    monkeypatch.setattr(sys, 'argv',
                        ['review_gate.py', '2792', '--dry-run', '--require-review'])

    review_gate.main()
    out = capsys.readouterr().out
    assert 'formal review FAIL' in out, out
    assert 'formal review PASS' not in out, out


def test_a_dry_run_reports_a_signed_record_as_passing(monkeypatch, tmp_path,
                                                       capsys):
    from ops.review import review_gate

    key = _key()
    signed = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                          'mechanical-gate', private_key=key)
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    def fake_gh_json(path):
        if path.startswith('repos/JoTalbot/humanity-os/pulls/2792/reviews'):
            return []
        return pr

    monkeypatch.setattr(review_gate, 'gh_json', fake_gh_json)
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS',
                        _registry_file(tmp_path, key))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: parse_records(signed))
    monkeypatch.setattr(review_gate, 'evaluate',
                        lambda p, mb, dl, require_review: (
                            {'exact-head CI': ('PASS', '')}, 'PASS'))
    monkeypatch.setattr(review_gate, 'submit_review',
                        lambda *a, **k: ('dry-run', ''))
    monkeypatch.setattr(sys, 'argv',
                        ['review_gate.py', '2792', '--dry-run', '--require-review'])

    review_gate.main()
    out = capsys.readouterr().out
    assert 'formal review PASS' in out, out


@pytest.mark.parametrize(
    ('pr', 'expected'),
    [
        ({'mergeable': True}, 'PASS'),
        ({'mergeable': False}, 'FAIL'),
        ({'mergeable': None}, 'PENDING'),
        ({'mergeable': 'MERGEABLE'}, 'PASS'),
        ({'mergeable': 'CONFLICTING'}, 'FAIL'),
        ({'mergeable': True, 'mergeStateStatus': 'DIRTY'}, 'FAIL'),
        ({'mergeable': True, 'mergeStateStatus': 'BLOCKED'}, 'FAIL'),
        ({'mergeable': True, 'mergeStateStatus': 'UNKNOWN'}, 'PENDING'),
        ({'mergeable': 'unexpected'}, 'PENDING'),
    ],
)
def test_mergeability_gate_handles_rest_booleans_and_fails_closed(pr, expected):
    from ops.review.review_gate import gate_mergeable

    status, _detail = gate_mergeable(pr)
    assert status == expected


# ------------------------------------------------- key rotation and hygiene

def _registry_entry(key, status='active'):
    from cryptography.hazmat.primitives import serialization
    pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return {'role': 'owner-review-gate', 'status': status,
            'public_key_pem': pem}


def test_a_retired_key_can_no_longer_open_the_gate(monkeypatch, tmp_path):
    """Rotating the key must immediately drop the old key's authority."""
    from ops.review import review_gate

    key = _key()
    block = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', private_key=key)
    pr = {'number': 2792, 'head': {'sha': SHA},
          'user': {'login': 'pr-author'}}

    registry = tmp_path / 'trusted_reviewers.json'
    registry.write_text(json.dumps({'version': 2, 'reviewers': {
        key_id(key.public_key()): _registry_entry(key, 'retired')}}),
        encoding='utf-8')

    monkeypatch.setattr(review_gate, 'gh_json', lambda path: [])
    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS', str(registry))
    monkeypatch.setattr(review_gate, 'existing_records',
                        lambda number, head: parse_records(block))

    status, _detail = review_gate.gate_formal_review(pr, SHA, attempts=1)
    assert status == 'FAIL'


def test_a_retired_key_stays_verifiable_for_audit(monkeypatch, tmp_path):
    """The audit trail must survive a rotation."""
    from ops.review import review_gate

    key = _key()
    block = build_record(2792, SHA, 'PASS', 'owner-review-gate',
                         'mechanical-gate', private_key=key)

    registry = tmp_path / 'trusted_reviewers.json'
    registry.write_text(json.dumps({'version': 2, 'reviewers': {
        key_id(key.public_key()): _registry_entry(key, 'retired')}}),
        encoding='utf-8')

    monkeypatch.setattr(review_gate, 'TRUSTED_REVIEWERS', str(registry))
    known = review_gate.known_reviewers()
    assert key_id(key.public_key()) in known
    rec = parse_records(block)[0]
    ok, reason = verify_signature(rec, known[key_id(key.public_key())])
    assert ok, reason


def test_the_registry_shipped_in_the_repository_has_an_active_key():
    import json

    path = Path(__file__).resolve().parents[1] / 'ops' / 'review' / \
        'trusted_reviewers.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    active = [k for k, v in data['reviewers'].items()
              if v.get('status', 'active') == 'active']
    assert active, 'the registry must contain at least one active key'


def test_the_key_check_accepts_a_correct_setup(tmp_path):
    from ops.review import rotate_signing_key as rsk

    key = _key()
    key_path = tmp_path / 'key.pem'
    rsk._write_private_key(str(key_path), key)
    registry = tmp_path / 'trusted_reviewers.json'
    registry.write_text(json.dumps({'version': 2, 'reviewers': {
        key_id(key.public_key()): _registry_entry(key)}}), encoding='utf-8')

    ok, problems = rsk.check(str(key_path), str(registry))
    assert ok, problems


def test_the_key_check_rejects_a_world_readable_key(tmp_path):
    from ops.review import rotate_signing_key as rsk

    key = _key()
    key_path = tmp_path / 'key.pem'
    rsk._write_private_key(str(key_path), key)
    os.chmod(key_path, 0o644)
    registry = tmp_path / 'trusted_reviewers.json'
    registry.write_text(json.dumps({'version': 2, 'reviewers': {
        key_id(key.public_key()): _registry_entry(key)}}), encoding='utf-8')

    ok, problems = rsk.check(str(key_path), str(registry))
    assert not ok
    assert any('readable by others' in p for p in problems)


def test_the_key_check_rejects_a_key_outside_the_registry(tmp_path):
    from ops.review import rotate_signing_key as rsk

    key = _key()
    key_path = tmp_path / 'key.pem'
    rsk._write_private_key(str(key_path), key)
    registry = tmp_path / 'trusted_reviewers.json'
    registry.write_text(json.dumps({'version': 2, 'reviewers': {}}),
                        encoding='utf-8')

    ok, problems = rsk.check(str(key_path), str(registry))
    assert not ok
    assert any('not listed in the trusted registry' in p for p in problems)


def test_the_key_check_rejects_private_material_in_the_registry(tmp_path):
    from ops.review import rotate_signing_key as rsk

    key = _key()
    key_path = tmp_path / 'key.pem'
    rsk._write_private_key(str(key_path), key)
    registry = tmp_path / 'trusted_reviewers.json'
    entry = _registry_entry(key)
    entry['public_key_pem'] = entry['public_key_pem'] + '\n' + (
        '-----BEGIN ' + 'PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----')
    registry.write_text(json.dumps({'version': 2, 'reviewers': {
        key_id(key.public_key()): entry}}), encoding='utf-8')

    ok, problems = rsk.check(str(key_path), str(registry))
    assert not ok
    assert any('private key material' in p for p in problems)


def test_the_key_check_rejects_a_key_inside_the_repository(tmp_path,
                                                          monkeypatch):
    from ops.review import rotate_signing_key as rsk

    # The repository root is redirected to a temporary directory, so the test
    # never writes key material into the real working tree.
    fake_repo = tmp_path / 'repo'
    (fake_repo / '.git').mkdir(parents=True)
    monkeypatch.setattr(rsk, 'REPO_ROOT_OVERRIDE', str(fake_repo))

    inside = fake_repo / 'key-inside-repo.pem'
    key = _key()
    rsk._write_private_key(str(inside), key)
    registry = tmp_path / 'trusted_reviewers.json'
    registry.write_text(json.dumps({'version': 2, 'reviewers': {
        key_id(key.public_key()): _registry_entry(key)}}), encoding='utf-8')

    ok, problems = rsk.check(str(inside), str(registry))
    assert not ok
    assert any('inside the repository' in p for p in problems)


def test_the_repository_root_is_found_in_the_deployed_layout(tmp_path,
                                                            monkeypatch):
    """The deployed copy protects the triage clone, not its own directory."""
    from ops.review import rotate_signing_key as rsk

    deployed = tmp_path / 'deployed'
    deployed.mkdir()
    clone = tmp_path / 'repo'
    (clone / '.git').mkdir(parents=True)
    monkeypatch.setattr(rsk, 'REPO_ROOT_OVERRIDE', None)

    root = rsk.repository_root(start=str(deployed), triage_root=str(tmp_path))
    assert root == os.path.realpath(clone)


def test_the_repository_root_is_unknown_without_a_working_tree(tmp_path,
                                                               monkeypatch):
    """Without a repository the check cannot be made, and must not guess."""
    from ops.review import rotate_signing_key as rsk

    deployed = tmp_path / 'deployed'
    deployed.mkdir()
    monkeypatch.setattr(rsk, 'REPO_ROOT_OVERRIDE', None)
    assert rsk.repository_root(start=str(deployed),
                               triage_root=str(tmp_path / 'absent')) is None


def test_rotation_retires_the_old_key_and_activates_the_new_one(tmp_path):
    from ops.review import rotate_signing_key as rsk

    old = _key()
    key_path = tmp_path / 'rotated.pem'
    rsk._write_private_key(str(key_path), old)
    registry_path = tmp_path / 'trusted_reviewers.json'
    registry_path.write_text(json.dumps({'version': 2, 'reviewers': {
        key_id(old.public_key()): _registry_entry(old, 'active')}}),
        encoding='utf-8')

    out_path = tmp_path / 'registry.json'
    registry, kid, path = rsk.rotate(str(key_path), str(registry_path),
                                      str(out_path))

    assert path == str(key_path)
    assert kid != key_id(old.public_key())
    entries = registry['reviewers']
    assert entries[key_id(old.public_key())]['status'] == 'retired'
    assert entries[kid]['status'] == 'active'

    written = json.loads(out_path.read_text(encoding='utf-8'))
    assert written['reviewers'][kid]['status'] == 'active'

    mode = stat.S_IMODE(os.stat(key_path).st_mode)
    assert mode == 0o600, f'the rotated key must be 0600, got {mode:04o}'

    # the new key really is the one written to disk
    loaded = load_private_key(key_path)
    assert key_id(loaded.public_key()) == kid


def test_rotation_writes_the_private_key_with_restrictive_permissions(tmp_path):
    from ops.review import rotate_signing_key as rsk

    key_path = tmp_path / 'fresh.pem'
    rsk._write_private_key(str(key_path), _key())
    mode = stat.S_IMODE(os.stat(key_path).st_mode)
    assert mode == 0o600
