"""Regressions for the TTL-bucketed SQLite quota-accounting prototype."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from benchmarks.prototype_sqlite_expiry_bucket_admission import (
    MAX_SQLITE_INTEGER,
    MAX_TTL_SECONDS,
    BucketLimits,
    BucketQuotaExceeded,
    SQLiteExpiryBucketAdmission,
)


def limits(**overrides):
    values = {
        "global_snapshots": 2_000,
        "principal_snapshots": 2_000,
        "global_rows": 100_000,
        "principal_rows": 100_000,
        "global_id_bytes": 10_000_000,
        "principal_id_bytes": 10_000_000,
    }
    values.update(overrides)
    return BucketLimits(**values)


def reserve(store, principal="alice", *, rows=2, id_bytes=20, now=100, ttl=60):
    return store.reserve(
        principal, rows=rows, id_bytes=id_bytes, now=now, expires_at=now + ttl
    )



def test_reserve_rejects_nul_principal_before_ledger_write(tmp_path):
    database = tmp_path / "nul-principal.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())

    with pytest.raises(ValueError, match="invalid_principal_id"):
        reserve(store, "ali\x00ce")

    assert store.usage(now=100) == {"snapshots": 0, "rows": 0, "id_bytes": 0}
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_bucket_reservations"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_quota_buckets"
        ).fetchone()[0] == 0

def test_expiry_bucket_count_is_bounded_by_integer_ttl_domain(tmp_path):
    database = tmp_path / "bounded.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    for ttl in range(1, MAX_TTL_SECONDS + 1):
        reserve(store, rows=1, id_bytes=1, ttl=ttl)

    with sqlite3.connect(database) as connection:
        global_buckets = connection.execute(
            "SELECT COUNT(*) FROM snapshot_quota_buckets WHERE scope='g'"
        ).fetchone()[0]
        principal_buckets = connection.execute(
            "SELECT COUNT(*) FROM snapshot_quota_buckets WHERE scope='p:alice'"
        ).fetchone()[0]

    assert global_buckets == MAX_TTL_SECONDS
    assert principal_buckets == MAX_TTL_SECONDS
    assert store.usage(now=100) == {
        "snapshots": MAX_TTL_SECONDS,
        "rows": MAX_TTL_SECONDS,
        "id_bytes": MAX_TTL_SECONDS,
    }


def test_expired_buckets_are_reclaimed_before_quota_admission(tmp_path):
    store = SQLiteExpiryBucketAdmission(
        tmp_path / "reclaim.sqlite3", limits(global_snapshots=1, principal_snapshots=1)
    )
    reserve(store, now=100, ttl=10)
    replacement = reserve(store, now=110, ttl=10, rows=7, id_bytes=70)
    assert replacement.expires_at == 120
    assert store.usage(now=110) == {"snapshots": 1, "rows": 7, "id_bytes": 70}


def test_clock_regression_is_rejected_without_mutating_reservations(tmp_path):
    store = SQLiteExpiryBucketAdmission(tmp_path / "clock.sqlite3", limits())
    reservation = reserve(store, now=100)
    with pytest.raises(ValueError, match="clock_regression"):
        store.reserve("bob", rows=1, id_bytes=1, now=99, expires_at=109)
    assert store.usage(now=100) == {"snapshots": 1, "rows": 2, "id_bytes": 20}
    assert store.release(reservation.token) is True



def test_release_rejects_oversized_token_before_database_access(tmp_path, monkeypatch):
    store = SQLiteExpiryBucketAdmission(tmp_path / "release-token.sqlite3", limits())

    def unexpected_connect():
        raise AssertionError("database must not be opened for an invalid token")

    monkeypatch.setattr(store, "_connect", unexpected_connect)
    with pytest.raises(ValueError, match="invalid_token"):
        store.release("x" * 129)

def test_release_updates_global_and_principal_buckets_exactly(tmp_path):
    database = tmp_path / "release.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    first = reserve(store, "alice", rows=3, id_bytes=30)
    reserve(store, "alice", rows=5, id_bytes=50)
    reserve(store, "bob", rows=7, id_bytes=70)

    assert store.release(first.token) is True
    assert store.release(first.token) is False
    assert store.usage(now=100) == {"snapshots": 2, "rows": 12, "id_bytes": 120}

    with sqlite3.connect(database) as connection:
        alice = connection.execute(
            """
            SELECT snapshots, rows, id_bytes FROM snapshot_quota_buckets
            WHERE scope='p:alice' AND expires_at=160
            """
        ).fetchone()
    assert alice == (1, 5, 50)


def test_global_and_principal_quotas_are_checked_before_bucket_write(tmp_path):
    store = SQLiteExpiryBucketAdmission(
        tmp_path / "quotas.sqlite3",
        limits(global_rows=10, principal_rows=8),
    )
    reserve(store, "alice", rows=5)
    with pytest.raises(BucketQuotaExceeded, match="principal_rows"):
        reserve(store, "alice", rows=4)
    reserve(store, "bob", rows=5)
    with pytest.raises(BucketQuotaExceeded, match="global_rows"):
        reserve(store, "carol", rows=1)
    assert store.usage(now=100)["rows"] == 10


def test_independent_connections_cannot_overbook_bucket_counters(tmp_path):
    database = tmp_path / "concurrent.sqlite3"
    configured = limits(principal_snapshots=4)
    stores = [SQLiteExpiryBucketAdmission(database, configured) for _ in range(24)]
    barrier = Barrier(len(stores))

    def attempt(store):
        barrier.wait()
        try:
            reserve(store)
        except BucketQuotaExceeded:
            return False
        return True

    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        accepted = list(pool.map(attempt, stores))

    assert sum(accepted) == 4
    assert stores[0].usage(now=100) == {"snapshots": 4, "rows": 8, "id_bytes": 80}


def test_quota_policy_mismatch_fails_closed(tmp_path):
    database = tmp_path / "policy.sqlite3"
    SQLiteExpiryBucketAdmission(database, limits(principal_rows=100))
    with pytest.raises(ValueError, match="quota_policy_mismatch"):
        SQLiteExpiryBucketAdmission(database, limits(principal_rows=101))


def test_expiry_boundary_is_inclusive_for_reclamation_and_ttl_is_bounded(tmp_path):
    store = SQLiteExpiryBucketAdmission(tmp_path / "boundary.sqlite3", limits())
    reservation = reserve(store, now=100, ttl=MAX_TTL_SECONDS)
    assert store.usage(now=100)["snapshots"] == 1
    assert store.usage(now=100 + MAX_TTL_SECONDS)["snapshots"] == 0
    assert store.release(reservation.token) is False

    with pytest.raises(ValueError, match="invalid_expiry"):
        store.reserve("alice", rows=1, id_bytes=1, now=200, expires_at=1101)


def test_reserve_rolls_back_all_ledgers_when_bucket_insert_fails(tmp_path):
    database = tmp_path / "reserve-atomicity.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TRIGGER reject_bucket_insert
            BEFORE INSERT ON snapshot_quota_buckets
            BEGIN
                SELECT RAISE(ABORT, 'injected_bucket_write_failure');
            END
            """
        )

    with pytest.raises(sqlite3.IntegrityError, match="injected_bucket_write_failure"):
        reserve(store)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_bucket_reservations"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_quota_buckets"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_bucket_clock"
        ).fetchone()[0] == 0


def test_release_rolls_back_reservation_delete_when_bucket_update_fails(tmp_path):
    database = tmp_path / "release-atomicity.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TRIGGER reject_bucket_update
            BEFORE UPDATE ON snapshot_quota_buckets
            BEGIN
                SELECT RAISE(ABORT, 'injected_bucket_update_failure');
            END
            """
        )

    with pytest.raises(sqlite3.IntegrityError, match="injected_bucket_update_failure"):
        store.release(reservation.token)

    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            """
            SELECT principal_id, rows, id_bytes, expires_at
            FROM snapshot_bucket_reservations WHERE token=?
            """,
            (reservation.token,),
        ).fetchone()
        global_bucket = connection.execute(
            """
            SELECT snapshots, rows, id_bytes FROM snapshot_quota_buckets
            WHERE scope='g' AND expires_at=?
            """,
            (reservation.expires_at,),
        ).fetchone()
    assert persisted == ("alice", 2, 20, reservation.expires_at)
    assert global_bucket == (1, 2, 20)

def test_bucket_aggregate_rejects_sqlite_integer_overflow(tmp_path):
    database = tmp_path / "integer-overflow.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            INSERT INTO snapshot_quota_buckets
                (scope, expires_at, snapshots, rows, id_bytes)
            VALUES ('g', 200, 1, ?, 1)
            """,
            (MAX_SQLITE_INTEGER,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                UPDATE snapshot_quota_buckets
                SET rows = rows + 1
                WHERE scope='g' AND expires_at=200
                """
            )

    with sqlite3.connect(database) as connection:
        value = connection.execute(
            """
            SELECT rows, typeof(rows) FROM snapshot_quota_buckets
            WHERE scope='g' AND expires_at=200
            """
        ).fetchone()
    assert value == (MAX_SQLITE_INTEGER, "integer")
    with pytest.raises(BucketQuotaExceeded, match="global_rows"):
        reserve(store, rows=1)


def test_release_fails_closed_and_rolls_back_when_bucket_is_missing(tmp_path):
    database = tmp_path / "missing-bucket.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store)

    # Force the second scope update to miss after the global bucket was updated.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM snapshot_quota_buckets WHERE scope='p:alice'"
        )

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.release(reservation.token)

    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            """
            SELECT principal_id, rows, id_bytes, expires_at
            FROM snapshot_bucket_reservations WHERE token=?
            """,
            (reservation.token,),
        ).fetchone()
        global_bucket = connection.execute(
            """
            SELECT snapshots, rows, id_bytes FROM snapshot_quota_buckets
            WHERE scope='g' AND expires_at=?
            """,
            (reservation.expires_at,),
        ).fetchone()
        principal_bucket_count = connection.execute(
            "SELECT COUNT(*) FROM snapshot_quota_buckets WHERE scope='p:alice'"
        ).fetchone()[0]

    assert persisted == ("alice", 2, 20, reservation.expires_at)
    assert global_bucket == (1, 2, 20)
    assert principal_bucket_count == 0


def test_negative_expiry_bucket_is_not_silently_purged(tmp_path):
    database = tmp_path / "negative-expiry.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            INSERT INTO snapshot_quota_buckets
                (scope, expires_at, snapshots, rows, id_bytes)
            VALUES ('g', -1, 1, 1, 1)
            """
        )

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.usage(now=100)
    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.reserve("bob", rows=1, id_bytes=1, now=101, expires_at=161)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT expires_at FROM snapshot_quota_buckets WHERE scope='g'"
        ).fetchone()[0] == -1
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_bucket_clock"
        ).fetchone()[0] == 0


def test_usage_fails_closed_on_non_integer_expiry_bucket(tmp_path):
    database = tmp_path / "corrupt-expiry.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reserve(store)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE snapshot_quota_buckets
            SET expires_at='not-an-integer'
            WHERE scope='g'
            """
        )

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.usage(now=100)


def test_hot_path_rejects_expiry_outside_bounded_ttl_domain(tmp_path):
    database = tmp_path / "out-of-domain-expiry.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reserve(store, now=100, ttl=60)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            INSERT INTO snapshot_quota_buckets
                (scope, expires_at, snapshots, rows, id_bytes)
            VALUES ('g', 1002, 1, 1, 1)
            """
        )

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.usage(now=100)

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.reserve("bob", rows=1, id_bytes=1, now=101, expires_at=161)
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT last_now FROM snapshot_bucket_clock WHERE singleton=1"
        ).fetchone()[0] == 100


def test_usage_fails_closed_on_zero_snapshot_bucket(tmp_path):
    database = tmp_path / "zero-snapshot.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reserve(store)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE snapshot_quota_buckets SET snapshots=0
            WHERE scope='g'
            """
        )

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.usage(now=100)


@pytest.mark.parametrize("scope", ["g", "p:alice"])
@pytest.mark.parametrize("delta", [-1, 1])
def test_consistency_audit_detects_plausible_bucket_counter_drift(
    tmp_path, scope, delta
):
    database = tmp_path / f"drift-{scope.replace(':', '-')}-{delta}.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reserve(store, "alice", rows=5, id_bytes=50)
    reserve(store, "alice", rows=7, id_bytes=70)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE snapshot_quota_buckets
            SET rows = rows + ?
            WHERE scope=? AND expires_at=160
            """,
            (delta, scope),
        )
        corrupted = connection.execute(
            """
            SELECT snapshots, rows, id_bytes FROM snapshot_quota_buckets
            WHERE scope=? AND expires_at=160
            """,
            (scope,),
        ).fetchone()

    # Both under-count and over-count remain superficially plausible.
    assert corrupted[0] == 2
    assert corrupted[1] > 0
    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.audit_consistency()

    # The audit is diagnostic only: it must not silently repair the ledger.
    with sqlite3.connect(database) as connection:
        unchanged = connection.execute(
            """
            SELECT snapshots, rows, id_bytes FROM snapshot_quota_buckets
            WHERE scope=? AND expires_at=160
            """,
            (scope,),
        ).fetchone()
    assert unchanged == corrupted


def test_consistency_audit_reports_exact_reservation_and_bucket_counts(tmp_path):
    database = tmp_path / "consistent-ledger.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reserve(store, "alice", rows=3, id_bytes=30, ttl=10)
    reserve(store, "alice", rows=4, id_bytes=40, ttl=20)
    reserve(store, "bob", rows=5, id_bytes=50, ttl=10)

    assert store.audit_consistency() == {"reservations": 3, "buckets": 4}


@pytest.mark.parametrize(
    ("table", "expiry"),
    [
        ("snapshot_bucket_reservations", -1),
        ("snapshot_bucket_reservations", "not-an-integer"),
        ("snapshot_quota_buckets", -1),
        ("snapshot_quota_buckets", "not-an-integer"),
    ],
)
def test_expiry_sweep_preserves_invalid_expiry_evidence(
    tmp_path, table, expiry
):
    database = tmp_path / f"invalid-expiry-{table}-{expiry}.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())

    # Simulate storage corruption that bypassed the table CHECK constraints.
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        if table == "snapshot_bucket_reservations":
            connection.execute(
                """
                INSERT INTO snapshot_bucket_reservations
                    (token, principal_id, rows, id_bytes, expires_at)
                VALUES ('corrupt-token', 'alice', 1, 1, ?)
                """,
                (expiry,),
            )
        else:
            connection.execute(
                """
                INSERT INTO snapshot_quota_buckets
                    (scope, expires_at, snapshots, rows, id_bytes)
                VALUES ('g', ?, 1, 1, 1)
                """,
                (expiry,),
            )

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.usage(now=100)
    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.reserve("bob", rows=1, id_bytes=1, now=101, expires_at=161)

    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            f"SELECT expires_at FROM {table}"
        ).fetchone()
        assert persisted == (expiry,)
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_bucket_clock"
        ).fetchone()[0] == 0


@pytest.mark.parametrize(
    ("column", "corrupt_value"),
    [
        ("principal_id", ""),
        ("principal_id", "ali\x00ce"),
        ("rows", -1),
        ("rows", "not-an-integer"),
        ("id_bytes", -1),
        ("id_bytes", "not-an-integer"),
    ],
)
def test_release_preserves_malformed_reservation_fields(
    tmp_path, column, corrupt_value
):
    database = tmp_path / f"release-corrupt-{column}-{corrupt_value}.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store)

    # Simulate damaged persisted state even where CHECK constraints exist.
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            f"UPDATE snapshot_bucket_reservations SET {column}=? WHERE token=?",
            (corrupt_value, reservation.token),
        )

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.release(reservation.token)

    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            """
            SELECT principal_id, rows, id_bytes, expires_at
            FROM snapshot_bucket_reservations WHERE token=?
            """,
            (reservation.token,),
        ).fetchone()
        assert persisted is not None
        assert persisted[("principal_id", "rows", "id_bytes", "expires_at").index(column)] == corrupt_value
        assert connection.execute(
            "SELECT snapshots, rows, id_bytes FROM snapshot_quota_buckets WHERE scope='g'"
        ).fetchone() == (1, 2, 20)


def test_release_and_audit_reject_coherent_out_of_domain_expiry(tmp_path):
    database = tmp_path / "out-of-domain-expiry.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store)
    invalid_expiry = 100 + MAX_TTL_SECONDS + 1

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE snapshot_bucket_reservations SET expires_at=? WHERE token=?",
            (invalid_expiry, reservation.token),
        )
        connection.execute(
            "UPDATE snapshot_quota_buckets SET expires_at=? WHERE expires_at=?",
            (invalid_expiry, reservation.expires_at),
        )
        connection.execute(
            "UPDATE snapshot_quota_bucket_guards SET expires_at=? WHERE expires_at=?",
            (invalid_expiry, reservation.expires_at),
        )
        before_reservations = connection.execute(
            "SELECT token, principal_id, rows, id_bytes, expires_at "
            "FROM snapshot_bucket_reservations"
        ).fetchall()
        before_buckets = connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope"
        ).fetchall()

    # Both ledgers agree with one another, but the reservation exceeds the
    # maximum TTL relative to the persisted logical clock.
    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.release(reservation.token)
    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.audit_consistency()

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT token, principal_id, rows, id_bytes, expires_at "
            "FROM snapshot_bucket_reservations"
        ).fetchall() == before_reservations
        assert connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope"
        ).fetchall() == before_buckets


def test_consistency_audit_rejects_nul_principal_without_mutation(tmp_path):
    database = tmp_path / "audit-nul-principal.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store, "alice")
    nul_principal = "ali\x00ce"

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE snapshot_bucket_reservations SET principal_id=? WHERE token=?",
            (nul_principal, reservation.token),
        )
        connection.execute(
            "UPDATE snapshot_quota_buckets SET scope=? WHERE scope=?",
            ("p:" + nul_principal, "p:alice"),
        )
        connection.execute(
            "UPDATE snapshot_quota_bucket_guards SET scope=? WHERE scope=?",
            ("p:" + nul_principal, "p:alice"),
        )
        before_reservations = connection.execute(
            "SELECT token, principal_id, rows, id_bytes, expires_at "
            "FROM snapshot_bucket_reservations"
        ).fetchall()
        before_buckets = connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope"
        ).fetchall()

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.audit_consistency()

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT token, principal_id, rows, id_bytes, expires_at "
            "FROM snapshot_bucket_reservations"
        ).fetchall() == before_reservations
        assert connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope"
        ).fetchall() == before_buckets


@pytest.mark.parametrize(
    ("scope", "column", "corrupt_value"),
    [
        ("g", "snapshots", 0),
        ("g", "snapshots", "not-an-integer"),
        ("g", "rows", 1),
        ("g", "rows", "not-an-integer"),
        ("g", "id_bytes", 1),
        ("g", "id_bytes", "not-an-integer"),
        ("p:alice", "snapshots", 0),
        ("p:alice", "snapshots", "not-an-integer"),
        ("p:alice", "rows", 1),
        ("p:alice", "rows", "not-an-integer"),
        ("p:alice", "id_bytes", 1),
        ("p:alice", "id_bytes", "not-an-integer"),
    ],
)
def test_release_rejects_malformed_or_insufficient_bucket_counters(
    tmp_path, scope, column, corrupt_value
):
    database = tmp_path / f"release-bucket-{scope}-{column}-{corrupt_value}.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store, "alice", rows=2, id_bytes=20)

    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            f"UPDATE snapshot_quota_buckets SET {column}=? "
            "WHERE scope=? AND expires_at=?",
            (corrupt_value, scope, reservation.expires_at),
        )
        before = connection.execute(
            """SELECT scope, snapshots, rows, id_bytes
               FROM snapshot_quota_buckets ORDER BY scope"""
        ).fetchall()

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.release(reservation.token)

    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            "SELECT token FROM snapshot_bucket_reservations WHERE token=?",
            (reservation.token,),
        ).fetchone()
        after = connection.execute(
            """SELECT scope, snapshots, rows, id_bytes
               FROM snapshot_quota_buckets ORDER BY scope"""
        ).fetchall()
    assert persisted == (reservation.token,)
    assert after == before


def test_expiry_corruption_checks_use_compact_partial_indexes(tmp_path):
    database = tmp_path / "expiry-index-plan.sqlite3"
    SQLiteExpiryBucketAdmission(database, limits())

    with sqlite3.connect(database) as connection:
        reservation_plan = " ".join(
            row[3]
            for row in connection.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT 1 FROM snapshot_bucket_reservations
                WHERE typeof(expires_at) != 'integer' OR expires_at < 0
                LIMIT 1
                """
            )
        )
        bucket_plan = " ".join(
            row[3]
            for row in connection.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT 1 FROM snapshot_quota_buckets
                WHERE typeof(expires_at) != 'integer' OR expires_at < 0
                LIMIT 1
                """
            )
        )

    assert "idx_snapshot_bucket_reservation_invalid_expiry" in reservation_plan
    assert "idx_snapshot_quota_bucket_invalid_expiry" in bucket_plan


@pytest.mark.parametrize(
    ("column", "corrupt_value"),
    [
        ("principal_id", ""),
        ("principal_id", "x" * 257),
        ("principal_id", "alice" + chr(0) + "hidden"),
        ("rows", -1),
        ("rows", "not-an-integer"),
        ("id_bytes", -1),
        ("id_bytes", "not-an-integer"),
    ],
)
def test_expiry_sweep_preserves_malformed_reservation_payload(
    tmp_path, column, corrupt_value
):
    database = tmp_path / f"invalid-payload-{column}.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store)

    # Simulate CHECK-bypassed or otherwise malformed persisted state.
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            f"UPDATE snapshot_bucket_reservations SET {column}=? WHERE token=?",
            (corrupt_value, reservation.token),
        )

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.usage(now=200)
    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.reserve("bob", rows=1, id_bytes=1, now=201, expires_at=261)

    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            f"SELECT {column} FROM snapshot_bucket_reservations WHERE token=?",
            (reservation.token,),
        ).fetchone()
        assert persisted == (corrupt_value,)
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_bucket_clock"
        ).fetchone()[0] == 0


def test_invalid_reservation_payload_probe_uses_partial_index(tmp_path):
    database = tmp_path / "invalid-payload-plan.sqlite3"
    SQLiteExpiryBucketAdmission(database, limits())

    with sqlite3.connect(database) as connection:
        plan = connection.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT 1 FROM snapshot_bucket_reservations
            WHERE typeof(principal_id) != 'text' OR principal_id = ''
               OR length(principal_id) > 256 OR instr(principal_id, char(0)) > 0
               OR typeof(rows) != 'integer' OR rows < 0
               OR typeof(id_bytes) != 'integer' OR id_bytes < 0
            LIMIT 1
            """
        ).fetchall()

    assert any(
        "idx_snapshot_bucket_reservation_invalid_payload" in row[3]
        for row in plan
    )


@pytest.mark.parametrize("scope", ["g", "p:alice"])
def test_ttl_purge_rejects_bucket_expiry_moved_before_live_reservation(
    tmp_path, scope
):
    database = tmp_path / f"early-bucket-expiry-{scope.replace(':', '-')}.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store, "alice", now=100, ttl=60)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE snapshot_quota_buckets
            SET expires_at=99
            WHERE scope=? AND expires_at=?
            """,
            (scope, reservation.expires_at),
        )

    for operation in (
        lambda: store.usage(now=101),
        lambda: store.reserve("bob", rows=1, id_bytes=1, now=101, expires_at=161),
    ):
        with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
            operation()

    with sqlite3.connect(database) as connection:
        persisted_reservation = connection.execute(
            """
            SELECT expires_at FROM snapshot_bucket_reservations WHERE token=?
            """,
            (reservation.token,),
        ).fetchone()
        persisted_bucket = connection.execute(
            """
            SELECT expires_at FROM snapshot_quota_buckets WHERE scope=?
            """,
            (scope,),
        ).fetchone()
        persisted_guard = connection.execute(
            """
            SELECT expires_at, snapshots, rows, id_bytes
            FROM snapshot_quota_bucket_guards WHERE scope=?
            """,
            (scope,),
        ).fetchone()
        last_now = connection.execute(
            "SELECT last_now FROM snapshot_bucket_clock WHERE singleton=1"
        ).fetchone()[0]

    assert persisted_reservation == (160,)
    assert persisted_bucket == (99,)
    # The mismatch must not partially purge the untouched shadow ledger.
    assert persisted_guard == (160, 1, 1, 16)
    # Failed operations must roll back the attempted logical-clock advance.
    assert last_now == 100


def test_active_scope_relabel_is_rejected_by_bounded_usage_and_reserve(tmp_path):
    """The shadow ledger detects a missing/relabelled primary bucket in O(TTL)."""
    database = tmp_path / "active-scope-relabel.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits(global_snapshots=1))
    reservation = reserve(store, "alice", rows=5, id_bytes=50)

    # Simulate external corruption of only the primary ledger. The independently
    # maintained guard retains the expected scope/expiry/counters.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE snapshot_quota_buckets SET scope='p:ghost'
            WHERE scope='g' AND expires_at=?
            """,
            (reservation.expires_at,),
        )
        before_reservations = connection.execute(
            "SELECT token, principal_id, rows, id_bytes, expires_at "
            "FROM snapshot_bucket_reservations"
        ).fetchall()
        before_buckets = connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope"
        ).fetchall()
        before_guards = connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_bucket_guards ORDER BY scope"
        ).fetchall()

    for operation in (
        lambda: store.usage(now=100),
        lambda: store.reserve("bob", rows=1, id_bytes=1, now=101, expires_at=161),
    ):
        with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
            operation()

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT token, principal_id, rows, id_bytes, expires_at "
            "FROM snapshot_bucket_reservations"
        ).fetchall() == before_reservations
        assert connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope"
        ).fetchall() == before_buckets
        assert connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_bucket_guards ORDER BY scope"
        ).fetchall() == before_guards
        assert connection.execute(
            "SELECT last_now FROM snapshot_bucket_clock WHERE singleton=1"
        ).fetchone()[0] == 100

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.audit_consistency()


@pytest.mark.parametrize(
    ("scope", "column"),
    [
        ("g", "rows"),
        ("g", "id_bytes"),
        ("p:alice", "rows"),
        ("p:alice", "id_bytes"),
    ],
)
def test_release_rejects_residual_counters_on_final_bucket_reservation(
    tmp_path, scope, column
):
    database = tmp_path / f"release-residual-{scope.replace(':', '-')}-{column}.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store, "alice", rows=2, id_bytes=20)

    with sqlite3.connect(database) as connection:
        connection.execute(
            f"UPDATE snapshot_quota_buckets SET {column}={column} + 1 "
            "WHERE scope=? AND expires_at=?",
            (scope, reservation.expires_at),
        )
        before = connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope"
        ).fetchall()

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.release(reservation.token)

    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            "SELECT token FROM snapshot_bucket_reservations"
        ).fetchall()
        after = connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope"
        ).fetchall()

    assert persisted == [(reservation.token,)]
    assert after == before

def test_ttl_purge_rejects_bucket_expiry_moved_after_live_reservation(tmp_path):
    """A bucket moved later must not outlive its already-expired reservation."""
    database = tmp_path / "late-bucket-expiry.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store, "alice", now=100, ttl=60)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE snapshot_quota_buckets
            SET expires_at=200
            WHERE scope='g' AND expires_at=?
            """,
            (reservation.expires_at,),
        )

    for operation in (
        lambda: store.usage(now=170),
        lambda: store.reserve("bob", rows=1, id_bytes=1, now=170, expires_at=230),
    ):
        with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
            operation()

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT expires_at FROM snapshot_bucket_reservations WHERE token=?",
            (reservation.token,),
        ).fetchone() == (160,)
        assert connection.execute(
            "SELECT expires_at FROM snapshot_quota_buckets WHERE scope='g'"
        ).fetchone() == (200,)
        assert connection.execute(
            "SELECT expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_bucket_guards WHERE scope='g'"
        ).fetchone() == (160, 1, 2, 20)
        assert connection.execute(
            "SELECT last_now FROM snapshot_bucket_clock WHERE singleton=1"
        ).fetchone() == 100


@pytest.mark.parametrize("operation", ["usage", "reserve"])
def test_malformed_persisted_clock_fails_closed_without_mutation(tmp_path, operation):
    database = tmp_path / f"malformed-clock-{operation}.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store, now=100, ttl=60)

    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA ignore_check_constraints=ON")
        connection.execute(
            "UPDATE snapshot_bucket_clock SET last_now='not-an-integer' WHERE singleton=1"
        )
        before_reservations = connection.execute(
            "SELECT token, principal_id, rows, id_bytes, expires_at "
            "FROM snapshot_bucket_reservations ORDER BY token"
        ).fetchall()
        before_primary = connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope, expires_at"
        ).fetchall()
        before_guard = connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_bucket_guards ORDER BY scope, expires_at"
        ).fetchall()

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        if operation == "usage":
            store.usage(now=101)
        else:
            reserve(store, now=101)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT last_now FROM snapshot_bucket_clock WHERE singleton=1"
        ).fetchone()[0] == "not-an-integer"
        assert connection.execute(
            "SELECT token, principal_id, rows, id_bytes, expires_at "
            "FROM snapshot_bucket_reservations ORDER BY token"
        ).fetchall() == before_reservations
        assert connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_buckets ORDER BY scope, expires_at"
        ).fetchall() == before_primary
        assert connection.execute(
            "SELECT scope, expires_at, snapshots, rows, id_bytes "
            "FROM snapshot_quota_bucket_guards ORDER BY scope, expires_at"
        ).fetchall() == before_guard


def test_consistency_audit_detects_correlated_primary_and_guard_under_count(tmp_path):
    database = tmp_path / "correlated-bucket-drift.sqlite3"
    store = SQLiteExpiryBucketAdmission(database, limits())
    reserve(store, "alice", rows=5, id_bytes=50)
    reserve(store, "alice", rows=7, id_bytes=70)

    # Simulate a coordinated storage fault: both aggregate copies agree with
    # each other, but both omit one still-live reservation. The bounded hot
    # path compares these copies; only the full reservation-derived audit can
    # detect that their shared value is wrong.
    with sqlite3.connect(database) as connection:
        for table in (
            "snapshot_quota_buckets",
            "snapshot_quota_bucket_guards",
        ):
            connection.execute(
                f"""
                UPDATE {table}
                SET snapshots=1, rows=5, id_bytes=50
                WHERE scope IN ('g', 'p:alice') AND expires_at=160
                """
            )

    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.audit_consistency()

    # The audit is diagnostic and must not repair either copy or reservations.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_bucket_reservations"
        ).fetchone()[0] == 2
        for table in (
            "snapshot_quota_buckets",
            "snapshot_quota_bucket_guards",
        ):
            rows = connection.execute(
                f"""
                SELECT scope, snapshots, rows, id_bytes
                FROM {table} WHERE expires_at=160 ORDER BY scope
                """
            ).fetchall()
            assert rows == [("g", 1, 5, 50), ("p:alice", 1, 5, 50)]



def test_correlated_bucket_under_count_can_over_admit_before_full_audit(tmp_path):
    """Pin the explicit limitation: equal aggregate copies are not a trust anchor."""
    database = tmp_path / "correlated-over-admission.sqlite3"
    store = SQLiteExpiryBucketAdmission(
        database, limits(global_snapshots=2, principal_snapshots=2_000)
    )
    reserve(store, "alice", rows=5, id_bytes=50)
    reserve(store, "alice", rows=7, id_bytes=70)

    # A coordinated fault changes both global aggregates identically. The
    # bounded admission path sees one active snapshot although two reservations
    # remain in the source-of-truth table.
    with sqlite3.connect(database) as connection:
        for table in (
            "snapshot_quota_buckets",
            "snapshot_quota_bucket_guards",
        ):
            connection.execute(
                f"""
                UPDATE {table}
                SET snapshots=1, rows=5, id_bytes=50
                WHERE scope='g' AND expires_at=160
                """
            )

    # This acceptance is intentionally asserted as a threat-model boundary,
    # not as desired behavior: a third live reservation exceeds the configured
    # global limit of two. A production admission path must not rely on these
    # two correlated aggregate copies as its sole integrity authority.
    accepted = reserve(store, "bob", rows=1, id_bytes=10)
    assert accepted.principal_id == "bob"

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_bucket_reservations"
        ).fetchone()[0] == 3

    # The explicit source-of-truth audit detects the over-admission state but
    # does not repair it. This prototype remains research-only.
    with pytest.raises(ValueError, match="corrupt_bucket_ledger"):
        store.audit_consistency()
