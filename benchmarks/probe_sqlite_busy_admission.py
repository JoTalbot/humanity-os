"""Run a real two-connection SQLite WAL writer-admission contention probe."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

from research_prototypes.sqlite_busy_admission import begin_immediate_with_retry


def run_probe(*, hold_seconds: float = 0.05) -> dict[str, object]:
    if hold_seconds < 0 or hold_seconds > 2:
        raise ValueError("hold_seconds must be between 0 and 2 seconds")

    with tempfile.TemporaryDirectory(prefix="sqlite-busy-admission-") as directory:
        database = Path(directory) / "probe.sqlite"
        owner = sqlite3.connect(database, timeout=0, check_same_thread=False)
        contender = sqlite3.connect(database, timeout=0)
        owner.execute("PRAGMA journal_mode=WAL")
        owner.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
        owner.commit()
        owner.execute("BEGIN IMMEDIATE")

        release = threading.Timer(hold_seconds, owner.commit)
        release.start()
        started = time.perf_counter()
        try:
            attempts = begin_immediate_with_retry(
                contender,
                max_attempts=64,
                deadline_seconds=max(1.0, hold_seconds + 0.5),
                base_delay_seconds=0.001,
                max_delay_seconds=0.025,
            )
            elapsed = time.perf_counter() - started
            contender.execute("INSERT INTO events(value) VALUES (1)")
            contender.commit()
            return {
                "sqlite_version": sqlite3.sqlite_version,
                "owner_hold_seconds": hold_seconds,
                "admission_attempts": attempts,
                "admission_elapsed_seconds": elapsed,
                "committed_rows": contender.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            }
        finally:
            release.join()
            if contender.in_transaction:
                contender.rollback()
            owner.close()
            contender.close()


def main() -> None:
    print(json.dumps(run_probe(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
