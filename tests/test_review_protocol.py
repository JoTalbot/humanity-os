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
