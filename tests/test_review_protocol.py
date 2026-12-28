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

import pytest

from ops.review.review_protocol import build_record, latest_record, parse_records, verify_record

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
