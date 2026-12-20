"""Compare SQLite WAL checkpoint modes while an old read snapshot is active.

Run: python benchmarks/prototype_sqlite_wal_checkpoint_modes.py
This is a local SQLite semantics experiment, not a production capacity benchmark.
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

MODES = ("PASSIVE", "FULL", "RESTART", "TRUNCATE")


def run_case(mode: str, writes: int, busy_timeout_ms: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "checkpoint.sqlite3"
        writer = sqlite3.connect(path, timeout=busy_timeout_ms / 1000)
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
        writer.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        writer.commit()

        reader = sqlite3.connect(path, timeout=busy_timeout_ms / 1000)
        reader.execute("PRAGMA query_only = ON")
        reader.execute("BEGIN")
        initial_rows = reader.execute("SELECT COUNT(*) FROM records").fetchone()[0]

        for index in range(writes):
            writer.execute("INSERT INTO records(value) VALUES (?)", (f"row-{index}",))
            writer.commit()

        started = time.perf_counter()
        checkpoint = writer.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
        elapsed_ms = (time.perf_counter() - started) * 1000
        if checkpoint is None:
            raise RuntimeError(f"{mode} checkpoint returned no status row")
        busy, log_frames, checkpointed_frames = checkpoint

        reader_rows = reader.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        fresh = sqlite3.connect(path)
        fresh_rows = fresh.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        fresh.close()

        reader.rollback()
        reader.close()
        final_checkpoint = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        writer.close()

        if initial_rows != 0 or reader_rows != initial_rows:
            raise AssertionError(f"{mode}: pinned reader changed snapshot")
        if fresh_rows != writes:
            raise AssertionError(f"{mode}: fresh reader saw {fresh_rows}, expected {writes}")
        if final_checkpoint != (0, 0, 0):
            raise AssertionError(f"{mode}: final TRUNCATE failed: {final_checkpoint}")

        return {
            "mode": mode,
            "busy": busy,
            "log_frames": log_frames,
            "checkpointed_frames": checkpointed_frames,
            "elapsed_ms": round(elapsed_ms, 3),
            "reader_rows": reader_rows,
            "fresh_rows": fresh_rows,
            "final_truncate": list(final_checkpoint),
        }


def run(trials: int, writes: int, busy_timeout_ms: int, seed: int) -> dict[str, object]:
    randomizer = random.Random(seed)
    samples: dict[str, list[dict[str, object]]] = {mode: [] for mode in MODES}
    schedule = [(mode, trial) for trial in range(trials) for mode in MODES]
    randomizer.shuffle(schedule)
    for mode, _trial in schedule:
        samples[mode].append(run_case(mode, writes, busy_timeout_ms))

    summary = {}
    for mode, cases in samples.items():
        summary[mode] = {
            "trials": len(cases),
            "busy_values": sorted({case["busy"] for case in cases}),
            "median_elapsed_ms": round(
                statistics.median(float(case["elapsed_ms"]) for case in cases), 3
            ),
            "median_log_frames": int(
                statistics.median(int(case["log_frames"]) for case in cases)
            ),
            "median_checkpointed_frames": int(
                statistics.median(int(case["checkpointed_frames"]) for case in cases)
            ),
            "all_snapshots_stable": all(
                case["reader_rows"] == 0 and case["fresh_rows"] == writes
                for case in cases
            ),
            "all_final_truncates_succeeded": all(
                case["final_truncate"] == [0, 0, 0] for case in cases
            ),
        }

    if not all(
        item["all_snapshots_stable"] and item["all_final_truncates_succeeded"]
        for item in summary.values()
    ):
        raise AssertionError("checkpoint mode matrix failed snapshot or final truncate checks")

    return {
        "benchmark": "sqlite_wal_checkpoint_modes_with_pinned_reader",
        "kind": "sqlite_semantics_microbenchmark",
        "parameters": {
            "trials_per_mode": trials,
            "writer_commits_per_trial": writes,
            "busy_timeout_ms": busy_timeout_ms,
            "random_seed": seed,
        },
        "summary": summary,
        "limitations": [
            ("Each mode runs against a fresh temporary database with one pinned reader "
            "and one writer."),
            ("Frame counts and timings depend on SQLite version, page layout, "
            "filesystem, and host scheduling."),
            ("This does not model the production schema, request concurrency, "
            "or production WAL configuration."),
            "No checkpoint mode or global SQLite setting is recommended by this experiment.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--writes", type=int, default=64)
    parser.add_argument("--busy-timeout-ms", type=int, default=25)
    parser.add_argument("--seed", type=int, default=20261220)
    args = parser.parse_args()
    if args.trials < 3 or args.writes < 1 or args.busy_timeout_ms < 0:
        parser.error("trials must be >= 3, writes positive, and timeout non-negative")
    print(json.dumps(run(args.trials, args.writes, args.busy_timeout_ms, args.seed), indent=2))


if __name__ == "__main__":
    main()
