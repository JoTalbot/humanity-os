"""Correctness checks for process-local snapshot admission accounting."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from benchmarks.prototype_snapshot_admission import (
    QuotaExceeded,
    QuotaLimits,
    SnapshotAdmission,
)


def limits(**overrides):
    values = {
        "global_snapshots": 10,
        "principal_snapshots": 5,
        "global_rows": 1_000,
        "principal_rows": 500,
        "global_id_bytes": 1_000_000,
        "principal_id_bytes": 500_000,
    }
    values.update(overrides)
    return QuotaLimits(**values)


def reserve(admission, principal="alice", *, rows=10, id_bytes=100, now=100):
    return admission.reserve(
        principal, rows=rows, id_bytes=id_bytes, now=now, expires_at=now + 60
    )


def test_admission_enforces_per_principal_snapshot_quota():
    admission = SnapshotAdmission(limits(principal_snapshots=2))
    reserve(admission)
    reserve(admission)
    with pytest.raises(QuotaExceeded, match="principal_snapshots"):
        reserve(admission)
    assert admission.usage(now=100) == {
        "snapshots": 2,
        "rows": 20,
        "id_bytes": 200,
    }


def test_admission_enforces_global_bytes_across_principals():
    admission = SnapshotAdmission(limits(global_id_bytes=250))
    reserve(admission, "alice", id_bytes=100)
    reserve(admission, "bob", id_bytes=100)
    with pytest.raises(QuotaExceeded, match="global_id_bytes"):
        reserve(admission, "carol", id_bytes=51)


def test_release_is_idempotent_and_frees_all_dimensions():
    admission = SnapshotAdmission(limits(principal_rows=10, principal_id_bytes=100))
    reservation = reserve(admission, rows=10, id_bytes=100)
    assert admission.release(reservation.token) is True
    assert admission.release(reservation.token) is False
    replacement = reserve(admission, rows=10, id_bytes=100)
    assert replacement.token != reservation.token
    assert admission.usage(now=100)["snapshots"] == 1


def test_expired_reservations_are_removed_before_admission():
    admission = SnapshotAdmission(limits(principal_snapshots=1))
    reserve(admission, now=100)
    replacement = admission.reserve(
        "alice", rows=10, id_bytes=100, now=160, expires_at=220
    )
    assert replacement.expires_at == 220
    assert admission.usage(now=160)["snapshots"] == 1


def test_reservation_accepts_the_maximum_snapshot_ttl():
    admission = SnapshotAdmission(limits())
    reservation = admission.reserve(
        "alice", rows=1, id_bytes=1, now=100, expires_at=1_000
    )
    assert reservation.expires_at - 100 == 900


def test_usage_counters_stay_consistent_across_release_and_expiry():
    admission = SnapshotAdmission(limits())
    alice = admission.reserve(
        "alice", rows=7, id_bytes=70, now=100, expires_at=260
    )
    admission.reserve("bob", rows=11, id_bytes=110, now=100, expires_at=400)
    admission.reserve("alice", rows=13, id_bytes=130, now=200, expires_at=260)

    assert admission.usage(now=200) == {
        "snapshots": 3,
        "rows": 31,
        "id_bytes": 310,
    }
    assert admission.release(alice.token) is True
    assert admission.usage(now=200) == {
        "snapshots": 2,
        "rows": 24,
        "id_bytes": 240,
    }

    # The remaining Alice reservation expires; Bob's later lease remains live.
    assert admission.usage(now=260) == {
        "snapshots": 1,
        "rows": 11,
        "id_bytes": 110,
    }


def test_concurrent_reservations_cannot_overbook_a_principal():
    admission = SnapshotAdmission(limits(principal_snapshots=5))

    def attempt(_):
        try:
            reserve(admission)
        except QuotaExceeded:
            return False
        return True

    with ThreadPoolExecutor(max_workers=32) as pool:
        accepted = list(pool.map(attempt, range(32)))

    assert sum(accepted) == 5
    assert admission.usage(now=100) == {
        "snapshots": 5,
        "rows": 50,
        "id_bytes": 500,
    }


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"principal_id": "", "rows": 1, "id_bytes": 1, "now": 1, "expires_at": 2}, "principal"),
        ({"principal_id": "alice", "rows": True, "id_bytes": 1, "now": 1, "expires_at": 2}, "rows"),
        ({"principal_id": "alice", "rows": 1, "id_bytes": -1, "now": 1, "expires_at": 2}, "id_bytes"),
        ({"principal_id": "alice", "rows": 1, "id_bytes": 1, "now": 2, "expires_at": 2}, "expiry"),
        ({"principal_id": "alice", "rows": 1, "id_bytes": 1, "now": 1, "expires_at": 902}, "expiry"),
    ],
)
def test_admission_rejects_invalid_request_types_and_bounds(kwargs, message):
    admission = SnapshotAdmission(limits())
    with pytest.raises(ValueError, match=message):
        admission.reserve(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"global_snapshots": True},
        {"principal_snapshots": 0},
        {"global_rows": -1},
    ],
)
def test_quota_limits_reject_bool_and_nonpositive_values(kwargs):
    values = {
        "global_snapshots": 10,
        "principal_snapshots": 5,
        "global_rows": 1_000,
        "principal_rows": 500,
        "global_id_bytes": 1_000,
        "principal_id_bytes": 500,
    }
    values.update(kwargs)
    with pytest.raises(ValueError):
        QuotaLimits(**values)
