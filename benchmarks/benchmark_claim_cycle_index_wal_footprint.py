"""Measure retained SQLite WAL footprint for claim-cycle writer contention.

Run with: python benchmarks/benchmark_claim_cycle_index_wal_footprint.py
Synthetic file-backed fixture only; never opens an application database.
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

SCHEMA = """
CREATE TABLE claims (
    id TEXT PRIMARY KEY, knowledge_id TEXT NOT NULL, created_at TEXT NOT NULL,
    payload TEXT NOT NULL, workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
);
CREATE TABLE claim_relations (
    id TEXT PRIMARY KEY,
    source_claim_id TEXT NOT NULL REFERENCES claims(id),
    target_claim_id TEXT NOT NULL REFERENCES claims(id),
    relation TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL,
    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
    UNIQUE(source_claim_id, target_claim_id, relation),
    CHECK(source_claim_id <> target_claim_id)
);
CREATE INDEX idx_claim_relations_source
    ON claim_relations(source_claim_id, created_at DESC);
CREATE INDEX idx_claim_relations_target
    ON claim_relations(target_claim_id, created_at DESC);
"""
CYCLE_SQL = """WITH RECURSIVE reachable(claim_id) AS (
    SELECT target_claim_id FROM claim_relations
    WHERE source_claim_id = ? AND relation = 'depends_on' AND workspace_id = ?
    UNION
    SELECT edge.target_claim_id FROM claim_relations AS edge
    JOIN reachable ON edge.source_claim_id = reachable.claim_id
    WHERE edge.relation = 'depends_on' AND edge.workspace_id = ?
)
SELECT 1 FROM reachable WHERE claim_id = ? LIMIT 1"""


def run_case(*, candidate: bool, workers: int, transactions: int, seed: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as directory:
        database = Path(directory) / "wal-footprint.sqlite3"
        keeper = sqlite3.connect(database, timeout=30)
        keeper.execute("PRAGMA journal_mode=WAL")
        keeper.execute("PRAGMA synchronous=NORMAL")
        keeper.execute("PRAGMA wal_autocheckpoint=0")
        keeper.execute("PRAGMA foreign_keys=ON")
        keeper.executescript(SCHEMA)
        if candidate:
            keeper.execute(
                "CREATE INDEX idx_claim_relations_cycle_probe ON claim_relations"
                "(source_claim_id, relation, workspace_id, target_claim_id)"
            )
        row_count = max(2_000, workers * transactions * 3)
        keeper.executemany(
            "INSERT INTO claims VALUES (?, ?, ?, ?, ?)",
            [(f"claim-{i}", "knowledge-1", "2026-01-01", "{}", "workspace:local-owner")
             for i in range(row_count)],
        )
        keeper.executemany(
            """INSERT INTO claim_relations
               (id, source_claim_id, target_claim_id, relation, created_at, payload, workspace_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [(f"seed-{i}", f"claim-{i}", f"claim-{i+1}", "depends_on", "2026-01-01", "{}",
              "workspace:local-owner") for i in range(row_count - 1)],
        )
        keeper.commit()
        keeper.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        barrier = threading.Barrier(workers)
        errors: list[str] = []
        latencies: list[float] = []
        rejected = 0
        accepted = 0
        lock = threading.Lock()

        def writer(worker_id: int) -> None:
            nonlocal rejected, accepted
            connection = sqlite3.connect(database, timeout=30)
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA wal_autocheckpoint=0")
            connection.execute("PRAGMA foreign_keys=ON")
            rng = random.Random(seed + worker_id)
            local_latencies: list[float] = []
            local_errors: list[str] = []
            local_rejected = 0
            local_accepted = 0
            barrier.wait()
            for sequence in range(transactions):
                source = rng.randrange(row_count)
                target = (source + 2 + rng.randrange(row_count - 2)) % row_count
                started = time.perf_counter()
                try:
                    connection.execute("BEGIN IMMEDIATE")
                    cycle = connection.execute(
                        CYCLE_SQL,
                        (f"claim-{target}", "workspace:local-owner", "workspace:local-owner",
                         f"claim-{source}"),
                    ).fetchone()
                    if cycle is not None:
                        connection.rollback()
                        local_rejected += 1
                    else:
                        connection.execute(
                            """INSERT INTO claim_relations
                               (id, source_claim_id, target_claim_id, relation, created_at, payload,
                                workspace_id) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                            (f"writer-{worker_id}-{sequence}", f"claim-{source}", f"claim-{target}",
                             "depends_on", "2026-01-02", "{}", "workspace:local-owner"),
                        )
                        connection.commit()
                        local_accepted += 1
                except (sqlite3.IntegrityError, sqlite3.OperationalError) as exc:
                    connection.rollback()
                    local_errors.append(f"{type(exc).__name__}: {exc}")
                finally:
                    local_latencies.append((time.perf_counter() - started) * 1000)
            connection.close()
            with lock:
                latencies.extend(local_latencies)
                errors.extend(local_errors)
                rejected += local_rejected
                accepted += local_accepted

        started = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(writer, range(workers)))
        elapsed = time.perf_counter() - started

        # Keeper remains open, so the WAL sidecar can be sampled before checkpoint.
        wal_path = Path(str(database) + "-wal")
        main_before = database.stat().st_size
        wal_before = wal_path.stat().st_size if wal_path.exists() else 0
        checkpoint_full = tuple(keeper.execute("PRAGMA wal_checkpoint(FULL)").fetchone())
        checkpoint_truncate = tuple(keeper.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())
        main_after = database.stat().st_size
        wal_after = wal_path.stat().st_size if wal_path.exists() else 0
        keeper.close()
        return {
            "candidate_index": candidate, "workers": workers, "attempts": len(latencies),
            "accepted_inserts": accepted, "cycle_rejections": rejected, "errors": errors,
            "elapsed_seconds": round(elapsed, 4),
            "throughput_attempts_per_second": round(len(latencies) / elapsed, 1),
            "p50_ms": round(statistics.median(latencies), 3),
            "wal_bytes_before_checkpoint": wal_before,
            "main_db_bytes_before_checkpoint": main_before,
            "combined_bytes_before_checkpoint": wal_before + main_before,
            "checkpoint_full_busy_log_checkpointed": checkpoint_full,
            "checkpoint_truncate_busy_log_checkpointed": checkpoint_truncate,
            "main_db_bytes_after_truncate": main_after,
            "wal_bytes_after_truncate": wal_after,
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--transactions", type=int, default=240)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 4, 8])
    args = parser.parse_args()
    if args.transactions < 1 or args.repeats < 1 or any(n < 1 for n in args.workers):
        parser.error("transactions, repeats, and worker counts must be positive")
    cases = [(candidate, workers, repeat) for repeat in range(args.repeats)
             for workers in args.workers for candidate in (False, True)]
    random.Random(20261222).shuffle(cases)
    results = [run_case(candidate=candidate, workers=workers,
                        transactions=args.transactions, seed=20261222 + repeat * 1000)
               for candidate, workers, repeat in cases]
    print(json.dumps({"sqlite_version": sqlite3.sqlite_version,
                      "transactions_per_worker": args.transactions,
                      "repeats": args.repeats, "results": results}, indent=2))


if __name__ == "__main__":
    main()
