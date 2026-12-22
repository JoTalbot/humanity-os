"""Probe SQLite writer contention for the claim dependency cycle-check path.

Run with: python benchmarks/benchmark_claim_cycle_index_contention.py
This is a synthetic, file-backed workload; it does not open an application database.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import random
import sqlite3
import statistics
import tempfile
import threading
import time
from pathlib import Path

CYCLE_SQL = """WITH RECURSIVE reachable(claim_id) AS (
    SELECT target_claim_id FROM claim_relations
    WHERE source_claim_id = ? AND relation = 'depends_on'
      AND workspace_id = ?
    UNION
    SELECT edge.target_claim_id
    FROM claim_relations AS edge
    JOIN reachable ON edge.source_claim_id = reachable.claim_id
    WHERE edge.relation = 'depends_on' AND edge.workspace_id = ?
)
SELECT 1 FROM reachable WHERE claim_id = ? LIMIT 1"""

SCHEMA = """
CREATE TABLE claims (
    id TEXT PRIMARY KEY,
    knowledge_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
);
CREATE TABLE claim_relations (
    id TEXT PRIMARY KEY,
    source_claim_id TEXT NOT NULL REFERENCES claims(id),
    target_claim_id TEXT NOT NULL REFERENCES claims(id),
    relation TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
    UNIQUE(source_claim_id, target_claim_id, relation),
    CHECK(source_claim_id <> target_claim_id)
);
CREATE INDEX idx_claim_relations_source
    ON claim_relations(source_claim_id, created_at DESC);
CREATE INDEX idx_claim_relations_target
    ON claim_relations(target_claim_id, created_at DESC);
"""

def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, int((p / 100) * len(ordered) + 0.999999) - 1))]

def run_case(
    *, candidate_index: bool, workers: int, transactions: int, seed: int
) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as directory:
        database = Path(directory) / "contention.sqlite3"
        setup = sqlite3.connect(database)
        setup.execute("PRAGMA journal_mode = WAL")
        setup.execute("PRAGMA synchronous = NORMAL")
        setup.execute("PRAGMA foreign_keys = ON")
        setup.executescript(SCHEMA)
        if candidate_index:
            setup.execute(
                "CREATE INDEX idx_claim_relations_cycle_probe "
                "ON claim_relations(source_claim_id, relation, workspace_id, target_claim_id)"
            )
        row_count = max(2_000, workers * transactions * 3)
        setup.executemany(
            "INSERT INTO claims VALUES (?, ?, ?, ?, ?)",
            [
                (f"claim-{i}", "knowledge-1", "2026-01-01T00:00:00", "{}",
                 "workspace:local-owner")
                for i in range(row_count)
            ],
        )
        setup.executemany(
            """INSERT INTO claim_relations
               (id, source_claim_id, target_claim_id, relation, created_at,
                payload, workspace_id) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (f"seed-{i}", f"claim-{i}", f"claim-{i + 1}", "depends_on",
                 "2026-01-01T00:00:00", "{}", "workspace:local-owner")
                for i in range(row_count - 1)
            ],
        )
        setup.commit()
        setup.close()

        barrier = threading.Barrier(workers)
        latencies: list[float] = []
        errors: list[str] = []
        result_lock = threading.Lock()
        cycle_rejections: list[int] = []

        def writer(worker_id: int) -> None:
            connection = sqlite3.connect(database, timeout=30)
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA synchronous = NORMAL")
            rng = random.Random(seed + worker_id)
            local_latencies: list[float] = []
            local_errors: list[str] = []
            rejected_cycles = 0
            barrier.wait()
            for sequence in range(transactions):
                source = rng.randrange(row_count)
                target = (source + 2 + rng.randrange(row_count - 2)) % row_count
                started = time.perf_counter()
                try:
                    connection.execute("BEGIN IMMEDIATE")
                    cycle = connection.execute(
                        CYCLE_SQL,
                        (f"claim-{target}", "workspace:local-owner",
                         "workspace:local-owner", f"claim-{source}"),
                    ).fetchone()
                    if cycle is not None:
                        connection.rollback()
                        rejected_cycles += 1
                        continue
                    connection.execute(
                        """INSERT INTO claim_relations
                           (id, source_claim_id, target_claim_id, relation,
                            created_at, payload, workspace_id)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (f"writer-{worker_id}-{sequence}", f"claim-{source}",
                         f"claim-{target}", "depends_on",
                         "2026-01-02T00:00:00", "{}", "workspace:local-owner"),
                    )
                    connection.commit()
                except sqlite3.IntegrityError as exc:
                    connection.rollback()
                    local_errors.append(type(exc).__name__)
                except sqlite3.OperationalError as exc:
                    connection.rollback()
                    local_errors.append(type(exc).__name__ + ": " + str(exc))
                finally:
                    local_latencies.append((time.perf_counter() - started) * 1000)
            connection.close()
            with result_lock:
                latencies.extend(local_latencies)
                errors.extend(local_errors)
                cycle_rejections.append(rejected_cycles)

        started = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(writer, range(workers)))
        elapsed = time.perf_counter() - started
        return {
            "candidate_index": candidate_index,
            "workers": workers,
            "transactions": len(latencies),
            "errors": len(errors),
            "cycle_rejections": sum(cycle_rejections),
            "accepted_inserts": len(latencies) - sum(cycle_rejections) - len(errors),
            "elapsed_seconds": round(elapsed, 4),
            "throughput_tx_per_second": round(len(latencies) / elapsed, 1),
            "p50_ms": round(statistics.median(latencies), 3),
            "p95_ms": round(percentile(latencies, 95), 3),
            "p99_ms": round(percentile(latencies, 99), 3),
            "database_bytes": database.stat().st_size,
        }

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--transactions", type=int, default=120)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 8])
    args = parser.parse_args()
    if args.transactions < 1 or args.repeats < 1 or any(n < 1 for n in args.workers):
        parser.error("transactions, repeats, and worker counts must be positive")
    cases = [
        (index, workers, repeat)
        for repeat in range(args.repeats)
        for workers in args.workers
        for index in (False, True)
    ]
    random.Random(20261222).shuffle(cases)
    results = [
        run_case(
            candidate_index=index, workers=workers,
            transactions=args.transactions, seed=20261222 + repeat * 1000,
        )
        for index, workers, repeat in cases
    ]
    print(json.dumps({
        "python_sqlite_version": sqlite3.sqlite_version,
        "transactions_per_worker": args.transactions,
        "repeats": args.repeats,
        "results": results,
    }, indent=2))

if __name__ == "__main__":
    main()
