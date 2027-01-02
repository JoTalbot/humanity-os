from __future__ import annotations

import pytest

from research_prototypes.quota_authority_event_replay import (
    SQLiteEventAuthority,
    SQLiteEventProjection,
)


def _authority(tmp_path):
    return SQLiteEventAuthority(tmp_path / "authority.sqlite", {"global": 20})


def test_replay_restores_projection_from_older_checkpoint(tmp_path):
    authority = _authority(tmp_path)
    first = authority.hold("first", "global", 4)
    authority.transition(first["reservation_id"], "committed")
    second = authority.hold("second", "global", 3)
    authority.transition(second["reservation_id"], "committed")

    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")
    first_page = authority.events_after(0, limit=2)
    assert projection.apply_page(first_page) == 2
    assert projection.get(first["reservation_id"])["state"] == "committed"

    # The projection is behind the authority; replay only the missing suffix.
    assert projection.reconcile(authority, page_size=1) == 4
    assert projection.get(second["reservation_id"])["state"] == "committed"
    assert projection.checkpoint() == 4


def test_replaying_an_already_applied_page_is_idempotent(tmp_path):
    authority = _authority(tmp_path)
    reservation = authority.hold("same", "global", 2)
    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")
    page = authority.events_after(0, limit=1)

    assert projection.apply_page(page) == 1
    assert projection.apply_page(page) == 1
    assert projection.get(reservation["reservation_id"])["authority_sequence"] == 1


def test_gap_rejects_entire_page_without_partial_projection_write(tmp_path):
    authority = _authority(tmp_path)
    first = authority.hold("one", "global", 2)
    second = authority.hold("two", "global", 2)
    events = authority.events_after(0, limit=2)
    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")

    with pytest.raises(ValueError, match="sequence gap"):
        projection.apply_page([events[0], {**events[1], "sequence": 3}])

    assert projection.checkpoint() == 0
    assert projection.get(first["reservation_id"]) is None
    assert projection.get(second["reservation_id"]) is None


def test_replay_preserves_authority_state_after_release_transition(tmp_path):
    authority = _authority(tmp_path)
    reservation = authority.hold("release", "global", 5)
    authority.transition(reservation["reservation_id"], "committed")
    authority.transition(reservation["reservation_id"], "release_pending")
    authority.transition(reservation["reservation_id"], "released")

    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")
    assert projection.reconcile(authority, page_size=2) == 4
    projected = projection.get(reservation["reservation_id"])
    assert projected["state"] == "released"
    assert projected["authority_sequence"] == 4
    assert authority.used("global") == 0


def test_same_idempotency_key_does_not_create_an_extra_event(tmp_path):
    authority = _authority(tmp_path)
    first = authority.hold("stable", "global", 3)
    replay = authority.hold("stable", "global", 3)

    assert replay == first
    assert authority.events_after(0) == [
        {
            "sequence": 1,
            "reservation_id": first["reservation_id"],
            "idempotency_key": "stable",
            "scope": "global",
            "amount": 3,
            "state": "held",
        }
    ]


@pytest.mark.parametrize("value", [True, -1, 1.5, "1"])
def test_event_reader_rejects_invalid_sequence(value, tmp_path):
    authority = _authority(tmp_path)
    with pytest.raises(ValueError):
        authority.events_after(value)


def test_projection_rolls_back_when_later_event_is_malformed(tmp_path):
    authority = _authority(tmp_path)
    authority.hold("one", "global", 2)
    authority.hold("two", "global", 2)
    events = authority.events_after(0, limit=2)
    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")

    malformed = {**events[1], "state": "unknown"}
    with pytest.raises(ValueError, match="invalid event state"):
        projection.apply_page([events[0], malformed])

    assert projection.checkpoint() == 0
    assert projection.get(events[0]["reservation_id"]) is None



@pytest.mark.parametrize("field,value", [
    ("idempotency_key", "substituted"),
    ("scope", "other"),
    ("amount", 99),
])
def test_projection_rejects_identity_drift_across_events_without_advancing(
    tmp_path, field, value
):
    authority = _authority(tmp_path)
    reservation = authority.hold("immutable", "global", 3)
    authority.transition(reservation["reservation_id"], "committed")
    events = authority.events_after(0, limit=2)
    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")

    assert projection.apply_page([events[0]]) == 1
    corrupted = {**events[1], field: value}
    with pytest.raises(ValueError, match="identity changed"):
        projection.apply_page([corrupted])

    assert projection.checkpoint() == 1
    projected = projection.get(reservation["reservation_id"])
    assert projected["state"] == "held"
    assert projected["authority_sequence"] == 1


def test_authority_event_is_atomic_with_reservation_transition(tmp_path):
    authority = _authority(tmp_path)
    reservation = authority.hold("atomic", "global", 2)
    committed = authority.transition(reservation["reservation_id"], "committed")
    events = authority.events_after(0)

    assert [event["sequence"] for event in events] == [1, 2]
    assert events[-1]["state"] == committed["state"] == "committed"
    assert events[-1]["reservation_id"] == reservation["reservation_id"]



@pytest.mark.parametrize(
    ("mutate", "message", "error_type"),
    [
        (lambda event: {**event, "state": "forged"}, "invalid event state", ValueError),
        (lambda event: {**event, "reservation_id": ""}, "invalid event identity", ValueError),
        (lambda event: {**event, "amount": True}, "invalid event amount", ValueError),
        (lambda _event: None, "invalid event", TypeError),
    ],
)
def test_malformed_replayed_prefix_is_rejected_without_projection_mutation(
    tmp_path, mutate, message, error_type
):
    authority = _authority(tmp_path)
    reservation = authority.hold("prefix", "global", 3)
    event = authority.events_after(0, limit=1)[0]
    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")
    assert projection.apply_page([event]) == 1
    before = projection.get(reservation["reservation_id"])

    with pytest.raises(error_type, match=message):
        projection.apply_page([mutate(event)])

    assert projection.checkpoint() == 1
    assert projection.get(reservation["reservation_id"]) == before



def test_duplicate_sequence_inside_page_rejects_and_rolls_back(tmp_path):
    authority = _authority(tmp_path)
    first = authority.hold("one", "global", 2)
    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")
    event = authority.events_after(0, limit=1)[0]

    conflicting_duplicate = {**event, "amount": 3}
    with pytest.raises(ValueError, match="sequence gap"):
        projection.apply_page([event, conflicting_duplicate])

    assert projection.checkpoint() == 0
    assert projection.get(first["reservation_id"]) is None


@pytest.mark.parametrize("initial_state", ["committed", "released"])
def test_projection_rejects_non_held_initial_event(tmp_path, initial_state):
    authority = _authority(tmp_path)
    reservation = authority.hold("initial-state", "global", 2)
    event = authority.events_after(0, limit=1)[0]
    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")

    with pytest.raises(ValueError, match="invalid initial authority event state"):
        projection.apply_page([{**event, "state": initial_state}])

    assert projection.checkpoint() == 0
    assert projection.get(reservation["reservation_id"]) is None


@pytest.mark.parametrize("invalid_target", ["held", "released"])
def test_projection_rejects_illegal_lifecycle_transition_atomically(
    tmp_path, invalid_target
):
    authority = _authority(tmp_path)
    reservation = authority.hold("transition", "global", 2)
    authority.transition(reservation["reservation_id"], "committed")
    events = authority.events_after(0, limit=2)
    projection = SQLiteEventProjection(tmp_path / "projection.sqlite")

    assert projection.apply_page([events[0]]) == 1
    with pytest.raises(ValueError, match="invalid authority event transition"):
        projection.apply_page([{**events[1], "state": invalid_target}])

    assert projection.checkpoint() == 1
    projected = projection.get(reservation["reservation_id"])
    assert projected["state"] == "held"
    assert projected["authority_sequence"] == 1
