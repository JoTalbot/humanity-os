#!/usr/bin/env python3
"""Synthetic SQLite microbenchmark for independent reads vs one shared snapshot.

This measures connection/session mechanics only. It is not an API or production
throughput benchmark.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
import tempfile
import time
from contextlib import closing
from pathlib import Path

TABLES = (
    "knowledge",
    "claims",
    "relations",
    "claim_assessments",
    "evidence_assessments",
    "authorship",
)


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def setup(path: Path, rows: int) -> None:
    with closing(connect(path)) as connection, connection:
        connection.execute("PRAGMA journal_mode = WAL")
        for table in TABLES:
            connection.execute(
                f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
            )
            connection.executemany(
                f"INSERT INTO {table}(payload) VALUES (?)",
                ((f"{table}:{index}",) for index in range(rows)),
            )


def read_table(connection: sqlite3.Connection, table: str) -> tuple[int, int]:
    row = connection.execute(
        f"SELECT COUNT(*) AS count, COALESCE(SUM(length(payload)), 0) AS bytes FROM {table}"
    ).fetchone()
    return int(row["count"]), int(row["bytes"])


def independent_reads(path: Path) -> tuple[list[tuple[int, int]], int]:
    results = []
    opens = 0
    for table in TABLES:
        with closing(connect(path)) as connection, connection:
            opens += 1
            results.append(read_table(connection, table))
    return results, opens


def shared_reads(path: Path) -> tuple[list[tuple[int, int]], int]:
    connection = connect(path)
    try:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        results = [read_table(connection, table) for table in TABLES]
        connection.rollback()
        return results, 1
    finally:
        connection.close()


def percentile(values: list[float], fraction: float) -> float:
    """Return the nearest-rank percentile (ceil(p * n), one-based)."""
    if not values:
        raise ValueError("Percentile requires at least one observation")
    if not 0 < fraction <= 1:
        raise ValueError("Percentile fraction must be in (0, 1]")
    ordered = sorted(values)
    index = min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


def checkpoint_state(path: Path, mode: str) -> dict[str, int]:
    if mode not in {"PASSIVE", "TRUNCATE"}:
        raise ValueError("Unsupported checkpoint mode")
    checkpoint_sql = {
        "PASSIVE": "PRAGMA wal_checkpoint(PASSIVE)",
        "TRUNCATE": "PRAGMA wal_checkpoint(TRUNCATE)",
    }[mode]
    wal_path = Path(f"{path}-wal")
    with closing(connect(path)) as connection:
        row = connection.execute(checkpoint_sql).fetchone()
        return {
            "busy": int(row[0]),
            "log_frames": int(row[1]),
            "checkpointed_frames": int(row[2]),
            "wal_bytes": wal_path.stat().st_size if wal_path.exists() else 0,
        }


def interleaving_demo(path: Path) -> dict[str, object]:
    """Show a split read mixing generations while a shared snapshot does not."""
    with closing(connect(path)) as setup_connection, setup_connection:
        setup_connection.execute("CREATE TABLE generations (name TEXT PRIMARY KEY, value INTEGER)")
        setup_connection.executemany(
            "INSERT INTO generations(name, value) VALUES (?, 1)",
            ((table,) for table in TABLES),
        )

    split_values: dict[str, int] = {}
    for index, table in enumerate(TABLES):
        with closing(connect(path)) as reader, reader:
            row = reader.execute(
                "SELECT value FROM generations WHERE name = ?", (table,)
            ).fetchone()
            split_values[table] = int(row[0])
        if index == 0:
            with closing(connect(path)) as writer, writer:
                writer.execute("UPDATE generations SET value = 2")

    shared_values: dict[str, int] = {}
    reader = connect(path)
    try:
        reader.execute("PRAGMA query_only = ON")
        reader.execute("BEGIN")
        # First SELECT pins the snapshot.
        row = reader.execute(
            "SELECT value FROM generations WHERE name = ?", (TABLES[0],)
        ).fetchone()
        shared_values[TABLES[0]] = int(row[0])
        with closing(connect(path)) as writer, writer:
            writer.execute("UPDATE generations SET value = 3")
        # A PASSIVE checkpoint may copy frames up to the pinned reader's end
        # mark, but it cannot complete/truncate the WAL past that snapshot.
        wal_while_reader_pinned = checkpoint_state(path, "PASSIVE")
        for table in TABLES[1:]:
            row = reader.execute(
                "SELECT value FROM generations WHERE name = ?", (table,)
            ).fetchone()
            shared_values[table] = int(row[0])
        reader.rollback()
    finally:
        reader.close()
    # Once the snapshot is released, a TRUNCATE checkpoint should reclaim
    # the retained WAL frames in this disposable benchmark database.
    wal_after_reader_release = checkpoint_state(path, "TRUNCATE")
    return {
        "split_connection_values": split_values,
        "shared_snapshot_values": shared_values,
        "split_is_mixed": len(set(split_values.values())) > 1,
        "shared_is_consistent": len(set(shared_values.values())) == 1,
        "wal_while_reader_pinned": wal_while_reader_pinned,
        "wal_after_reader_release": wal_after_reader_release,
    }


def writer_commit_probe(path: Path, repetitions: int) -> dict[str, float]:
    """Measure WAL writer commits while a query-only reader pins a snapshot."""
    with closing(connect(path)) as setup_connection, setup_connection:
        setup_connection.execute(
            "CREATE TABLE writer_probe (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)"
        )
        setup_connection.execute("INSERT INTO writer_probe(id, value) VALUES (1, 0)")

    reader = connect(path)
    commit_ms: list[float] = []
    try:
        reader.execute("PRAGMA query_only = ON")
        reader.execute("BEGIN")
        reader.execute("SELECT value FROM writer_probe WHERE id = 1").fetchone()
        for _ in range(repetitions):
            with closing(connect(path)) as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.execute("UPDATE writer_probe SET value = value + 1 WHERE id = 1")
                started = time.perf_counter_ns()
                writer.commit()
                commit_ms.append((time.perf_counter_ns() - started) / 1_000_000)
        pinned_wal = checkpoint_state(path, "PASSIVE")
    finally:
        reader.rollback()
        reader.close()

    released_wal = checkpoint_state(path, "TRUNCATE")
    return {
        "commit_median": round(statistics.median(commit_ms), 4),
        "commit_p95": round(percentile(commit_ms, 0.95), 4),
        "pinned_wal_bytes": float(pinned_wal["wal_bytes"]),
        "pinned_wal_log_frames": float(pinned_wal["log_frames"]),
        "pinned_wal_checkpointed_frames": float(pinned_wal["checkpointed_frames"]),
        "released_wal_bytes": float(released_wal["wal_bytes"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=2000)
    parser.add_argument("--repetitions", type=int, default=50)
    parser.add_argument("--warmup", type=int, default=5)
    args = parser.parse_args()
    if args.rows < 1 or args.repetitions < 3 or args.warmup < 0:
        parser.error("--rows must be positive, --repetitions at least 3, and --warmup non-negative")

    with tempfile.TemporaryDirectory(prefix="humanity-read-session-") as directory:
        database = Path(directory) / "benchmark.sqlite3"
        setup(database, args.rows)
        expected, _ = independent_reads(database)
        actual, _ = shared_reads(database)
        if expected != actual:
            raise AssertionError("Independent and shared-session read results differ")

        # Warm both paths before collecting samples to reduce cold-start bias.
        for index in range(args.warmup):
            if index % 2 == 0:
                independent_result, _ = independent_reads(database)
                shared_result, _ = shared_reads(database)
            else:
                shared_result, _ = shared_reads(database)
                independent_result, _ = independent_reads(database)
            if independent_result != shared_result:
                raise AssertionError("Read result equivalence failed during warm-up")

        independent_ms = []
        shared_ms = []
        # Alternate execution order so one strategy is not always measured
        # with the same relative cache/thermal position in each pair.
        for index in range(args.repetitions):
            if index % 2 == 0:
                first, second = independent_reads, shared_reads
                first_name, second_name = "independent", "shared"
            else:
                first, second = shared_reads, independent_reads
                first_name, second_name = "shared", "independent"

            start = time.perf_counter_ns()
            first_result, first_opens = first(database)
            first_elapsed = (time.perf_counter_ns() - start) / 1_000_000
            start = time.perf_counter_ns()
            second_result, second_opens = second(database)
            second_elapsed = (time.perf_counter_ns() - start) / 1_000_000

            if first_result != second_result:
                raise AssertionError("Read result equivalence failed during timed run")
            measurements = {
                first_name: (first_elapsed, first_opens),
                second_name: (second_elapsed, second_opens),
            }
            independent_elapsed, independent_opens = measurements["independent"]
            shared_elapsed, shared_opens = measurements["shared"]
            independent_ms.append(independent_elapsed)
            shared_ms.append(shared_elapsed)
            if independent_opens != len(TABLES) or shared_opens != 1:
                raise AssertionError("Unexpected connection-open count")

        report = {
            "environment": {
                "python": __import__("platform").python_version(),
                "sqlite": sqlite3.sqlite_version,
                "rows_per_table": args.rows,
                "repetitions": args.repetitions,
                "warmup_pairs": args.warmup,
                "sample_order": "alternating independent/shared then shared/independent",
                "percentile_method": "nearest-rank (ceil(p*n), one-based)",
            },
            "connection_opens_per_operation": {
                "independent": len(TABLES),
                "shared_snapshot": 1,
            },
            "elapsed_ms": {
                "independent_median": round(statistics.median(independent_ms), 4),
                "independent_p95": round(percentile(independent_ms, 0.95), 4),
                "shared_median": round(statistics.median(shared_ms), 4),
                "shared_p95": round(percentile(shared_ms, 0.95), 4),
            },
            "interleaving": interleaving_demo(database),
            "writer_commit_under_pinned_reader": writer_commit_probe(database, args.repetitions),
            "limitations": [
                "Synthetic table shapes; no production joins, predicates, or API stack.",
                "Does not model authorization, concurrent load distribution, or writer queueing.",
                "Timing is host-specific; do not present it as production throughput.",
            ],
        }
        if not report["interleaving"]["split_is_mixed"]:
            raise AssertionError("Split reads did not demonstrate mixed generations")
        if not report["interleaving"]["shared_is_consistent"]:
            raise AssertionError("Shared snapshot interleaving was not consistent")
        print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
