"""Research-only SQLite online-backup consistency and writer-contention probe.

The source schema is disposable and deliberately small. This does not replace
KnowledgeStore.backup() or make production durability claims.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE metadata (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    generation INTEGER NOT NULL CHECK (generation >= 0)
);
INSERT INTO metadata(singleton, generation) VALUES (1, 0);
CREATE TABLE entries (
    id INTEGER PRIMARY KEY,
    generation INTEGER NOT NULL CHECK (generation >= 0),
    payload TEXT NOT NULL
);
"""


def connect(path: str | Path, *, timeout: float = 5.0) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path), timeout=timeout)
    connection.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
    return connection


def initialize_database(
    path: str | Path, *, rows: int = 1_000, payload_bytes: int = 512
) -> None:
    if type(rows) is not int or not 2 <= rows <= 1_000_000:
        raise ValueError("rows must be an integer in [2, 1000000]")
    if type(payload_bytes) is not int or not 1 <= payload_bytes <= 16_384:
        raise ValueError("payload_bytes must be an integer in [1, 16384]")
    payload = "x" * payload_bytes
    with closing(connect(path)) as connection:
        with connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
            connection.executemany(
                "INSERT INTO entries(id, generation, payload) VALUES (?, 0, ?)",
                ((index, payload) for index in range(1, rows + 1)),
            )


def advance_generation(path: str | Path, generation: int = 1) -> float:
    """Commit a multi-row update and its metadata generation atomically."""
    if type(generation) is not int or generation < 1:
        raise ValueError("generation must be a positive integer")
    started = time.perf_counter()
    with closing(connect(path)) as connection:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    "UPDATE entries SET generation = ?, payload = payload || 'y'",
                    (generation,),
                )
                connection.execute(
                    "UPDATE metadata SET generation = ? WHERE singleton = 1",
                    (generation,),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
    return time.perf_counter() - started


def verify_snapshot(path: str | Path) -> dict[str, Any]:
    """Check integrity and the cross-table generation invariant in a backup."""
    uri = f"{Path(path).resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        integrity = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
        metadata = connection.execute(
            "SELECT generation FROM metadata WHERE singleton = 1"
        ).fetchone()
        row = connection.execute(
            "SELECT COUNT(*), MIN(generation), MAX(generation) FROM entries"
        ).fetchone()
    if metadata is None or row is None:
        raise sqlite3.DatabaseError("backup is missing required rows")
    generation = int(metadata[0])
    if row[0] == 0 or row[1] is None or row[2] is None:
        raise sqlite3.DatabaseError("backup entries table is empty")
    count, minimum, maximum = int(row[0]), int(row[1]), int(row[2])
    return {
        "integrity": integrity,
        "generation": generation,
        "rows": count,
        "minimum_row_generation": minimum,
        "maximum_row_generation": maximum,
        "consistent": integrity == "ok" and minimum == maximum == generation,
    }


def backup_with_interleaved_writer(
    source_path: str | Path,
    destination_path: str | Path,
    *,
    pages_per_step: int = 1,
) -> dict[str, Any]:
    """Run SQLite's online backup while one WAL writer commits from its callback."""
    if type(pages_per_step) is not int or pages_per_step < 1:
        raise ValueError("pages_per_step must be a positive integer")
    destination = Path(destination_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    writer_seconds: float | None = None
    callback_count = 0

    def progress(_status: int, remaining: int, _total: int) -> None:
        nonlocal writer_seconds, callback_count
        callback_count += 1
        if writer_seconds is None and remaining > 0:
            writer_seconds = advance_generation(source_path)

    started = time.perf_counter()
    with closing(connect(source_path)) as source, closing(
        connect(destination)
    ) as target:
        source.backup(
            target,
            pages=pages_per_step,
            progress=progress,
            sleep=0.001,
        )
    backup_seconds = time.perf_counter() - started
    if writer_seconds is None:
        raise RuntimeError("backup completed before the interleaved writer callback")
    snapshot = verify_snapshot(destination)
    if not snapshot["consistent"]:
        raise AssertionError(f"backup captured a mixed generation: {snapshot}")
    return {
        "backup_ms": round(backup_seconds * 1_000, 3),
        "writer_commit_ms": round(writer_seconds * 1_000, 3),
        "progress_callbacks": callback_count,
        "snapshot": snapshot,
        "backup_bytes": destination.stat().st_size,
    }


def run_case(rows: int, payload_bytes: int, repeats: int) -> dict[str, Any]:
    if type(repeats) is not int or repeats < 1:
        raise ValueError("repeats must be a positive integer")
    samples: list[dict[str, Any]] = []
    for _ in range(repeats):
        with tempfile.TemporaryDirectory(prefix="sqlite-backup-contention-") as folder:
            source = Path(folder) / "source.sqlite"
            destination = Path(folder) / "backup.sqlite"
            initialize_database(source, rows=rows, payload_bytes=payload_bytes)
            samples.append(backup_with_interleaved_writer(source, destination))
    backup_times = sorted(item["backup_ms"] for item in samples)
    writer_times = sorted(item["writer_commit_ms"] for item in samples)
    p95_index = max(0, (95 * len(samples) + 99) // 100 - 1)
    return {
        "rows": rows,
        "payload_bytes": payload_bytes,
        "repeats": repeats,
        "backup_p50_ms": backup_times[len(backup_times) // 2],
        "backup_p95_ms": backup_times[p95_index],
        "writer_commit_p50_ms": writer_times[len(writer_times) // 2],
        "writer_commit_p95_ms": writer_times[p95_index],
        "samples": samples,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[1_000, 10_000])
    parser.add_argument("--payload-bytes", type=int, default=512)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    report = {
        "benchmark": "SQLite online backup with an interleaved WAL writer",
        "research_only": True,
        "results": [
            run_case(size, args.payload_bytes, args.repeats) for size in args.sizes
        ],
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
