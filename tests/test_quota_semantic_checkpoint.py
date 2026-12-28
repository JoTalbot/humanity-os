from __future__ import annotations

import hashlib
import json
from copy import deepcopy

import pytest

from research_prototypes.quota_semantic_checkpoint import (
    create_semantic_checkpoint,
    validate_semantic_checkpoint,
)


def _events() -> list[dict[str, object]]:
    return [
        {
            "sequence": 1,
            "reservation_id": "r1",
            "idempotency_key": "k1",
            "scope": "tenant-a",
            "amount": 3,
            "state": "held",
        },
        {
            "sequence": 2,
            "reservation_id": "r1",
            "idempotency_key": "k1",
            "scope": "tenant-a",
            "amount": 3,
            "state": "committed",
        },
        {
            "sequence": 3,
            "reservation_id": "r2",
            "idempotency_key": "k2",
            "scope": "tenant-b",
            "amount": 5,
            "state": "held",
        },
    ]


def _resign(checkpoint: dict[str, object]) -> None:
    payload = {
        key: value for key, value in checkpoint.items() if key != "state_digest"
    }
    checkpoint["state_digest"] = hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("ascii")
    ).hexdigest()


def test_checkpoint_binds_full_semantic_state_to_external_anchor() -> None:
    checkpoint = create_semantic_checkpoint(_events(), chain_digest="a" * 64)

    restored = validate_semantic_checkpoint(
        checkpoint,
        anchored_sequence=3,
        anchored_chain_digest="a" * 64,
        anchored_state_digest=checkpoint["state_digest"],
    )

    assert restored["sequence"] == 3
    assert restored["reservations"] == [
        ["r1", "k1", "tenant-a", 3, "committed"],
        ["r2", "k2", "tenant-b", 5, "held"],
    ]


@pytest.mark.parametrize(
    ("sequence", "digest"),
    [(2, "a" * 64), (3, "b" * 64)],
)
def test_checkpoint_rejects_anchor_mismatch(sequence: int, digest: str) -> None:
    checkpoint = create_semantic_checkpoint(_events(), chain_digest="a" * 64)

    with pytest.raises(ValueError, match="does not match anchor"):
        validate_semantic_checkpoint(
            checkpoint,
            anchored_sequence=sequence,
            anchored_chain_digest=digest,
            anchored_state_digest=checkpoint["state_digest"],
        )


def test_checkpoint_rejects_state_tampering() -> None:
    checkpoint = create_semantic_checkpoint(_events(), chain_digest="a" * 64)
    tampered = deepcopy(checkpoint)
    tampered["reservations"][0][3] = 300

    with pytest.raises(ValueError, match="state digest mismatch"):
        validate_semantic_checkpoint(
            tampered,
            anchored_sequence=3,
            anchored_chain_digest="a" * 64,
            anchored_state_digest=checkpoint["state_digest"],
        )


def test_checkpoint_rejects_duplicate_idempotency_ownership() -> None:
    checkpoint = create_semantic_checkpoint(_events(), chain_digest="a" * 64)
    tampered = deepcopy(checkpoint)
    tampered["reservations"][1][1] = "k1"
    _resign(tampered)

    with pytest.raises(ValueError, match="duplicate semantic checkpoint identity"):
        validate_semantic_checkpoint(
            tampered,
            anchored_sequence=3,
            anchored_chain_digest="a" * 64,
            anchored_state_digest=checkpoint["state_digest"],
        )


def test_checkpoint_rejects_boolean_sequence_and_amount() -> None:
    checkpoint = create_semantic_checkpoint(_events(), chain_digest="a" * 64)
    tampered = deepcopy(checkpoint)
    tampered["sequence"] = True

    with pytest.raises(ValueError, match="sequence"):
        validate_semantic_checkpoint(
            tampered,
            anchored_sequence=True,
            anchored_chain_digest="a" * 64,
            anchored_state_digest=checkpoint["state_digest"],
        )

    tampered = deepcopy(checkpoint)
    tampered["reservations"][0][3] = True
    _resign(tampered)

    with pytest.raises(ValueError, match="amount"):
        validate_semantic_checkpoint(
            tampered,
            anchored_sequence=3,
            anchored_chain_digest="a" * 64,
            anchored_state_digest=checkpoint["state_digest"],
        )


def test_suffix_replay_matches_genesis_replay() -> None:
    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    events = _events()
    prefix = create_semantic_checkpoint(events[:2], chain_digest="a" * 64)
    replayed = replay_semantic_suffix(
        prefix,
        events[2:],
        anchored_sequence=prefix["sequence"],
        anchored_chain_digest=prefix["chain_digest"],
        anchored_state_digest=prefix["state_digest"],
        final_chain_digest="b" * 64,
    )
    genesis = create_semantic_checkpoint(events, chain_digest="b" * 64)

    assert replayed == genesis


def test_paged_suffix_replay_matches_genesis_after_each_page() -> None:
    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    events = _events()
    checkpoint = create_semantic_checkpoint(events[:1], chain_digest="a" * 64)

    for index, event in enumerate(events[1:], start=2):
        checkpoint = replay_semantic_suffix(
            checkpoint,
            [event],
            anchored_sequence=checkpoint["sequence"],
            anchored_chain_digest=checkpoint["chain_digest"],
            anchored_state_digest=checkpoint["state_digest"],
            final_chain_digest=(f"{index:064x}"),
        )

    genesis = create_semantic_checkpoint(events, chain_digest=f"{len(events):064x}")
    assert checkpoint == genesis


def test_suffix_replay_rejects_sequence_gap_and_invalid_transition() -> None:
    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    events = _events()
    prefix = create_semantic_checkpoint(events[:2], chain_digest="a" * 64)

    with pytest.raises(ValueError, match="sequence gap"):
        replay_semantic_suffix(
            prefix,
            [{**events[2], "sequence": 4}],
            anchored_sequence=prefix["sequence"],
            anchored_chain_digest=prefix["chain_digest"],
            anchored_state_digest=prefix["state_digest"],
            final_chain_digest="b" * 64,
        )

    with pytest.raises(ValueError, match="state transition"):
        replay_semantic_suffix(
            prefix,
            [{**events[1], "sequence": 3, "state": "held"}],
            anchored_sequence=prefix["sequence"],
            anchored_chain_digest=prefix["chain_digest"],
            anchored_state_digest=prefix["state_digest"],
            final_chain_digest="b" * 64,
        )


def test_suffix_replay_requires_matching_trusted_state_anchor() -> None:
    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    prefix = create_semantic_checkpoint(_events()[:2], chain_digest="a" * 64)

    with pytest.raises(ValueError, match="state digest does not match anchor"):
        replay_semantic_suffix(
            prefix,
            [],
            anchored_sequence=prefix["sequence"],
            anchored_chain_digest=prefix["chain_digest"],
            anchored_state_digest="0" * 64,
            final_chain_digest=prefix["chain_digest"],
        )

def test_empty_suffix_cannot_change_chain_digest() -> None:
    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    prefix = create_semantic_checkpoint(_events()[:2], chain_digest="a" * 64)

    with pytest.raises(ValueError, match="empty suffix cannot change"):
        replay_semantic_suffix(
            prefix,
            [],
            anchored_sequence=prefix["sequence"],
            anchored_chain_digest=prefix["chain_digest"],
            anchored_state_digest=prefix["state_digest"],
            final_chain_digest="b" * 64,
        )


@pytest.mark.parametrize("digest", ["a" * 62 + "  ", "g" * 64, "a" * 63])
def test_checkpoint_creation_rejects_non_hex_sha256_digest(digest: str) -> None:
    with pytest.raises(ValueError, match="SHA-256 hex digest"):
        create_semantic_checkpoint(_events(), chain_digest=digest)


def test_checkpoint_validation_rejects_non_hex_chain_digest() -> None:
    checkpoint = create_semantic_checkpoint(_events(), chain_digest="a" * 64)
    malformed = deepcopy(checkpoint)
    malformed["chain_digest"] = "a" * 62 + "  "
    _resign(malformed)

    with pytest.raises(ValueError, match="chain digest"):
        validate_semantic_checkpoint(
            malformed,
            anchored_sequence=3,
            anchored_chain_digest=malformed["chain_digest"],
            anchored_state_digest=malformed["state_digest"],
        )


def test_checkpoint_validation_rejects_float_version() -> None:
    checkpoint = create_semantic_checkpoint(_events(), chain_digest="a" * 64)
    malformed = deepcopy(checkpoint)
    malformed["version"] = 1.0
    _resign(malformed)

    with pytest.raises(ValueError, match="version"):
        validate_semantic_checkpoint(
            malformed,
            anchored_sequence=3,
            anchored_chain_digest="a" * 64,
            anchored_state_digest=malformed["state_digest"],
        )


def test_suffix_replay_rejects_non_hex_final_chain_digest() -> None:
    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    prefix = create_semantic_checkpoint(_events()[:2], chain_digest="a" * 64)
    with pytest.raises(ValueError, match="SHA-256 hex digest"):
        replay_semantic_suffix(
            prefix,
            _events()[2:],
            anchored_sequence=prefix["sequence"],
            anchored_chain_digest=prefix["chain_digest"],
            anchored_state_digest=prefix["state_digest"],
            final_chain_digest="b" * 62 + "  ",
        )


def test_paged_replay_matches_genesis_across_deterministic_history_shapes() -> None:
    import random

    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    rng = random.Random(20261227)
    events: list[dict[str, object]] = []
    states = ("held", "committed", "release_pending", "released")
    reservation_ids = [f"reservation-{index:02d}" for index in range(12)]
    rng.shuffle(reservation_ids)
    for reservation_id in reservation_ids:
        key = f"key-{reservation_id}"
        scope = f"tenant-{rng.randrange(4)}"
        amount = rng.randint(1, 10_000)
        for state in states:
            events.append(
                {
                    "sequence": len(events) + 1,
                    "reservation_id": reservation_id,
                    "idempotency_key": key,
                    "scope": scope,
                    "amount": amount,
                    "state": state,
                }
            )

    def chain_digest(prefix: list[dict[str, object]]) -> str:
        encoded = json.dumps(
            prefix, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("ascii")
        return hashlib.sha256(encoded).hexdigest()

    for page_size in (1, 2, 3, 7, 16, 47):
        prefix = events[:3]
        checkpoint = create_semantic_checkpoint(
            prefix, chain_digest=chain_digest(prefix)
        )
        for offset in range(3, len(events), page_size):
            page = events[offset : offset + page_size]
            checkpoint = replay_semantic_suffix(
                checkpoint,
                page,
                anchored_sequence=checkpoint["sequence"],
                anchored_chain_digest=checkpoint["chain_digest"],
                anchored_state_digest=checkpoint["state_digest"],
                final_chain_digest=chain_digest(events[: offset + len(page)]),
            )
            checkpoint = json.loads(json.dumps(checkpoint))

        genesis = create_semantic_checkpoint(
            events, chain_digest=chain_digest(events)
        )
        assert checkpoint == genesis


def test_empty_suffix_preserves_checkpoint_byte_for_byte() -> None:
    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    checkpoint = create_semantic_checkpoint(_events(), chain_digest="a" * 64)
    replayed = replay_semantic_suffix(
        checkpoint,
        [],
        anchored_sequence=checkpoint["sequence"],
        anchored_chain_digest=checkpoint["chain_digest"],
        anchored_state_digest=checkpoint["state_digest"],
        final_chain_digest=checkpoint["chain_digest"],
    )

    assert replayed == checkpoint


def test_checkpoint_creation_consumes_one_shot_events_without_length_hint() -> None:
    class StreamingEvents:
        def __iter__(self):
            yield from _events()

        def __length_hint__(self):
            raise AssertionError("checkpoint creation must not materialize events")

    checkpoint = create_semantic_checkpoint(
        StreamingEvents(), chain_digest="a" * 64
    )

    assert checkpoint["sequence"] == len(_events())
    assert checkpoint["reservations"] == [
        ["r1", "k1", "tenant-a", 3, "committed"],
        ["r2", "k2", "tenant-b", 5, "held"],
    ]

def test_suffix_replay_consumes_one_shot_events_without_length_hint() -> None:
    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    prefix_events = _events()[:2]
    prefix = create_semantic_checkpoint(prefix_events, chain_digest="a" * 64)

    class StreamingSuffix:
        def __iter__(self):
            yield _events()[2]

        def __length_hint__(self):
            raise AssertionError("suffix replay must not materialize events")

    replayed = replay_semantic_suffix(
        prefix,
        StreamingSuffix(),
        anchored_sequence=prefix["sequence"],
        anchored_chain_digest=prefix["chain_digest"],
        anchored_state_digest=prefix["state_digest"],
        final_chain_digest="b" * 64,
    )

    assert replayed["sequence"] == 3
    assert replayed["reservations"] == [
        ["r1", "k1", "tenant-a", 3, "committed"],
        ["r2", "k2", "tenant-b", 5, "held"],
    ]


@pytest.mark.parametrize("seed", [7, 19, 41, 83, 127])
def test_interleaved_generated_histories_match_genesis_across_page_sizes(
    seed: int,
) -> None:
    import random

    from research_prototypes.quota_semantic_checkpoint import replay_semantic_suffix

    rng = random.Random(seed)
    reservation_count = 4 + seed % 17
    states = ("held", "committed", "release_pending", "released")
    progress = {f"reservation-{index:02d}": 0 for index in range(reservation_count)}
    identities = {
        reservation_id: (f"tenant-{rng.randrange(5)}", rng.randint(1, 1_000_000))
        for reservation_id in progress
    }
    events: list[dict[str, object]] = []

    # Interleave independent reservation lifecycles while preserving each
    # reservation's legal transition order and the global sequence.
    while any(step < len(states) for step in progress.values()):
        ready = [
            reservation_id
            for reservation_id, step in progress.items()
            if step < len(states)
        ]
        reservation_id = rng.choice(ready)
        step = progress[reservation_id]
        events.append(
            {
                "sequence": len(events) + 1,
                "reservation_id": reservation_id,
                "idempotency_key": f"key-{reservation_id}",
                "scope": identities[reservation_id][0],
                "amount": identities[reservation_id][1],
                "state": states[step],
            }
        )
        progress[reservation_id] += 1

    def digest(prefix: list[dict[str, object]]) -> str:
        encoded = json.dumps(
            prefix, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("ascii")
        return hashlib.sha256(encoded).hexdigest()

    genesis = create_semantic_checkpoint(events, chain_digest=digest(events))
    for page_size in (1, 5, 11, 29, len(events)):
        prefix_size = min(3, len(events))
        prefix = events[:prefix_size]
        checkpoint = create_semantic_checkpoint(
            prefix, chain_digest=digest(prefix)
        )
        for offset in range(prefix_size, len(events), page_size):
            page = events[offset : offset + page_size]
            checkpoint = replay_semantic_suffix(
                checkpoint,
                page,
                anchored_sequence=checkpoint["sequence"],
                anchored_chain_digest=checkpoint["chain_digest"],
                anchored_state_digest=checkpoint["state_digest"],
                final_chain_digest=digest(events[: offset + len(page)]),
            )
            checkpoint = json.loads(json.dumps(checkpoint))

        assert checkpoint == genesis
