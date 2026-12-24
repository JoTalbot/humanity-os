#!/usr/bin/env python3
"""Synthetic SQLite probe for Agent Runtime heartbeat lock-wait semantics."""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path


def one_run(*, lock_seconds: float, lease_seconds: float, timeout: float, lock_first: bool) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-heartbeat-lock-") as directory:
        database = Path(directory) / "lease.sqlite3"
        setup = sqlite3.connect(database)
        setup.execute("CREATE TABLE lease (id INTEGER PRIMARY KEY, expires_at TEXT NOT NULL)")
        now = datetime.now(UTC)
        setup.execute(
            "INSERT INTO lease(id, expires_at) VALUES (1, ?)",
            ((now + timedelta(seconds=lease_seconds)).isoformat(),),
        )
        setup.commit()

        blocker = sqlite3.connect(database, timeout=timeout, check_same_thread=False)
        blocker.execute("BEGIN IMMEDIATE")
        started = threading.Event()
        outcome: dict[str, object] = {}

        def heartbeat() -> None:
            connection = sqlite3.connect(database, timeout=timeout)
            try:
                started.set()
                total_wait_started = time.monotonic()
                if lock_first:
                    connection.execute("BEGIN IMMEDIATE")
                # Current implementation captures these values before UPDATE can
                # wait for SQLite's writer lock. The lock-first variant captures
                # them only after BEGIN IMMEDIATE has acquired that lock.
                renewed_at = datetime.now(UTC)
                timestamp = renewed_at.isoformat()
                new_expiry = (renewed_at + timedelta(seconds=lease_seconds)).isoformat()
                cursor = connection.execute(
                    "UPDATE lease SET expires_at = ? WHERE id = 1 AND expires_at > ?",
                    (new_expiry, timestamp),
                )
                connection.commit()
                completed_at = datetime.now(UTC)
                final_expiry = datetime.fromisoformat(
                    connection.execute("SELECT expires_at FROM lease WHERE id = 1").fetchone()[0]
                )
                outcome.update(
                    total_wait_seconds=time.monotonic() - total_wait_started,
                    rowcount=cursor.rowcount,
                    expiry_margin_seconds=(final_expiry - completed_at).total_seconds(),
                    expired_on_return=final_expiry <= completed_at,
                )
            except (sqlite3.Error, OSError) as exc:
                outcome["error"] = f"{type(exc).__name__}: {exc}"
            finally:
                connection.close()

        worker = threading.Thread(target=heartbeat, daemon=True)
        worker.start()
        if not started.wait(timeout=2):
            raise RuntimeError("heartbeat worker did not start")
        time.sleep(lock_seconds)
        blocker.commit()
        worker.join(timeout=timeout + 2)
        if worker.is_alive():
            outcome["error"] = "heartbeat worker did not finish before probe timeout"
        blocker.close()
        setup.close()
        return outcome


def summarize(values: list[dict[str, object]]) -> dict[str, object]:
    successful = [item for item in values if "error" not in item]
    if not successful:
        return {"runs": len(values), "errors": values}
    margins = sorted(float(item["expiry_margin_seconds"]) for item in successful)
    waits = sorted(float(item["total_wait_seconds"]) for item in successful)
    mid = len(margins) // 2
    return {
        "runs": len(values),
        "successful": len(successful),
        "rowcount_zero": sum(item["rowcount"] == 0 for item in successful),
        "false_success_count": sum(
            item["rowcount"] == 1 and bool(item["expired_on_return"])
            for item in successful
        ),
        "expired_on_return": sum(bool(item["expired_on_return"]) for item in successful),
        "median_expiry_margin_seconds": margins[mid],
        "median_total_wait_seconds": waits[mid],
        "errors": [item["error"] for item in values if "error" in item],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lease-seconds", type=float, default=1.0)
    parser.add_argument("--lock-seconds", type=float, nargs="+", default=[0.2, 0.8, 1.35])
    parser.add_argument("--timeout-seconds", type=float, default=5.0)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.lease_seconds <= 0 or args.timeout_seconds <= 0 or args.repeats < 1:
        parser.error("lease, timeout, and repeats must be positive")
    results = []
    for lock_seconds in args.lock_seconds:
        if lock_seconds < 0 or lock_seconds >= args.timeout_seconds:
            parser.error("each lock duration must be non-negative and below SQLite timeout")
        current = [
            one_run(lock_seconds=lock_seconds, lease_seconds=args.lease_seconds,
                    timeout=args.timeout_seconds, lock_first=False)
            for _ in range(args.repeats)
        ]
        lock_first = [
            one_run(lock_seconds=lock_seconds, lease_seconds=args.lease_seconds,
                    timeout=args.timeout_seconds, lock_first=True)
            for _ in range(args.repeats)
        ]
        results.append({
            "lock_seconds": lock_seconds,
            "current_pre_lock_timestamp": summarize(current),
            "lock_first_timestamp": summarize(lock_first),
        })
    print(json.dumps({
        "lease_seconds": args.lease_seconds,
        "sqlite_timeout_seconds": args.timeout_seconds,
        "repeats": args.repeats,
        "results": results,
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
