"""Measure storage and append-write costs of the candidate claim-cycle index.

Run: python benchmarks/benchmark_claim_cycle_index_write_cost.py
This is a synthetic SQLite fixture, not an application or production benchmark.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path


def build_rows(count: int) -> list[tuple[str, str, str, str, str, str, str]]:
    rows = []
    for index in range(count):
        rows.append(
            (
                f"r{index:08d}",
                f"c{index // 8 + 100_000:08d}",
                f"c{index:08d}",
                "depends_on" if index % 3 else "supports",
                "2026-12-22T00:00:00",
                '{"benchmark":"claim-cycle-index"}',
                "workspace:a" if index % 5 else "workspace:b",
            )
        )
    return rows


def run_once(count: int, candidate: bool) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="claim-cycle-index-") as directory:
        database = Path(directory) / "benchmark.sqlite"
        connection = sqlite3.connect(database)
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.execute(
            """CREATE TABLE claim_relations (
                id TEXT PRIMARY KEY,
                source_claim_id TEXT NOT NULL,
                target_claim_id TEXT NOT NULL,
                relation TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL,
                workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
                UNIQUE(source_claim_id, target_claim_id, relation),
                CHECK(source_claim_id <> target_claim_id)
            )"""
        )
        connection.execute(
            "CREATE INDEX idx_claim_relations_source "
            "ON claim_relations(source_claim_id, created_at DESC)"
        )
        connection.execute(
            "CREATE INDEX idx_claim_relations_target "
            "ON claim_relations(target_claim_id, created_at DESC)"
        )
        if candidate:
            connection.execute(
                "CREATE INDEX idx_claim_relations_cycle_cover "
                "ON claim_relations("
                "source_claim_id, relation, workspace_id, target_claim_id)"
            )
        connection.commit()

        rows = build_rows(count)
        started = time.perf_counter()
        for offset in range(0, count, 1_000):
            connection.executemany(
                "INSERT INTO claim_relations VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows[offset : offset + 1_000],
            )
            connection.commit()
        elapsed = time.perf_counter() - started

        wal_path = Path(f"{database}-wal")
        wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.commit()
        database_bytes = database.stat().st_size
        try:
            index_sizes: dict[str, int] | None = dict(
                connection.execute(
                    """SELECT name, SUM(pgsize) FROM dbstat
                       WHERE name NOT LIKE 'sqlite_%' GROUP BY name"""
                ).fetchall()
            )
        except sqlite3.OperationalError:
            # SQLite builds may omit the optional dbstat virtual table.
            index_sizes = None
        connection.close()
        return {
            "candidate_index": candidate,
            "inserted_rows": count,
            "insert_commit_seconds": round(elapsed, 6),
            "rows_per_second": round(count / elapsed),
            "wal_bytes_before_checkpoint": wal_bytes,
            "database_bytes_after_checkpoint": database_bytes,
            "dbstat_bytes": index_sizes,
        }


def nearest_rank(values: list[float], fraction: float) -> float:
    """Return the nearest-rank percentile (rank = ceil(p * n))."""
    if not values:
        raise ValueError("values must not be empty")
    if not 0 < fraction <= 1:
        raise ValueError("fraction must be in the interval (0, 1]")
    ordered = sorted(values)
    return ordered[math.ceil(fraction * len(ordered)) - 1]


def run_size(count: int, repeats: int, seed: int) -> dict[str, object]:
    order = [False, True] * repeats
    random.Random(seed + count).shuffle(order)
    results = {"baseline": [], "candidate": []}
    for candidate in order:
        key = "candidate" if candidate else "baseline"
        results[key].append(run_once(count, candidate))

    summary = {}
    for key, samples in results.items():
        elapsed = [sample["insert_commit_seconds"] for sample in samples]
        throughput = [sample["rows_per_second"] for sample in samples]
        summary[key] = {
            "median_insert_commit_seconds": round(statistics.median(elapsed), 6),
            "nearest_rank_p95_seconds": round(nearest_rank(elapsed, 0.95), 6),
            "median_rows_per_second": round(statistics.median(throughput)),
            "database_bytes_after_checkpoint": samples[0][
                "database_bytes_after_checkpoint"
            ],
            "wal_bytes_before_checkpoint": samples[0]["wal_bytes_before_checkpoint"],
            "dbstat_bytes": samples[0]["dbstat_bytes"],
            "runs": samples,
        }
    return {"rows": count, "summary": summary}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, nargs="+", default=[10_000, 50_000])
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261222)
    args = parser.parse_args()
    if any(count < 1_000 for count in args.rows) or args.repeats < 3:
        parser.error("rows must be >= 1000 and repeats must be >= 3")
    report = {
        "benchmark": "claim-cycle-index-write-cost",
        "python": __import__("platform").python_version(),
        "sqlite": sqlite3.sqlite_version,
        "journal_mode": "WAL",
        "synchronous": "NORMAL",
        "batch_size": 1_000,
        "results": [
            run_size(count, args.repeats, args.seed) for count in args.rows
        ],
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
