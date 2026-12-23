#!/usr/bin/env python3
"""Synthetic proof: lease expiry needs fencing at the side-effect commit boundary."""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path


class LeaseStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        db = self._connect()
        try:
            db.execute("""CREATE TABLE leases (
                slot TEXT PRIMARY KEY, owner TEXT NOT NULL,
                token INTEGER NOT NULL, expires_at REAL NOT NULL
            )""")
            db.execute("""CREATE TABLE results (
                slot TEXT PRIMARY KEY, owner TEXT NOT NULL,
                token INTEGER NOT NULL, payload TEXT NOT NULL
            )""")
            db.commit()
        finally:
            db.close()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA busy_timeout=5000")
        return db

    def acquire(self, slot: str, owner: str, now: float, ttl: float) -> int | None:
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT token, expires_at FROM leases WHERE slot=?", (slot,)
            ).fetchone()
            if row is not None and row[1] > now:
                db.rollback()
                return None
            token = 1 if row is None else row[0] + 1
            db.execute(
                """INSERT INTO leases(slot, owner, token, expires_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(slot) DO UPDATE SET
                     owner=excluded.owner, token=excluded.token,
                     expires_at=excluded.expires_at""",
                (slot, owner, token, now + ttl),
            )
            db.commit()
            return token
        finally:
            db.close()

    def write_result(
        self, slot: str, owner: str, token: int, payload: str,
        now: float, *, enforce_fencing: bool,
    ) -> bool:
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            if enforce_fencing:
                lease = db.execute(
                    "SELECT owner, token, expires_at FROM leases WHERE slot=?",
                    (slot,),
                ).fetchone()
                if (
                    lease is None or lease[0] != owner
                    or lease[1] != token or lease[2] <= now
                ):
                    db.rollback()
                    return False
            db.execute(
                """INSERT INTO results(slot, owner, token, payload)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(slot) DO UPDATE SET
                     owner=excluded.owner, token=excluded.token,
                     payload=excluded.payload""",
                (slot, owner, token, payload),
            )
            db.commit()
            return True
        finally:
            db.close()

    def result(self, slot: str) -> tuple[str, int, str] | None:
        db = self._connect()
        try:
            return db.execute(
                "SELECT owner, token, payload FROM results WHERE slot=?", (slot,)
            ).fetchone()
        finally:
            db.close()


def scenario(enforce_fencing: bool) -> tuple[bool, tuple[str, int, str] | None]:
    with tempfile.TemporaryDirectory() as directory:
        store = LeaseStore(Path(directory) / "leases.sqlite")
        old_token = store.acquire("provider-A", "worker-old", 100.0, 5.0)
        assert old_token == 1
        new_token = store.acquire("provider-A", "worker-new", 106.0, 5.0)
        assert new_token == 2
        assert store.write_result(
            "provider-A", "worker-new", new_token, "new-result", 107.0,
            enforce_fencing=enforce_fencing,
        )
        stale_accepted = store.write_result(
            "provider-A", "worker-old", old_token, "stale-result", 108.0,
            enforce_fencing=enforce_fencing,
        )
        return stale_accepted, store.result("provider-A")


def main() -> None:
    unfenced_accept, unfenced_result = scenario(False)
    fenced_accept, fenced_result = scenario(True)
    assert unfenced_accept is True
    assert unfenced_result == ("worker-old", 1, "stale-result")
    assert fenced_accept is False
    assert fenced_result == ("worker-new", 2, "new-result")
    print("PASS: without commit fencing, stale completion overwrites new result")
    print("PASS: with commit fencing, stale completion is rejected")
    print(f"unfenced_final={unfenced_result}")
    print(f"fenced_final={fenced_result}")


if __name__ == "__main__":
    main()
