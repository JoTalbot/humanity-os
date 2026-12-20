#!/usr/bin/env python3
"""Compare SQLite WAL retention and writer latency at controlled reader counts.

Each reader establishes its snapshot before a fixed writer workload begins.
Every reader-count case uses a fresh temporary database. This is a repeatable
microbenchmark, not a production capacity test.
"""
from __future__ import annotations

import json
import math
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

READER_COUNTS = (0, 1, 2, 4, 8)
TRIALS = 5
WRITES_PER_TRIAL = 128


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


def run_trial(root: Path, readers_count: int, trial: int) -> dict[str, object]:
    database = root / f"readers-{readers_count}-trial-{trial}.db"
    setup = sqlite3.connect(database)
    mode = setup.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    if str(mode).lower() != "wal":
        raise RuntimeError(f"WAL mode unavailable: {mode!r}")
    setup.execute("PRAGMA wal_autocheckpoint=0")
    setup.execute(
        "CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
    )
    setup.commit()
    setup.close()

    writer = sqlite3.connect(database, timeout=10)
    writer.execute("PRAGMA wal_autocheckpoint=0")
    readers: list[sqlite3.Connection] = []
    try:
        for _ in range(readers_count):
            reader = sqlite3.connect(database, timeout=10)
            reader.execute("PRAGMA query_only=ON")
            reader.execute("BEGIN")
            reader.execute("SELECT COUNT(*) FROM events").fetchone()
            readers.append(reader)

        latencies_ms: list[float] = []
        for index in range(WRITES_PER_TRIAL):
            started = time.perf_counter()
            writer.execute(
                "INSERT INTO events(payload) VALUES (?)",
                (f"trial-{trial}-event-{index}",),
            )
            writer.commit()
            latencies_ms.append((time.perf_counter() - started) * 1000)

        checkpoint_pinned = writer.execute(
            "PRAGMA wal_checkpoint(PASSIVE)"
        ).fetchone()
        wal_path = Path(f"{database}-wal")
        wal_bytes_pinned = wal_path.stat().st_size if wal_path.exists() else 0
        visible_rows = [
            reader.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            for reader in readers
        ]

        for reader in readers:
            reader.rollback()
            reader.close()
        readers.clear()

        checkpoint_released = writer.execute(
            "PRAGMA wal_checkpoint(TRUNCATE)"
        ).fetchone()
        fresh_rows = writer.execute(
            "SELECT COUNT(*) FROM events"
        ).fetchone()[0]
        assert fresh_rows == WRITES_PER_TRIAL
        assert all(rows == 0 for rows in visible_rows)
        assert checkpoint_released[1] == 0 and checkpoint_released[2] == 0

        return {
            "readers": readers_count,
            "trial": trial,
            "commits": len(latencies_ms),
            "writer_commit_ms_median": round(statistics.median(latencies_ms), 4),
            "writer_commit_ms_p95": round(percentile(latencies_ms, 0.95), 4),
            "writer_commit_ms_max": round(max(latencies_ms), 4),
            "checkpoint_pinned": tuple(checkpoint_pinned),
            "wal_bytes_pinned": wal_bytes_pinned,
            "reader_rows_seen": sorted(set(visible_rows)),
            "checkpoint_after_release": tuple(checkpoint_released),
            "final_rows": fresh_rows,
        }
    finally:
        for reader in readers:
            reader.close()
        writer.close()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-reader-count-") as tmp:
        root = Path(tmp)
        results = [
            run_trial(root, readers_count, trial)
            for readers_count in READER_COUNTS
            for trial in range(1, TRIALS + 1)
        ]

    summaries = []
    for readers_count in READER_COUNTS:
        group = [row for row in results if row["readers"] == readers_count]
        summaries.append({
            "readers": readers_count,
            "trials": len(group),
            "writer_commit_ms_median_of_trial_medians": round(
                statistics.median(
                    [float(row["writer_commit_ms_median"]) for row in group]
                ), 4
            ),
            "writer_commit_ms_p95_median": round(
                statistics.median(
                    [float(row["writer_commit_ms_p95"]) for row in group]
                ), 4
            ),
            "wal_bytes_pinned_median": int(statistics.median(
                [int(row["wal_bytes_pinned"]) for row in group]
            )),
            "checkpoint_pinned_median": tuple(
                int(statistics.median([int(row["checkpoint_pinned"][i]) for row in group]))
                for i in range(3)
            ),
            "checkpoint_after_release_all_clear": all(
                tuple(row["checkpoint_after_release"])[1:] == (0, 0)
                for row in group
            ),
        })

    assert all(row["checkpoint_after_release_all_clear"] for row in summaries)
    assert all(
        row["final_rows"] == WRITES_PER_TRIAL
        for row in results
    )
    print("PASS: reader-count matrix completed; all snapshots and final row counts verified")
    print(json.dumps({
        "writes_per_trial": WRITES_PER_TRIAL,
        "trials_per_reader_count": TRIALS,
        "summaries": summaries,
        "notes": [
            "Each trial uses a fresh WAL database and disables auto-checkpoint.",
            "All readers establish their snapshot before writer commits.",
            "WAL bytes are sampled before readers close; values are filesystem/runtime dependent.",
            "Writer latency is descriptive only; this microbenchmark has no production workload or process contention."
        ]
    }, indent=2))


if __name__ == "__main__":
    main()
