from __future__ import annotations

import multiprocessing
import sqlite3

from research_prototypes.external_quota_authority import (
    QuotaExceeded,
    SQLiteQuotaAuthority,
)


def _hold_many(database: str, worker: int, barrier, results) -> None:
    authority = SQLiteQuotaAuthority(database, {"global": 12})
    admitted = rejected = 0
    barrier.wait(timeout=10)
    for index in range(10):
        try:
            authority.hold(f"{worker}:{index}", "global", 2)
            admitted += 1
        except QuotaExceeded:
            rejected += 1
    results.put((admitted, rejected))


def _hold_same(database: str, barrier, results) -> None:
    authority = SQLiteQuotaAuthority(database, {"global": 12})
    barrier.wait(timeout=10)
    results.put(authority.hold("one-global-key", "global", 4)["reservation_id"])


def test_cross_process_unique_holds_never_over_admit(tmp_path):
    database = str(tmp_path / "authority.sqlite")
    SQLiteQuotaAuthority(database, {"global": 12})
    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(4), context.Queue()
    workers = [
        context.Process(target=_hold_many, args=(database, index, barrier, results))
        for index in range(4)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(20)
        assert worker.exitcode == 0
    outcomes = [results.get(timeout=2) for _ in workers]
    authority = SQLiteQuotaAuthority(database, {"global": 12})
    assert authority.used("global") == 12
    assert sum(admitted for admitted, _ in outcomes) == 6
    assert sum(rejected for _, rejected in outcomes) == 34
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM reservations").fetchone()[0] == 6


def test_cross_process_same_key_replay_creates_one_reservation(tmp_path):
    database = str(tmp_path / "authority.sqlite")
    SQLiteQuotaAuthority(database, {"global": 12})
    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(6), context.Queue()
    workers = [
        context.Process(target=_hold_same, args=(database, barrier, results))
        for _ in range(6)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(20)
        assert worker.exitcode == 0
    reservation_ids = [results.get(timeout=2) for _ in workers]
    authority = SQLiteQuotaAuthority(database, {"global": 12})
    assert len(set(reservation_ids)) == 1
    assert authority.used("global") == 4
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM reservations").fetchone()[0] == 1
