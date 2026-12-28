"""Subprocess crash/reopen probes for TTL-bucket SQLite transactions."""

import sqlite3
import subprocess
import sys
import textwrap

import pytest

from benchmarks.prototype_sqlite_expiry_bucket_admission import (
    BucketLimits,
    SQLiteExpiryBucketAdmission,
)


def limits():
    return BucketLimits(
        global_snapshots=20,
        principal_snapshots=20,
        global_rows=1_000,
        principal_rows=1_000,
        global_id_bytes=10_000,
        principal_id_bytes=10_000,
    )


def reserve(store, principal="alice", *, now=100, ttl=10):
    return store.reserve(
        principal, rows=2, id_bytes=20, now=now, expires_at=now + ttl
    )


def ledger_snapshot(database):
    with sqlite3.connect(database) as connection:
        result = {}
        for table, order in (
            ("snapshot_bucket_reservations", "token"),
            ("snapshot_quota_buckets", "scope, expires_at"),
            ("snapshot_quota_bucket_guards", "scope, expires_at"),
            ("snapshot_bucket_clock", "singleton"),
        ):
            result[table] = connection.execute(
                f"SELECT * FROM {table} ORDER BY {order}"
            ).fetchall()
        return result


def crash_worker(database, operation, token=""):
    script = textwrap.dedent(
        """
        import os
        import sys

        from benchmarks.prototype_sqlite_expiry_bucket_admission import (
            BucketLimits,
            SQLiteExpiryBucketAdmission,
        )

        database, operation, token = sys.argv[1:4]
        limits = BucketLimits(
            global_snapshots=20,
            principal_snapshots=20,
            global_rows=1000,
            principal_rows=1000,
            global_id_bytes=10000,
            principal_id_bytes=10000,
        )
        store = SQLiteExpiryBucketAdmission(database, limits)
        original_connect = store._connect

        def connect_with_crashpoint():
            connection = original_connect()
            connection.create_function("crash_now", 0, lambda: os._exit(73))
            return connection

        store._connect = connect_with_crashpoint
        if operation == "reserve":
            store.reserve("bob", rows=3, id_bytes=30, now=100, expires_at=160)
        elif operation == "release":
            store.release(token)
        elif operation == "expire":
            store.usage(now=110)
        else:
            raise AssertionError("unknown operation")
        raise AssertionError("crash trigger did not fire")
        """
    )
    return subprocess.run(
        [sys.executable, "-c", script, str(database), operation, token],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


@pytest.mark.parametrize(
    ("operation", "trigger_event", "seed"),
    [
        ("reserve", "INSERT", False),
        ("release", "UPDATE", True),
        ("expire", "DELETE", True),
    ],
)
@pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])
def test_process_death_mid_transaction_recovers_atomic_ledger(
    tmp_path, operation, trigger_event, seed, journal_mode
):
    database = tmp_path / f"crash-{operation}-{journal_mode}.sqlite3"
    with sqlite3.connect(database) as connection:
        selected_mode = connection.execute(
            f"PRAGMA journal_mode={journal_mode}"
        ).fetchone()[0]
    assert selected_mode.lower() == journal_mode.lower()

    store = SQLiteExpiryBucketAdmission(database, limits())
    reservation = reserve(store) if seed else None
    before = ledger_snapshot(database)

    with sqlite3.connect(database) as connection:
        connection.execute(
            f"""
            CREATE TRIGGER terminate_mid_transaction
            BEFORE {trigger_event} ON snapshot_quota_buckets
            BEGIN
                SELECT crash_now();
            END
            """
        )

    token = reservation.token if reservation is not None else ""
    result = crash_worker(database, operation, token)
    assert result.returncode == 73, result.stderr

    # Reopening through a fresh connection must expose the complete pre-crash
    # state: no partial reservation, primary bucket, guard bucket, or clock.
    assert ledger_snapshot(database) == before

    # Remove the crash-only trigger before exercising normal post-recovery work.
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER terminate_mid_transaction")

    recovered = SQLiteExpiryBucketAdmission(database, limits())
    if operation == "expire":
        assert recovered.usage(now=110) == {
            "snapshots": 0,
            "rows": 0,
            "id_bytes": 0,
        }
        assert recovered.audit_consistency() == {"reservations": 0, "buckets": 0}
    elif operation == "reserve":
        assert recovered.usage(now=100) == {
            "snapshots": 0,
            "rows": 0,
            "id_bytes": 0,
        }
    else:
        assert recovered.usage(now=100) == {
            "snapshots": 1,
            "rows": 2,
            "id_bytes": 20,
        }
        assert recovered.release(reservation.token) is True
