"""Regressions for research-only expiry-bucket SQLite admission accounting."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from benchmarks.prototype_expiry_bucket_admission import SQLiteExpiryBucketAdmission
from benchmarks.prototype_sqlite_snapshot_admission import QuotaExceeded, QuotaLimits


def limits(**overrides):
    values = {
        "global_snapshots": 100,
        "principal_snapshots": 10,
        "global_rows": 10_000,
        "principal_rows": 5_000,
        "global_id_bytes": 1_000_000,
        "principal_id_bytes": 500_000,
    }
    values.update(overrides)
    return QuotaLimits(**values)


def reserve(store, principal="alice", *, rows=10, id_bytes=100, now=100, ttl=60):
    return store.reserve(
        principal, rows=rows, id_bytes=id_bytes, now=now, expires_at=now + ttl
    )


def test_expiry_buckets_match_source_of_truth_after_reserve_release_and_expiry(tmp_path):
    store = SQLiteExpiryBucketAdmission(tmp_path / "buckets.sqlite3", limits())
    first = reserve(store, rows=10, id_bytes=100, ttl=60)
    second = reserve(store, "bob", rows=20, id_bytes=200, ttl=120)
    assert store.usage(now=100) == {
        "snapshots": 2, "rows": 30, "id_bytes": 300
    }
    assert store.reconcile(now=100)["consistent"] is True

    assert store.release(first.token) is True
    assert store.release(first.token) is False
    assert store.reconcile(now=100)["consistent"] is True
    assert store.usage(now=100) == {
        "snapshots": 1, "rows": 20, "id_bytes": 200
    }

    assert store.usage(now=220) == {
        "snapshots": 0, "rows": 0, "id_bytes": 0
    }
    assert store.reconcile(now=220)["consistent"] is True
    assert store.release(second.token) is False


def test_quota_is_enforced_across_expiry_buckets(tmp_path):
    store = SQLiteExpiryBucketAdmission(
        tmp_path / "quota.sqlite3", limits(principal_snapshots=2)
    )
    reserve(store, ttl=30)
    reserve(store, ttl=60)
    with pytest.raises(QuotaExceeded, match="principal_snapshots"):
        reserve(store, ttl=90)
    assert store.reconcile(now=100)["consistent"] is True


def test_release_decrements_only_the_matching_expiry_bucket(tmp_path):
    store = SQLiteExpiryBucketAdmission(tmp_path / "release.sqlite3", limits())
    early = reserve(store, rows=3, id_bytes=30, ttl=30)
    late = reserve(store, rows=7, id_bytes=70, ttl=60)
    assert store.release(early.token) is True
    assert store.usage(now=100) == {
        "snapshots": 1, "rows": 7, "id_bytes": 70
    }
    assert store.reconcile(now=100)["consistent"] is True
    assert store.release(late.token) is True
    assert store.usage(now=100) == {
        "snapshots": 0, "rows": 0, "id_bytes": 0
    }


def test_bucket_drift_is_detected_not_silently_accepted(tmp_path):
    database = tmp_path / "drift.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reserve(store)
    import sqlite3

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE expiry_bucket_usage SET rows = rows + 1
            WHERE scope = 'global'
            """
        )
    result = store.reconcile(now=100)
    assert result["global_matches"] is False
    assert result["consistent"] is False


def test_concurrent_connections_cannot_overbook_principal_quota(tmp_path):
    database = tmp_path / "concurrent.sqlite3"
    configured = limits(principal_snapshots=4)
    stores = [SQLiteExpiryBucketAdmission(database, configured) for _ in range(16)]
    barrier = Barrier(len(stores))

    def attempt(store):
        barrier.wait(timeout=20)
        try:
            reserve(store)
        except QuotaExceeded:
            return False
        return True

    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        accepted = list(pool.map(attempt, stores))

    assert sum(accepted) == 4
    assert stores[0].usage(now=100) == {
        "snapshots": 4, "rows": 40, "id_bytes": 400
    }
    assert stores[0].reconcile(now=100)["consistent"] is True


def test_policy_mismatch_is_rejected_across_instances(tmp_path):
    database = tmp_path / "policy.sqlite3"
    SQLiteExpiryBucketAdmission(database, limits(principal_rows=100))
    with pytest.raises(ValueError, match="quota_policy_mismatch"):
        SQLiteExpiryBucketAdmission(database, limits(principal_rows=101))
