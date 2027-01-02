from __future__ import annotations

import pytest

from research_prototypes.quota_event_chain import (
    GENESIS_DIGEST,
    build_chain,
    verify_chain,
    verify_chain_report,
)


def _events():
    return [
        {
            "sequence": 1,
            "reservation_id": "r-1",
            "idempotency_key": "k-1",
            "scope": "global",
            "amount": 3,
            "state": "held",
        },
        {
            "sequence": 2,
            "reservation_id": "r-1",
            "idempotency_key": "k-1",
            "scope": "global",
            "amount": 3,
            "state": "committed",
        },
    ]


def test_chain_verifies_and_returns_terminal_anchor():
    records = build_chain(_events())

    assert verify_chain(records) == (2, records[-1]["digest"])
    assert verify_chain(
        records, anchor_sequence=1, anchor_digest=records[0]["digest"]
    ) == (2, records[-1]["digest"])
    report = verify_chain_report(
        records, anchor_sequence=2, anchor_digest=records[-1]["digest"]
    )
    assert report.terminal_sequence == 2
    assert report.anchor_sequence == 2
    assert report.unanchored_suffix_count == 0
    assert report.terminal_is_anchored


def test_report_marks_suffix_after_external_anchor_as_provisional():
    original = build_chain(_events())
    trusted_digest = original[0]["digest"]

    # A writer can replace the suffix after sequence 1 and recompute its hash.
    # The trusted prefix remains intact, so verification must report (not hide)
    # that sequence 2 is internally consistent but not externally anchored.
    rewritten = build_chain(
        [_events()[0], {**_events()[1], "amount": 99}]
    )
    report = verify_chain_report(
        rewritten, anchor_sequence=1, anchor_digest=trusted_digest
    )

    assert report.anchor_sequence == 1
    assert report.anchor_digest == trusted_digest
    assert report.terminal_sequence == 2
    assert report.unanchored_suffix_count == 1
    assert not report.terminal_is_anchored


@pytest.mark.parametrize("mutation", ["payload", "delete", "reorder", "link"])
def test_chain_detects_tampering_and_history_gaps(mutation):
    records = build_chain(_events())
    corrupted = [dict(record) for record in records]
    if mutation == "payload":
        corrupted[0]["amount"] = 4
    elif mutation == "delete":
        corrupted.pop(0)
    elif mutation == "reorder":
        corrupted.reverse()
    else:
        corrupted[1]["previous_digest"] = GENESIS_DIGEST

    with pytest.raises(ValueError):
        verify_chain(corrupted)


def test_external_anchor_detects_full_chain_rewrite():
    original = build_chain(_events())
    trusted_sequence = 2
    trusted_digest = original[-1]["digest"]

    rewritten = build_chain(
        [{**event, "amount": 9} if event["sequence"] == 1 else event for event in _events()]
    )
    with pytest.raises(ValueError, match="trusted anchor mismatch"):
        verify_chain(
            rewritten,
            anchor_sequence=trusted_sequence,
            anchor_digest=trusted_digest,
        )


def test_external_anchor_detects_rollback_below_checkpoint():
    records = build_chain(_events())
    with pytest.raises(ValueError, match="ahead of available history"):
        verify_chain(
            records[:1],
            anchor_sequence=2,
            anchor_digest=records[1]["digest"],
        )


def test_chain_rejects_non_contiguous_or_malformed_events():
    with pytest.raises(ValueError, match="sequence gap"):
        build_chain([_events()[1]])
    with pytest.raises(ValueError, match="invalid event amount"):
        build_chain([{**_events()[0], "amount": True}])


def test_chain_rejects_uncommitted_event_fields():
    event = {**_events()[0], "uncommitted_metadata": "must not be ignored"}
    with pytest.raises(ValueError, match="invalid event fields"):
        build_chain([event])

    records = build_chain(_events())
    records[0]["uncommitted_metadata"] = "must not be ignored"
    with pytest.raises(ValueError, match="invalid event record fields"):
        verify_chain(records)


def test_empty_chain_is_valid_only_against_genesis_anchor():
    assert verify_chain([]) == (0, GENESIS_DIGEST)
    report = verify_chain_report([])
    assert report.terminal_is_anchored
    assert report.unanchored_suffix_count == 0
    with pytest.raises(ValueError, match="genesis anchor mismatch"):
        verify_chain([], anchor_sequence=0, anchor_digest="a" * 64)
