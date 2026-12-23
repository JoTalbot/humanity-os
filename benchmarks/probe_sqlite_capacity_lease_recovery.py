"""Synthetic SQLite lease/fencing probe for crash-recoverable capacity slots.

Research-only: does not import HUMANITY OS or contact a provider.
"""
from __future__ import annotations

import multiprocessing as mp
import sqlite3
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path


class LeaseRegistry:
    def __init__(
        self,
        path: str,
        capacity: int,
        lease_seconds: float = 0.5,
        *,
        before_begin_immediate: Callable[[], None] | None = None,
    ) -> None:
        self.path = path
        self.lease_seconds = lease_seconds
        self.before_begin_immediate = before_begin_immediate
        with closing(self._connect()) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS slots "
                "(slot INTEGER PRIMARY KEY, generation INTEGER NOT NULL DEFAULT 0)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS leases "
                "(slot INTEGER PRIMARY KEY REFERENCES slots(slot), "
                "owner TEXT NOT NULL, token INTEGER NOT NULL, expires_at REAL NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO slots(slot) VALUES (?)",
                ((slot,) for slot in range(capacity)),
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
        db.execute("PRAGMA busy_timeout=5000")
        return db

    @contextmanager
    def _write_transaction(self) -> Iterator[tuple[sqlite3.Connection, float]]:
        """Serialize a write and measure lease time only after the lock is held."""
        db = self._connect()
        try:
            if self.before_begin_immediate is not None:
                self.before_begin_immediate()
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            yield db, now
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def acquire(self, owner: str) -> tuple[int, int] | None:
        with self._write_transaction() as (db, now):
            db.execute("DELETE FROM leases WHERE expires_at <= ?", (now,))
            row = db.execute(
                "SELECT s.slot, s.generation FROM slots AS s "
                "LEFT JOIN leases AS l ON l.slot = s.slot "
                "WHERE l.slot IS NULL ORDER BY s.slot LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            slot, generation = row
            token = generation + 1
            db.execute("UPDATE slots SET generation = ? WHERE slot = ?", (token, slot))
            db.execute(
                "INSERT INTO leases(slot, owner, token, expires_at) VALUES (?, ?, ?, ?)",
                (slot, owner, token, now + self.lease_seconds),
            )
            return int(slot), int(token)

    def renew(self, owner: str, lease: tuple[int, int]) -> bool:
        slot, token = lease
        with self._write_transaction() as (db, now):
            cursor = db.execute(
                "UPDATE leases SET expires_at = ? "
                "WHERE slot = ? AND owner = ? AND token = ? AND expires_at > ?",
                (now + self.lease_seconds, slot, owner, token, now),
            )
            return cursor.rowcount == 1

    def release(self, owner: str, lease: tuple[int, int]) -> bool:
        slot, token = lease
        with self._write_transaction() as (db, now):
            cursor = db.execute(
                "DELETE FROM leases "
                "WHERE slot = ? AND owner = ? AND token = ? AND expires_at > ?",
                (slot, owner, token, now),
            )
            return cursor.rowcount == 1


def hold_lease(path: str, acquired: mp.synchronize.Event, output: mp.Queue) -> None:
    lease = LeaseRegistry(path, capacity=1, lease_seconds=0.5).acquire("doomed-worker")
    if lease is None:
        raise RuntimeError("worker could not acquire initial lease")
    output.put(lease)
    acquired.set()
    while True:
        time.sleep(1)


def verify_lock_wait_preserves_full_ttl(db_path: str) -> None:
    begin_attempted = threading.Event()
    registry = LeaseRegistry(
        db_path,
        capacity=1,
        lease_seconds=0.5,
        before_begin_immediate=begin_attempted.set,
    )
    lock_holder = sqlite3.connect(db_path, timeout=5.0, isolation_level=None)
    lock_holder.execute("BEGIN IMMEDIATE")
    acquired: list[tuple[int, int] | None] = []
    errors: list[BaseException] = []

    def acquire_while_locked() -> None:
        try:
            acquired.append(registry.acquire("lock-wait-owner"))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=acquire_while_locked, daemon=True)
    try:
        thread.start()
        if not begin_attempted.wait(2):
            raise RuntimeError("acquire did not reach the BEGIN IMMEDIATE boundary")
        # The hook runs synchronously in the contender immediately before its
        # blocking SQLite call, eliminating the former scheduler/sleep race.
        time.sleep(0.65)
        lock_holder.execute("COMMIT")
        thread.join(5)
        if thread.is_alive():
            raise RuntimeError("contending acquire did not finish after lock release")
        if errors:
            raise RuntimeError("contending acquire failed") from errors[0]
        if len(acquired) != 1 or acquired[0] is None:
            raise AssertionError("contending acquire did not obtain a lease")

        replacement = registry.acquire("must-not-steal-lock-wait-lease")
        if replacement is not None:
            raise AssertionError("lock wait consumed the new lease TTL before it was created")
        if not registry.release("lock-wait-owner", acquired[0]):
            raise AssertionError("lock-wait owner could not release its lease")
        print("lock_wait_seconds>=0.65; immediate_reassignment=False")
        print("PASS: lease TTL starts after the write lock is acquired")
    finally:
        if lock_holder.in_transaction:
            lock_holder.execute("ROLLBACK")
        lock_holder.close()
        if thread.is_alive():
            thread.join(5)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-lease-probe-") as tmp:
        db_path = str(Path(tmp) / "leases.sqlite3")
        registry = LeaseRegistry(db_path, capacity=1, lease_seconds=0.5)
        ctx = mp.get_context("spawn")
        acquired = ctx.Event()
        output = ctx.Queue()
        worker = ctx.Process(target=hold_lease, args=(db_path, acquired, output))
        worker.start()
        try:
            if not acquired.wait(5):
                raise RuntimeError("worker did not acquire lease")
            old_lease = output.get(timeout=2)
            worker.terminate()
            worker.join(5)
            if worker.is_alive():
                worker.kill()
                worker.join(5)
            if worker.is_alive():
                raise RuntimeError("worker could not be reaped")

            immediate = registry.acquire("replacement-too-early")
            if immediate is not None:
                raise AssertionError("lease expired before configured TTL")

            time.sleep(0.6)
            replacement = registry.acquire("replacement-worker")
            if replacement is None:
                raise AssertionError("expired lease was not reclaimed")
            stale_release = registry.release("doomed-worker", old_lease)
            current_release = registry.release("replacement-worker", replacement)

            print(f"terminated_worker_exitcode={worker.exitcode}")
            print(f"old_lease={old_lease}")
            print(f"replacement_lease={replacement}")
            print(f"stale_owner_release_accepted={stale_release}")
            print(f"current_owner_release_accepted={current_release}")

            if replacement[0] != old_lease[0] or replacement[1] <= old_lease[1]:
                raise AssertionError("slot was not reclaimed with a higher fencing token")
            if stale_release:
                raise AssertionError("stale owner unexpectedly released the replacement lease")
            if not current_release:
                raise AssertionError("current owner could not release its lease")
            print("PASS: lease expires after worker death; slot is reclaimed with a higher token")
        finally:
            if worker.is_alive():
                worker.kill()
                worker.join(5)
            output.close()
            output.join_thread()

        verify_lock_wait_preserves_full_ttl(db_path)


if __name__ == "__main__":
    main()
