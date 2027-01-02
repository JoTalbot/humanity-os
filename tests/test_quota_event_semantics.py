from __future__ import annotations

import pytest

from research_prototypes.quota_event_semantics import audit_quota_event_semantics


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
        {
            "sequence": 3,
            "reservation_id": "r-1",
            "idempotency_key": "k-1",
            "scope": "global",
            "amount": 3,
            "state": "release_pending",
        },
        {
            "sequence": 4,
            "reservation_id": "r-1",
            "idempotency_key": "k-1",
            "scope": "global",
            "amount": 3,
            "state": "released",
        },
    ]


def test_audit_accepts_complete_reservation_lifecycle():
    report = audit_quota_event_semantics(_events())

    assert report.event_count == 4
    assert report.reservation_count == 1
    assert report.final_states == (("r-1", "released"),)


@pytest.mark.parametrize(
    ("first_state", "second_state"),
    [
        ("committed", "release_pending"),
        ("held", "released"),
        ("held", "held"),
        ("released", "committed"),
    ],
)
def test_audit_rejects_invalid_state_transitions(first_state, second_state):
    events = _events()[:2]
    events[0]["state"] = first_state
    events[1]["state"] = second_state

    with pytest.raises(ValueError, match="state"):
        audit_quota_event_semantics(events)


def test_audit_rejects_mutated_reservation_identity():
    events = _events()[:2]
    events[1]["amount"] = 4

    with pytest.raises(ValueError, match="identity fields"):
        audit_quota_event_semantics(events)


def test_audit_rejects_idempotency_key_reuse_across_reservations():
    events = [
        _events()[0],
        {
            **_events()[0],
            "sequence": 2,
            "reservation_id": "r-2",
        },
    ]

    with pytest.raises(ValueError, match="idempotency key reused"):
        audit_quota_event_semantics(events)


@pytest.mark.parametrize("sequence", [True, 0, 3])
def test_audit_rejects_noncontiguous_or_boolean_sequence(sequence):
    event = _events()[0]
    event["sequence"] = sequence

    with pytest.raises(ValueError, match="sequence gap"):
        audit_quota_event_semantics([event])


def test_audit_requires_first_observed_event_to_be_held():
    event = _events()[1]
    event["sequence"] = 1

    with pytest.raises(ValueError, match="begin in held"):
        audit_quota_event_semantics([event])


def test_audit_rejects_events_after_release():
    events = _events() + [
        {
            **_events()[-1],
            "sequence": 5,
            "state": "held",
        }
    ]

    with pytest.raises(ValueError, match="state transition"):
        audit_quota_event_semantics(events)


def test_audit_accepts_multiple_independent_reservations():
    events = [
        _events()[0],
        {
            **_events()[0],
            "sequence": 2,
            "reservation_id": "r-2",
            "idempotency_key": "k-2",
            "amount": 7,
        },
    ]

    report = audit_quota_event_semantics(events)

    assert report.event_count == 2
    assert report.reservation_count == 2
    assert report.final_states == (("r-1", "held"), ("r-2", "held"))


def test_audit_rejects_unknown_fields():
    event = {**_events()[0], "unhashed_metadata": "ignored?"}

    with pytest.raises(ValueError, match="semantic event fields"):
        audit_quota_event_semantics([event])


@pytest.mark.parametrize("state", [None, True, [], {}])
def test_audit_rejects_non_string_state_values(state):
    event = _events()[0]
    event["state"] = state

    with pytest.raises(ValueError, match="semantic event state"):
        audit_quota_event_semantics([event])
