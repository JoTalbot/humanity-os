#!/usr/bin/env python3
"""Compare SQLite WAL auto-checkpoint behavior with and without a pinned reader.

This is a local lifecycle experiment, not a production throughput benchmark.
Run: python benchmarks/prototype_sqlite_wal_autocheckpoint.py
"""
from __future__ import annotations

import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

TRIALS = 3
WRITES = 1200
AUTOCHECKPOINT_PAGES = 1000
SEED = 20261220


def run_case(pinned: bool, trial: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="wal-autocheckpoint-") as directory:
        database = Path(directory) / "events.sqlite"
        writer = sqlite3.connect(database, timeout=10)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute(f"PRAGMA wal_autocheckpoint={AUTOCHECKPOINT_PAGES}")
        writer.execute(
            "CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
        )
        writer.commit()

        reader = None
        if pinned:
            reader = sqlite3.connect(database, timeout=10)
            reader.execute("PRAGMA query_only=ON")
            reader.execute("BEGIN")
            initial_rows = reader.execute(
                "SELECT count(*) FROM events"
            ).fetchone()[0]
            assert initial_rows == 0

        latencies_ms = []
        for index in range(WRITES):
            started = time.perf_counter()
            writer.execute(
                "INSERT INTO events(payload) VALUES (?)",
                (f"trial-{trial}-event-{index}",),
            )
            writer.commit()
            latencies_ms.append((time.perf_counter() - started) * 1000)

        wal_path = Path(f"{database}-wal")
        wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
        passive = writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        assert passive is not None
        reader_rows = None
        if reader is not None:
            reader_rows = reader.execute("SELECT count(*) FROM events").fetchone()[0]
            assert reader_rows == 0
            reader.rollback()
            reader.close()

        truncated = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        assert truncated == (0, 0, 0), truncated
        final_rows = writer.execute("SELECT count(*) FROM events").fetchone()[0]
        assert final_rows == WRITES, final_rows
        writer.close()

        return {
            "trial": trial,
            "pinned": pinned,
            "writes": WRITES,
            "wal_bytes_before_release": wal_bytes,
            "passive": passive,
            "reader_rows": reader_rows,
            "commit_median_ms": statistics.median(latencies_ms),
            "commit_p95_ms": sorted(latencies_ms)[int(0.95 * (len(latencies_ms) - 1))],
            "truncate": truncated,
            "final_rows": final_rows,
        }


def main() -> None:
    rng = random.Random(SEED)
    results = []
    for trial in range(1, TRIALS + 1):
        order = [False, True]
        rng.shuffle(order)
        pair = {pinned: run_case(pinned, trial) for pinned in order}
        control = pair[False]
        pinned = pair[True]
        assert control["passive"][2] == control["passive"][1], control
        assert pinned["passive"][2] < pinned["passive"][1], pinned
        results.extend((control, pinned))
        print(
            f"pair={trial} control: WAL={control['wal_bytes_before_release']} "
            f"PASSIVE={control['passive']} median={control['commit_median_ms']:.3f}ms "
            f"p95={control['commit_p95_ms']:.3f}ms"
        )
        print(
            f"pair={trial} pinned:  WAL={pinned['wal_bytes_before_release']} "
            f"PASSIVE={pinned['passive']} median={pinned['commit_median_ms']:.3f}ms "
            f"p95={pinned['commit_p95_ms']:.3f}ms"
        )
    print(
        f"PASS: {TRIALS} randomized pairs; default auto-checkpoint retains "
        "frames behind the pinned snapshot and TRUNCATE succeeds after release"
    )


if __name__ == "__main__":
    main()
