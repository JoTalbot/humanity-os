"""Synthetic SQLite experiment for reasoning-comparison write atomicity.

This is a transaction-shape prototype, not a production ReasoningEngine benchmark.
It models reasoning_runs and resource_authorship. Run with:
python benchmarks/benchmark_reasoning_atomicity.py
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time


def database(*, inject_failure: bool = False) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript(
        """
        CREATE TABLE reasoning_runs (
            id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            workspace_id TEXT NOT NULL
        );
        CREATE TABLE resource_authorship (
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            actor_kind TEXT NOT NULL,
            actor_id TEXT,
            visibility TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (resource_type, resource_id)
        );
        CREATE TRIGGER reasoning_runs_no_update
        BEFORE UPDATE ON reasoning_runs
        BEGIN SELECT RAISE(ABORT, 'reasoning runs are append-only'); END;
        CREATE TRIGGER reasoning_runs_no_delete
        BEFORE DELETE ON reasoning_runs
        BEGIN SELECT RAISE(ABORT, 'reasoning runs are append-only'); END;
        """
    )
    if inject_failure:
        connection.executescript(
            """
            CREATE TRIGGER fail_second_run
            BEFORE INSERT ON reasoning_runs
            WHEN NEW.id = 'fail-2'
            BEGIN SELECT RAISE(ABORT, 'injected second-run failure'); END;
            """
        )
    connection.commit()
    return connection


def insert_pair(connection: sqlite3.Connection, run_id: str) -> None:
    connection.execute(
        "INSERT INTO reasoning_runs(id, payload, workspace_id) VALUES (?, ?, ?)",
        (run_id, '{"status":"completed"}', "workspace:fixture"),
    )
    connection.execute(
        """INSERT INTO resource_authorship(
               resource_type, resource_id, workspace_id, actor_kind, actor_id,
               visibility, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            "reasoning_runs", run_id, "workspace:fixture", "human",
            "principal:fixture", "workspace", "2026-12-22T00:00:00+00:00",
        ),
    )


def counts(connection: sqlite3.Connection) -> tuple[int, int]:
    runs = connection.execute("SELECT count(*) FROM reasoning_runs").fetchone()[0]
    authorship = connection.execute(
        "SELECT count(*) FROM resource_authorship"
    ).fetchone()[0]
    return runs, authorship


def failure_injection_probe() -> dict[str, tuple[int, int]]:
    """Contrast per-run commits with one transaction for the full batch."""
    outcomes: dict[str, tuple[int, int]] = {}
    for mode in ("per_run", "batch"):
        connection = database(inject_failure=True)
        try:
            if mode == "per_run":
                for index in range(3):
                    with connection:
                        run_id = "fail-2" if index == 1 else f"run-{index + 1}"
                        insert_pair(connection, run_id)
            else:
                with connection:
                    for index in range(3):
                        run_id = "fail-2" if index == 1 else f"run-{index + 1}"
                        insert_pair(connection, run_id)
        except sqlite3.IntegrityError:
            pass
        outcomes[mode] = counts(connection)
        connection.close()
    assert outcomes == {"per_run": (1, 1), "batch": (0, 0)}, outcomes
    return outcomes


def percentile(samples: list[float], fraction: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, int(fraction * (len(ordered) - 1)))]


def timed_operation(
    connection: sqlite3.Connection, root_count: int, mode: str, iteration: int
) -> float:
    run_ids = [
        f"{mode}-{root_count}-{iteration}-{index}" for index in range(root_count)
    ]
    started = time.perf_counter_ns()
    if mode == "per_run":
        for run_id in run_ids:
            with connection:
                insert_pair(connection, run_id)
    else:
        with connection:
            for run_id in run_ids:
                insert_pair(connection, run_id)
    return (time.perf_counter_ns() - started) / 1_000_000


def benchmark(rounds: int) -> list[dict[str, int | float | str]]:
    results = []
    for root_count in (2, 5, 10):
        for mode in ("per_run", "batch"):
            connection = database()
            samples = [
                timed_operation(connection, root_count, mode, iteration)
                for iteration in range(rounds)
            ]
            results.append(
                {
                    "roots": root_count,
                    "mode": mode,
                    "rounds": rounds,
                    "p50_ms": round(statistics.median(samples), 6),
                    "p95_ms": round(percentile(samples, 0.95), 6),
                    "transactions_per_comparison": (
                        root_count if mode == "per_run" else 1
                    ),
                }
            )
            connection.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=300)
    args = parser.parse_args()
    if not 10 <= args.rounds <= 100_000:
        parser.error("--rounds must be between 10 and 100000")
    print(json.dumps(
        {
            "failure_injection": failure_injection_probe(),
            "benchmark": benchmark(args.rounds),
            "evidence_boundary": (
                "in-memory synthetic SQLite transaction-shape experiment; "
                "not production schema, API, filesystem, WAL, or concurrency evidence"
            ),
        },
        indent=2,
    ))


if __name__ == "__main__":
    main()
