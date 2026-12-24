#!/usr/bin/env python3
"""Probe WAL checkpoint progress while a read transaction pins a snapshot.

This is a stdlib-only SQLite mechanism probe. It does not import or modify
HUMANITY OS production code and does not model FastAPI request scheduling.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    raw_index = int((len(ordered) - 1) * fraction + 0.999999)
    index = max(0, min(len(ordered) - 1, raw_index))
    return ordered[index]


def wal_size(database: Path) -> int:
    path = Path(f"{database}-wal")
    return path.stat().st_size if path.exists() else 0


def run_trial(
    *,
    hold_reader: bool,
    batches: int,
    rows_per_batch: int,
    payload_bytes: int,
    checkpoint_every: int,
) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-wal-probe-") as directory:
        database = Path(directory) / "snapshot.sqlite3"
        setup = sqlite3.connect(database)
        mode = setup.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if mode.lower() != "wal":
            raise RuntimeError(f"WAL mode unavailable: {mode}")
        setup.execute("PRAGMA wal_autocheckpoint=0")
        setup.execute(
            "CREATE TABLE events (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
        )
        setup.executemany(
            "INSERT INTO events(payload) VALUES (?)",
            [(b"i" * payload_bytes,) for _ in range(1_000)],
        )
        setup.commit()
        setup.close()

        reader = sqlite3.connect(database, timeout=10) if hold_reader else None
        snapshot_rows = None
        if reader is not None:
            reader.execute("PRAGMA wal_autocheckpoint=0")
            reader.execute("BEGIN")
            snapshot_rows = reader.execute("SELECT COUNT(*) FROM events").fetchone()[0]

        writer = sqlite3.connect(database, timeout=10)
        writer.execute("PRAGMA wal_autocheckpoint=0")
        commit_ms: list[float] = []
        checkpoints: list[dict[str, int]] = []
        wal_after_first_batch = 0
        for batch in range(batches):
            payload = bytes([65 + batch % 26]) * payload_bytes
            started = time.perf_counter()
            writer.executemany(
                "INSERT INTO events(payload) VALUES (?)",
                [(payload,) for _ in range(rows_per_batch)],
            )
            writer.commit()
            commit_ms.append((time.perf_counter() - started) * 1_000)
            if batch == 0:
                wal_after_first_batch = wal_size(database)
            if (batch + 1) % checkpoint_every == 0 or batch + 1 == batches:
                busy, log_frames, checkpointed_frames = writer.execute(
                    "PRAGMA wal_checkpoint(PASSIVE)"
                ).fetchone()
                checkpoints.append({
                    "busy": int(busy),
                    "log_frames": int(log_frames),
                    "checkpointed_frames": int(checkpointed_frames),
                })

        wal_before_release = wal_size(database)
        final_rows = writer.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        expected_rows = 1_000 + batches * rows_per_batch
        if final_rows != expected_rows:
            raise AssertionError(f"unexpected final row count: {final_rows}")
        if reader is not None:
            visible_rows = reader.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            if visible_rows != snapshot_rows:
                raise AssertionError("read transaction did not retain its initial snapshot")
            reader.commit()
            reader.close()
        else:
            visible_rows = None

        truncate = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        wal_after_release = wal_size(database)
        integrity = writer.execute("PRAGMA integrity_check").fetchone()[0]
        writer.close()
        if integrity != "ok":
            raise AssertionError(f"integrity_check failed: {integrity}")
        if tuple(truncate) != (0, 0, 0):
            raise AssertionError(f"final truncate checkpoint incomplete: {truncate}")
        if wal_after_release != 0:
            raise AssertionError(f"WAL was not truncated: {wal_after_release} bytes")

        return {
            "reader_held": hold_reader,
            "snapshot_rows": snapshot_rows,
            "reader_visible_rows_after_writes": visible_rows,
            "final_rows": final_rows,
            "wal_bytes_after_first_batch": wal_after_first_batch,
            "wal_bytes_before_reader_release": wal_before_release,
            "checkpoint_attempts": len(checkpoints),
            "last_passive_checkpoint": checkpoints[-1],
            "all_passive_checkpoints_blocked": (
                hold_reader
                and all(item["checkpointed_frames"] == 0 for item in checkpoints)
            ),
            "commit_p50_ms": round(statistics.median(commit_ms), 4),
            "commit_p95_ms": round(percentile(commit_ms, 0.95), 4),
            "commit_max_ms": round(max(commit_ms), 4),
            "truncate_checkpoint": [int(value) for value in truncate],
            "wal_bytes_after_release_and_truncate": wal_after_release,
            "integrity_check": integrity,
        }


def summarize(trials: list[dict[str, object]]) -> dict[str, object]:
    numeric = (
        "wal_bytes_after_first_batch",
        "wal_bytes_before_reader_release",
        "commit_p50_ms",
        "commit_p95_ms",
        "commit_max_ms",
    )
    summary: dict[str, object] = {"trials": len(trials)}
    for key in numeric:
        values = [float(item[key]) for item in trials]
        summary[f"{key}_median"] = round(statistics.median(values), 4)
    summary["last_passive_checkpoint"] = trials[-1]["last_passive_checkpoint"]
    summary["all_trials_integrity_ok"] = all(
        item["integrity_check"] == "ok" for item in trials
    )
    summary["all_trials_truncated_after_release"] = all(
        item["wal_bytes_after_release_and_truncate"] == 0 for item in trials
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--batches", type=int, default=40)
    parser.add_argument("--rows-per-batch", type=int, default=100)
    parser.add_argument("--payload-bytes", type=int, default=512)
    parser.add_argument("--checkpoint-every", type=int, default=5)
    args = parser.parse_args()
    values = (
        args.repeats,
        args.batches,
        args.rows_per_batch,
        args.payload_bytes,
        args.checkpoint_every,
    )
    if min(values) < 1:
        parser.error("all numeric arguments must be positive")

    controls = [
        run_trial(
            hold_reader=False,
            batches=args.batches,
            rows_per_batch=args.rows_per_batch,
            payload_bytes=args.payload_bytes,
            checkpoint_every=args.checkpoint_every,
        )
        for _ in range(args.repeats)
    ]
    pinned = [
        run_trial(
            hold_reader=True,
            batches=args.batches,
            rows_per_batch=args.rows_per_batch,
            payload_bytes=args.payload_bytes,
            checkpoint_every=args.checkpoint_every,
        )
        for _ in range(args.repeats)
    ]
    control_progress = all(
        item["last_passive_checkpoint"]["checkpointed_frames"] > 0
        for item in controls
    )
    if not control_progress:
        raise AssertionError("control did not checkpoint any WAL frames")
    if not all(item["all_passive_checkpoints_blocked"] for item in pinned):
        raise AssertionError("held snapshot unexpectedly allowed passive checkpoint progress")

    print(json.dumps({
        "environment": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
        },
        "parameters": vars(args),
        "control_no_long_reader": summarize(controls),
        "held_read_snapshot": summarize(pinned),
        "interpretation": (
            "A live read snapshot can pin the WAL checkpoint horizon while writers continue. "
            "After the reader ends, a truncate checkpoint can reclaim the WAL."
        ),
        "limitations": [
            "Synthetic SQLite workload; not HUMANITY OS production traffic or a FastAPI benchmark.",
            "WAL file size is a high-water allocation and does not equal uncheckpointed bytes.",
            "Commit latency samples are noisy and are not a production slowdown estimate.",
            "No process crash, power loss, disk-full, filesystem, or multi-host behavior is modeled.",
        ],
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
