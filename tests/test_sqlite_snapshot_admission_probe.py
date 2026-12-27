"""Contract tests for the transactional SQLite snapshot admission prototype."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import get_context
from threading import Barrier

import pytest

from benchmarks.benchmark_sqlite_snapshot_admission import run_benchmark
from benchmarks.prototype_sqlite_snapshot_admission import (
    MAX_SQLITE_INTEGER,
    QuotaExceeded,
    QuotaLimits,
    SQLiteSnapshotAdmission,
)


def limits(**overrides):
    values = {
        "global_snapshots": 20,
        "principal_snapshots": 5,
        "global_rows": 10_000,
        "principal_rows": 5_000,
        "global_id_bytes": 1_000_000,
        "principal_id_bytes": 500_000,
    }
    values.update(overrides)
    return QuotaLimits(**values)


def reserve(store, principal="alice", *, rows=10, id_bytes=100, now=100):
    return store.reserve(
        principal, rows=rows, id_bytes=id_bytes, now=now, expires_at=now + 60
    )


def test_shared_database_rejects_mismatched_quota_policy(tmp_path):
    database = tmp_path / "policy.sqlite3"
    configured = limits(principal_snapshots=5)
    SQLiteSnapshotAdmission(database, configured)

    with pytest.raises(ValueError, match="quota_policy_mismatch"):
        SQLiteSnapshotAdmission(database, limits(principal_snapshots=6))

    # A fresh instance with the original policy remains usable.
    reopened = SQLiteSnapshotAdmission(database, configured)
    reservation = reserve(reopened)
    assert reopened.usage(now=100)["snapshots"] == 1
    assert reopened.release(reservation.token) is True


def test_reservations_are_visible_across_independent_store_instances(tmp_path):
    database = tmp_path / "admission.sqlite3"
    first = SQLiteSnapshotAdmission(database, limits())
    second = SQLiteSnapshotAdmission(database, limits())

    reservation = reserve(first)
    assert second.usage(now=100) == {"snapshots": 1, "rows": 10, "id_bytes": 100}
    assert second.release(reservation.token) is True
    assert first.release(reservation.token) is False
    assert first.usage(now=100) == {"snapshots": 0, "rows": 0, "id_bytes": 0}


def test_transactional_admission_cannot_overbook_across_connections(tmp_path):
    database = tmp_path / "concurrent.sqlite3"
    limits_for_test = limits(principal_snapshots=5)
    stores = [SQLiteSnapshotAdmission(database, limits_for_test) for _ in range(32)]
    barrier = Barrier(len(stores))

    def attempt(store):
        barrier.wait()
        try:
            reserve(store)
        except QuotaExceeded:
            return False
        return True

    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        accepted = list(pool.map(attempt, stores))

    assert sum(accepted) == 5
    assert stores[0].usage(now=100) == {
        "snapshots": 5,
        "rows": 50,
        "id_bytes": 500,
    }


def _reserve_from_independent_process(database, barrier, result_queue):
    """Compete for the same SQLite quota from a separate OS process."""
    store = SQLiteSnapshotAdmission(
        database,
        limits(principal_snapshots=3),
    )
    barrier.wait(timeout=20)
    try:
        reserve(store)
    except QuotaExceeded:
        result_queue.put(False)
    else:
        result_queue.put(True)


def test_transactional_admission_cannot_overbook_across_processes(tmp_path):
    database = tmp_path / "multiprocess.sqlite3"
    context = get_context("spawn")
    worker_count = 8
    barrier = context.Barrier(worker_count)
    results = context.Queue()
    processes = [
        context.Process(
            target=_reserve_from_independent_process,
            args=(str(database), barrier, results),
        )
        for _ in range(worker_count)
    ]

    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=30)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
            pytest.fail("admission_worker_timeout")
        assert process.exitcode == 0

    accepted = [results.get(timeout=5) for _ in processes]
    assert sum(accepted) == 3
    observer = SQLiteSnapshotAdmission(database, limits(principal_snapshots=3))
    assert observer.usage(now=100) == {
        "snapshots": 3,
        "rows": 30,
        "id_bytes": 300,
    }


def test_global_and_principal_byte_quotas_are_enforced(tmp_path):
    store = SQLiteSnapshotAdmission(
        tmp_path / "quotas.sqlite3",
        limits(global_id_bytes=250, principal_id_bytes=150),
    )
    reserve(store, "alice", id_bytes=100)
    with pytest.raises(QuotaExceeded, match="principal_id_bytes"):
        reserve(store, "alice", id_bytes=51)
    reserve(store, "bob", id_bytes=100)
    with pytest.raises(QuotaExceeded, match="global_id_bytes"):
        reserve(store, "carol", id_bytes=51)


def test_expiry_reclamation_is_transactional_and_reusable(tmp_path):
    store = SQLiteSnapshotAdmission(
        tmp_path / "expiry.sqlite3", limits(principal_snapshots=1)
    )
    reserve(store, now=100)
    replacement = store.reserve(
        "alice", rows=4, id_bytes=40, now=160, expires_at=220
    )
    assert replacement.expires_at == 220
    assert store.usage(now=160) == {"snapshots": 1, "rows": 4, "id_bytes": 40}


def test_reservation_survives_store_reconstruction_and_release_is_idempotent(tmp_path):
    database = tmp_path / "durable.sqlite3"
    first = SQLiteSnapshotAdmission(database, limits())
    reservation = reserve(first)
    reopened = SQLiteSnapshotAdmission(database, limits())
    assert reopened.usage(now=100)["snapshots"] == 1
    assert reopened.release(reservation.token) is True
    assert reopened.release(reservation.token) is False


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"principal_id": "", "rows": 1, "id_bytes": 1, "now": 1, "expires_at": 2}, "principal"),
        ({"principal_id": "alice", "rows": True, "id_bytes": 1, "now": 1, "expires_at": 2}, "rows"),
        ({"principal_id": "alice", "rows": 1, "id_bytes": -1, "now": 1, "expires_at": 2}, "id_bytes"),
        ({"principal_id": "alice", "rows": 1, "id_bytes": 1, "now": 2, "expires_at": 2}, "expiry"),
        ({"principal_id": "alice", "rows": 1, "id_bytes": 1, "now": 1, "expires_at": 902}, "expiry"),
        ({"principal_id": "alice", "rows": MAX_SQLITE_INTEGER + 1, "id_bytes": 1, "now": 1, "expires_at": 2}, "rows"),
        ({"principal_id": "alice", "rows": 1, "id_bytes": MAX_SQLITE_INTEGER + 1, "now": 1, "expires_at": 2}, "id_bytes"),
        ({"principal_id": "alice", "rows": 1, "id_bytes": 1, "now": 1, "expires_at": MAX_SQLITE_INTEGER + 1}, "expires_at"),
    ],
)
def test_invalid_reservation_inputs_fail_closed(tmp_path, kwargs, message):
    store = SQLiteSnapshotAdmission(tmp_path / "invalid.sqlite3", limits())
    with pytest.raises(ValueError, match=message):
        store.reserve(**kwargs)


@pytest.mark.parametrize(
    "timeout",
    [float("nan"), float("inf"), float("-inf"), 10**1000, True, "5"],
)
def test_invalid_sqlite_timeout_is_rejected(tmp_path, timeout):
    with pytest.raises(ValueError, match="invalid_timeout"):
        SQLiteSnapshotAdmission(tmp_path / "timeout.sqlite3", limits(), timeout=timeout)


def test_quota_limits_must_fit_sqlite_integer_storage():
    with pytest.raises(ValueError, match="invalid_global_rows"):
        limits(global_rows=MAX_SQLITE_INTEGER + 1)


@pytest.mark.parametrize("now", [-1, MAX_SQLITE_INTEGER + 1, True])
def test_usage_rejects_invalid_or_unstorable_clock_values(tmp_path, now):
    store = SQLiteSnapshotAdmission(tmp_path / "usage-clock.sqlite3", limits())
    with pytest.raises(ValueError, match="invalid_now"):
        store.usage(now=now)


@pytest.mark.parametrize(("ttl", "accepted"), [(900, True), (901, False), (0, False)])
def test_reservation_ttl_boundary_is_exact(tmp_path, ttl, accepted):
    store = SQLiteSnapshotAdmission(tmp_path / "ttl-boundary.sqlite3", limits())
    if accepted:
        reservation = store.reserve(
            "alice", rows=1, id_bytes=1, now=100, expires_at=100 + ttl
        )
        assert reservation.expires_at == 100 + ttl
    else:
        with pytest.raises(ValueError, match="invalid_expiry"):
            store.reserve(
                "alice", rows=1, id_bytes=1, now=100, expires_at=100 + ttl
            )



def test_reservation_aggregate_integer_overflow_fails_closed(tmp_path):
    database = tmp_path / "aggregate-overflow.sqlite3"
    configured = limits(
        global_rows=MAX_SQLITE_INTEGER,
        principal_rows=MAX_SQLITE_INTEGER,
    )
    store = SQLiteSnapshotAdmission(database, configured)
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """
            INSERT INTO snapshot_admission_reservations
                (token, principal_id, rows, id_bytes, expires_at)
            VALUES (?, ?, ?, 0, 500)
            """,
            [
                ("seed-a", "alice", MAX_SQLITE_INTEGER // 2 + 1),
                ("seed-b", "alice", MAX_SQLITE_INTEGER // 2 + 1),
            ],
        )

    with pytest.raises(QuotaExceeded, match="aggregate_usage_overflow"):
        store.reserve("alice", rows=0, id_bytes=0, now=100, expires_at=160)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM snapshot_admission_reservations"
        ).fetchone()[0] == 2


def test_contention_benchmark_uses_one_shared_quota_policy_and_reaps_workers():
    report = run_benchmark(workers=2, operations=1, timeout=5.0, journal_mode="delete")

    assert report["result"] == "PASS"
    assert report["accepted_reservations"] == 2
    assert report["process_exit_codes"] == [0, 0]
    assert report["missing_worker_results"] == 0

@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"workers": 0}, "invalid_workers"),
        ({"workers": 33}, "invalid_workers"),
        ({"workers": True}, "invalid_workers"),
        ({"operations": 0}, "invalid_operations"),
        ({"operations": 10_001}, "invalid_operations"),
        ({"operations": True}, "invalid_operations"),
        ({"timeout": float("nan")}, "invalid_timeout"),
        ({"timeout": float("inf")}, "invalid_timeout"),
        ({"timeout": 10**1000}, "invalid_timeout"),
        ({"timeout": True}, "invalid_timeout"),
        ({"journal_mode": "wal; DROP TABLE snapshot_admission_reservations"}, "invalid_journal_mode"),
        ({"journal_mode": "memory"}, "invalid_journal_mode"),
    ],
)
def test_contention_benchmark_rejects_invalid_direct_call_arguments(kwargs, message):
    arguments = {
        "workers": 1,
        "operations": 1,
        "timeout": 5.0,
        "journal_mode": "delete",
    }
    arguments.update(kwargs)
    with pytest.raises(ValueError, match=message):
        run_benchmark(**arguments)


@pytest.mark.parametrize("field", ["rows", "id_bytes"])
def test_usage_reports_exact_totals_beyond_signed_sqlite_integer(tmp_path, field):
    database = tmp_path / f"usage-overflow-{field}.sqlite3"
    configured = limits(
        global_rows=MAX_SQLITE_INTEGER,
        principal_rows=MAX_SQLITE_INTEGER,
        global_id_bytes=MAX_SQLITE_INTEGER,
        principal_id_bytes=MAX_SQLITE_INTEGER,
    )
    store = SQLiteSnapshotAdmission(database, configured)
    half_plus_one = MAX_SQLITE_INTEGER // 2 + 1
    rows = half_plus_one if field == "rows" else 0
    id_bytes = half_plus_one if field == "id_bytes" else 0
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """
            INSERT INTO snapshot_admission_reservations
                (token, principal_id, rows, id_bytes, expires_at)
            VALUES (?, ?, ?, ?, 500)
            """,
            [
                ("seed-a", "alice", rows, id_bytes),
                ("seed-b", "alice", rows, id_bytes),
            ],
        )

    usage = store.usage(now=100)
    assert usage == {
        "snapshots": 2,
        "rows": half_plus_one * 2 if field == "rows" else 0,
        "id_bytes": half_plus_one * 2 if field == "id_bytes" else 0,
    }

    with pytest.raises(QuotaExceeded, match="aggregate_usage_overflow"):
        store.reserve("alice", rows=0, id_bytes=0, now=100, expires_at=160)
