from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock

import pytest

from research_prototypes.external_quota_authority import (
    IdempotencyConflict,
    InjectedCrash,
    QuotaCoordinator,
    QuotaExceeded,
    SQLiteQuotaAuthority,
    SQLiteQuotaProjection,
)


def setup(tmp_path, failpoint=None):
    authority = SQLiteQuotaAuthority(tmp_path / "authority.sqlite", {"global": 10})
    projection = SQLiteQuotaProjection(tmp_path / "projection.sqlite")
    return authority, projection, QuotaCoordinator(authority, projection, failpoint)


@pytest.mark.parametrize("boundary", ["after_hold", "after_projection", "after_commit"])
def test_admission_crash_retries_one_reservation(tmp_path, boundary):
    crashed = False

    def failpoint(stage):
        nonlocal crashed
        if stage == boundary and not crashed:
            crashed = True
            raise InjectedCrash(stage)

    authority, projection, coordinator = setup(tmp_path, failpoint)
    with pytest.raises(InjectedCrash):
        coordinator.admit("request-1", "global", 7)

    retry = QuotaCoordinator(authority, projection).admit("request-1", "global", 7)
    assert retry["state"] == "committed"
    assert authority.used("global") == 7
    assert projection.get(retry["reservation_id"])["state"] == "committed"


def test_lost_admission_ack_replays_same_reservation(tmp_path):
    def failpoint(stage):
        if stage == "after_commit":
            raise InjectedCrash(stage)

    authority, _, coordinator = setup(tmp_path, failpoint)
    with pytest.raises(InjectedCrash):
        coordinator.admit("same-key", "global", 4)

    retry = QuotaCoordinator(authority, SQLiteQuotaProjection(tmp_path / "projection.sqlite"))
    result = retry.admit("same-key", "global", 4)
    assert result["reservation_id"]
    assert authority.used("global") == 4


def test_replayed_admission_after_release_returns_existing_state(tmp_path):
    authority, _projection, coordinator = setup(tmp_path)
    reservation = coordinator.admit("admit-release-replay", "global", 5)
    released = coordinator.release(reservation["reservation_id"])

    # A fresh/rebuilt projection must be repaired from the authority on replay.
    rebuilt_projection = SQLiteQuotaProjection(tmp_path / "rebuilt-projection.sqlite")
    replay = QuotaCoordinator(authority, rebuilt_projection).admit(
        "admit-release-replay", "global", 5
    )

    assert replay["state"] == "released"
    assert replay["reservation_id"] == released["reservation_id"]
    assert authority.used("global") == 0
    assert rebuilt_projection.get(replay["reservation_id"])["state"] == "released"


def test_idempotency_key_rejects_different_payload(tmp_path):
    authority, _, _ = setup(tmp_path)
    authority.hold("key", "global", 3)
    with pytest.raises(IdempotencyConflict):
        authority.hold("key", "global", 4)


def test_quota_limit_is_serialized_in_authority_transaction(tmp_path):
    authority, _, _ = setup(tmp_path)
    authority.hold("first", "global", 7)
    with pytest.raises(QuotaExceeded):
        authority.hold("second", "global", 4)
    assert authority.used("global") == 7


@pytest.mark.parametrize(
    "boundary",
    ["after_release_pending", "after_release_projection", "after_release_finalized"],
)
def test_release_crash_retries_without_early_capacity_free(tmp_path, boundary):
    authority, projection, coordinator = setup(tmp_path)
    reservation = coordinator.admit("release-me", "global", 6)
    crashed = False

    def failpoint(stage):
        nonlocal crashed
        if stage == boundary and not crashed:
            crashed = True
            raise InjectedCrash(stage)

    with pytest.raises(InjectedCrash):
        QuotaCoordinator(authority, projection, failpoint).release(
            reservation["reservation_id"]
        )

    if boundary != "after_release_finalized":
        assert authority.used("global") == 6
    result = QuotaCoordinator(authority, projection).release(
        reservation["reservation_id"]
    )
    assert result["state"] == "released"
    assert authority.used("global") == 0
    assert projection.get(reservation["reservation_id"])["state"] == "released"


def test_repeated_release_is_idempotent(tmp_path):
    authority, projection, coordinator = setup(tmp_path)
    reservation = coordinator.admit("release-twice", "global", 5)
    first = coordinator.release(reservation["reservation_id"])
    second = coordinator.release(reservation["reservation_id"])
    assert first["state"] == second["state"] == "released"
    assert authority.used("global") == 0
    assert projection.get(reservation["reservation_id"])["state"] == "released"


def test_invalid_amounts_fail_closed(tmp_path):
    authority, _, _ = setup(tmp_path)
    for amount in (True, 0, -1, 1.5):
        with pytest.raises(ValueError):
            authority.hold(f"key-{amount}", "global", amount)


def test_stale_projection_replay_cannot_regress_authority_state(tmp_path):
    _authority, projection, coordinator = setup(tmp_path)
    committed = coordinator.admit("ordered", "global", 2)
    released = coordinator.release(committed["reservation_id"])

    # Simulate delayed delivery/replay of an older durable snapshot after the
    # projection has already applied a newer authority sequence.
    projection.apply(committed)

    current = projection.get(released["reservation_id"])
    assert current["state"] == "released"
    assert current["authority_sequence"] == released["sequence"]



def test_concurrent_release_retries_converge_on_one_terminal_state(tmp_path):
    authority, projection, coordinator = setup(tmp_path)
    reservation = coordinator.admit("concurrent-release", "global", 6)
    reservation_id = reservation["reservation_id"]

    original_get = authority.get
    first_reads = 0
    read_lock = Lock()
    both_read_committed = Barrier(2)

    def synchronized_get(identifier):
        nonlocal first_reads
        with read_lock:
            first_reads += 1
            wait_for_peer = first_reads <= 2
        if wait_for_peer:
            both_read_committed.wait(timeout=5)
        return original_get(identifier)

    authority.get = synchronized_get
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(coordinator.release, [reservation_id] * 2))

    assert [result["state"] for result in results] == ["released", "released"]
    assert authority.used("global") == 0
    projected = projection.get(reservation_id)
    assert projected["state"] == "released"
    assert projected["authority_sequence"] == results[0]["sequence"]
