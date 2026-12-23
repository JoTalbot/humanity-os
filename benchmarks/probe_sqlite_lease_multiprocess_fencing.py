#!/usr/bin/env python3
"""Research probe for SQLite lease fencing across independent processes.

This is a synthetic model. It does not import or invoke HUMANITY OS runtime code.
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import sqlite3
import tempfile
import time
from pathlib import Path


def connect(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5.0)
    db.execute("PRAGMA busy_timeout=5000")
    return db


def initialize(path: str, *, expires_at: float) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = connect(path)
    try:
        db.executescript("""
            CREATE TABLE leases (
                slot TEXT PRIMARY KEY,
                owner TEXT NOT NULL,
                token INTEGER NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE TABLE results (
                slot TEXT PRIMARY KEY,
                owner TEXT NOT NULL,
                token INTEGER NOT NULL,
                payload TEXT NOT NULL
            );
        """)
        db.execute(
            "INSERT INTO leases VALUES ('provider', 'old-worker', 1, ?)",
            (expires_at,),
        )
        db.commit()
    finally:
        db.close()


def _side_effect_holds_write_lock(
    path: str, locked: mp.synchronize.Event, release: mp.synchronize.Event
) -> None:
    db = connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        lease = db.execute(
            "SELECT owner, token, expires_at FROM leases WHERE slot='provider'"
        ).fetchone()
        assert lease == ("old-worker", 1, 300.0), lease
        # Renew and commit the side effect under the same SQLite write lock.
        db.execute(
            "UPDATE leases SET expires_at=1200 WHERE slot='provider' "
            "AND owner='old-worker' AND token=1 AND expires_at>200"
        )
        assert db.execute("SELECT changes()").fetchone()[0] == 1
        db.execute(
            "INSERT INTO results VALUES ('provider', 'old-worker', 1, 'committed')"
        )
        locked.set()
        if not release.wait(5):
            raise TimeoutError("test controller did not release transaction")
        db.commit()
    finally:
        db.close()


def _try_reclaim_after_lock(path: str, started: mp.synchronize.Event, result: mp.Queue) -> None:
    db = connect(path)
    try:
        started.set()  # Synchronous signal immediately before the lock boundary.
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT token, expires_at FROM leases WHERE slot='provider'"
        ).fetchone()
        if row[1] <= 400:
            db.execute(
                "UPDATE leases SET owner='new-worker', token=?, expires_at=900 "
                "WHERE slot='provider'",
                (row[0] + 1,),
            )
            db.commit()
            result.put("acquired")
        else:
            db.rollback()
            result.put("blocked-by-renewal")
    finally:
        db.close()


def _reassign_expired_lease(path: str, done: mp.synchronize.Event) -> None:
    db = connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT token, expires_at FROM leases WHERE slot='provider'"
        ).fetchone()
        assert row == (1, 100.0), row
        db.execute(
            "UPDATE leases SET owner='new-worker', token=2, expires_at=500 "
            "WHERE slot='provider' AND owner='old-worker' AND token=1 "
            "AND expires_at<=200"
        )
        assert db.execute("SELECT changes()").fetchone()[0] == 1
        db.execute(
            "INSERT INTO results VALUES ('provider', 'new-worker', 2, 'new-result')"
        )
        db.commit()
        done.set()
    finally:
        db.close()


def _stale_worker_attempt(path: str, reassigned: mp.synchronize.Event, result: mp.Queue) -> None:
    if not reassigned.wait(5):
        raise TimeoutError("replacement worker did not commit")
    db = connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        lease = db.execute(
            "SELECT owner, token, expires_at FROM leases WHERE slot='provider'"
        ).fetchone()
        if (
            lease is None or lease[0] != "old-worker"
            or lease[1] != 1 or lease[2] <= 201
        ):
            db.rollback()
            result.put("rejected-stale-owner-or-token")
            return
        db.execute(
            "INSERT INTO results VALUES ('provider', 'old-worker', 1, 'stale-result') "
            "ON CONFLICT(slot) DO UPDATE SET owner=excluded.owner, "
            "token=excluded.token, payload=excluded.payload"
        )
        db.commit()
        result.put("incorrectly-accepted")
    finally:
        db.close()


def scenario_side_effect_wins(ctx: mp.context.BaseContext, root: Path) -> None:
    path = str(root / "side-effect-wins.sqlite")
    initialize(path, expires_at=300.0)
    lock_held, release = ctx.Event(), ctx.Event()
    reclaim_started, outcome = ctx.Event(), ctx.Queue()
    side_effect = ctx.Process(
        target=_side_effect_holds_write_lock, args=(path, lock_held, release)
    )
    side_effect.start()
    assert lock_held.wait(5), "side-effect transaction did not acquire write lock"
    reclaimer = ctx.Process(
        target=_try_reclaim_after_lock, args=(path, reclaim_started, outcome)
    )
    reclaimer.start()
    assert reclaim_started.wait(5)
    # Hold the lock after the contender signals immediately before BEGIN IMMEDIATE.
    time.sleep(0.65)
    release.set()
    side_effect.join(5)
    reclaimer.join(5)
    assert side_effect.exitcode == 0, side_effect.exitcode
    assert reclaimer.exitcode == 0, reclaimer.exitcode
    assert outcome.get(timeout=2) == "blocked-by-renewal"
    db = connect(path)
    try:
        lease = db.execute(
            "SELECT owner, token, expires_at FROM leases WHERE slot='provider'"
        ).fetchone()
        row = db.execute(
            "SELECT owner, token, payload FROM results WHERE slot='provider'"
        ).fetchone()
    finally:
        db.close()
    assert lease == ("old-worker", 1, 1200.0), lease
    assert row == ("old-worker", 1, "committed"), row


def scenario_reassignment_wins(ctx: mp.context.BaseContext, root: Path) -> None:
    path = str(root / "reassignment-wins.sqlite")
    initialize(path, expires_at=100.0)
    reassigned, outcome = ctx.Event(), ctx.Queue()
    replacement = ctx.Process(
        target=_reassign_expired_lease, args=(path, reassigned)
    )
    stale = ctx.Process(
        target=_stale_worker_attempt, args=(path, reassigned, outcome)
    )
    replacement.start()
    stale.start()
    replacement.join(5)
    stale.join(5)
    assert replacement.exitcode == 0, replacement.exitcode
    assert stale.exitcode == 0, stale.exitcode
    assert outcome.get(timeout=2) == "rejected-stale-owner-or-token"
    db = connect(path)
    try:
        lease = db.execute(
            "SELECT owner, token, expires_at FROM leases WHERE slot='provider'"
        ).fetchone()
        row = db.execute(
            "SELECT owner, token, payload FROM results WHERE slot='provider'"
        ).fetchone()
    finally:
        db.close()
    assert lease == ("new-worker", 2, 500.0), lease
    assert row == ("new-worker", 2, "new-result"), row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.iterations <= 20:
        raise SystemExit("--iterations must be between 1 and 20")
    ctx = mp.get_context("spawn")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for index in range(args.iterations):
            scenario_side_effect_wins(ctx, root / f"side-{index}")
            scenario_reassignment_wins(ctx, root / f"reassign-{index}")
    print(
        "PASS: side-effect transaction wins SQLite writer lock; "
        "renewal and result commit remain atomic"
    )
    print(
        "PASS: reassignment wins first; stale owner/token is rejected "
        "without overwriting replacement result"
    )
    print(f"iterations={args.iterations}; independent_processes=true; journal_mode=default")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
