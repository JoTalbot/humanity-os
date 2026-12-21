"""Benchmark split endpoint Top-K reads against SQLite's bidirectional OR query."""
from __future__ import annotations

import hashlib
import heapq
import json
import platform
import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

ROWS = 60_000
CLAIMS = 600
WORKSPACES = 8
LIMITS = (10, 100)
REPETITIONS = 7
PROBES_PER_REPETITION = 160
SEED = 20261221

OR_QUERY = """SELECT id, created_at FROM claim_relations
WHERE workspace_id = ? AND (source_claim_id = ? OR target_claim_id = ?)
ORDER BY created_at DESC, id DESC LIMIT ?"""
SOURCE_QUERY = """SELECT id, created_at FROM claim_relations
WHERE workspace_id = ? AND source_claim_id = ?
ORDER BY created_at DESC, id DESC LIMIT ?"""
TARGET_QUERY = """SELECT id, created_at FROM claim_relations
WHERE workspace_id = ? AND target_claim_id = ?
ORDER BY created_at DESC, id DESC LIMIT ?"""


def choose_claim(rng: random.Random, skewed: bool) -> int:
    if skewed and rng.random() < 0.8:
        return rng.randrange(max(1, CLAIMS // 20))
    return rng.randrange(CLAIMS)


def build_database(path: Path, composite: bool, skewed: bool) -> None:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute(
        """CREATE TABLE claim_relations (
            id TEXT PRIMARY KEY,
            source_claim_id TEXT NOT NULL,
            target_claim_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            CHECK(source_claim_id <> target_claim_id)
        )"""
    )
    if composite:
        connection.execute(
            "CREATE INDEX idx_source_workspace_time_id ON "
            "claim_relations(source_claim_id, workspace_id, created_at DESC, id DESC)"
        )
        connection.execute(
            "CREATE INDEX idx_target_workspace_time_id ON "
            "claim_relations(target_claim_id, workspace_id, created_at DESC, id DESC)"
        )
    else:
        connection.execute(
            "CREATE INDEX idx_claim_relations_source ON "
            "claim_relations(source_claim_id, created_at DESC)"
        )
        connection.execute(
            "CREATE INDEX idx_claim_relations_target ON "
            "claim_relations(target_claim_id, created_at DESC)"
        )

    rng = random.Random(SEED)
    rows = []
    for index in range(ROWS):
        source = choose_claim(rng, skewed)
        target = choose_claim(rng, skewed)
        while target == source:
            target = choose_claim(rng, skewed)
        rows.append(
            (
                f"rel-{index:07d}",
                f"claim-{source:04d}",
                f"claim-{target:04d}",
                f"2026-12-{1 + index % 20:02d}T{index % 24:02d}:"
                f"{index % 60:02d}:{index % 60:02d}Z",
                "{}",
                f"workspace-{index % WORKSPACES}",
            )
        )
    connection.executemany(
        "INSERT INTO claim_relations VALUES (?, ?, ?, ?, ?, ?)", rows
    )
    connection.commit()
    connection.close()


def split_top_k(
    connection: sqlite3.Connection, workspace: str, claim_id: str, limit: int
) -> list[tuple[str, str]]:
    source_rows = connection.execute(
        SOURCE_QUERY, (workspace, claim_id, limit)
    ).fetchall()
    target_rows = connection.execute(
        TARGET_QUERY, (workspace, claim_id, limit)
    ).fetchall()
    source_ids = {row[0] for row in source_rows}
    target_ids = {row[0] for row in target_rows}
    if source_ids & target_ids:
        raise AssertionError("endpoint branches unexpectedly overlap")
    return heapq.nlargest(
        limit, (*source_rows, *target_rows), key=lambda row: (row[1], row[0])
    )


def plan(connection: sqlite3.Connection, query: str, params: tuple) -> list[str]:
    return [
        str(row[3])
        for row in connection.execute("EXPLAIN QUERY PLAN " + query, params)
    ]


def measure_all(
    baseline_path: Path,
    composite_path: Path,
    probes: list[tuple[str, str]],
    limit: int,
    skewed: bool,
) -> dict[str, dict[str, object]]:
    baseline = sqlite3.connect(baseline_path)
    composite = sqlite3.connect(composite_path)
    baseline.execute("PRAGMA cache_size = -32768")
    composite.execute("PRAGMA cache_size = -32768")

    strategies = {
        "baseline_or": (
            baseline,
            lambda connection, workspace, claim_id: connection.execute(
                OR_QUERY, (workspace, claim_id, claim_id, limit)
            ).fetchall(),
        ),
        "composite_or": (
            composite,
            lambda connection, workspace, claim_id: connection.execute(
                OR_QUERY, (workspace, claim_id, claim_id, limit)
            ).fetchall(),
        ),
        "split_top_k": (
            composite,
            lambda connection, workspace, claim_id: split_top_k(
                connection, workspace, claim_id, limit
            ),
        ),
    }
    plans = {
        "baseline_or": {
            "query": plan(
                baseline,
                OR_QUERY,
                ("workspace-0", "claim-0007", "claim-0007", limit),
            )
        },
        "composite_or": {
            "query": plan(
                composite,
                OR_QUERY,
                ("workspace-0", "claim-0007", "claim-0007", limit),
            )
        },
        "split_top_k": {
            "source": plan(
                composite,
                SOURCE_QUERY,
                ("workspace-0", "claim-0007", limit),
            ),
            "target": plan(
                composite,
                TARGET_QUERY,
                ("workspace-0", "claim-0007", limit),
            ),
        },
    }

    for connection, runner in strategies.values():
        for workspace, claim_id in probes[:20]:
            runner(connection, workspace, claim_id)

    timings = {name: [] for name in strategies}
    order_rng = random.Random(SEED + limit + int(skewed))
    for _ in range(REPETITIONS):
        order = list(strategies)
        order_rng.shuffle(order)
        for name in order:
            connection, runner = strategies[name]
            started = time.perf_counter()
            observed = [
                runner(connection, workspace, claim_id)
                for workspace, claim_id in probes
            ]
            timings[name].append((time.perf_counter() - started) * 1000)
            if not observed:
                raise AssertionError("empty probe workload")

    baseline.close()
    composite.close()
    return {
        name: {
            "median_ms": round(statistics.median(samples), 3),
            "min_ms": round(min(samples), 3),
            "max_ms": round(max(samples), 3),
            "query_plan": plans[name],
        }
        for name, samples in timings.items()
    }


def validate_equivalence(
    baseline_path: Path,
    composite_path: Path,
    probes: list[tuple[str, str]],
    limit: int,
) -> dict[str, str]:
    baseline = sqlite3.connect(baseline_path)
    candidate = sqlite3.connect(composite_path)
    signatures = {}
    for strategy in ("baseline_or", "composite_or", "split_top_k"):
        observed = []
        for workspace, claim_id in probes:
            if strategy == "baseline_or":
                rows = baseline.execute(
                    OR_QUERY, (workspace, claim_id, claim_id, limit)
                ).fetchall()
            elif strategy == "composite_or":
                rows = candidate.execute(
                    OR_QUERY, (workspace, claim_id, claim_id, limit)
                ).fetchall()
            else:
                rows = split_top_k(candidate, workspace, claim_id, limit)
            observed.append(tuple(row[0] for row in rows))
        signatures[strategy] = hashlib.sha256(
            "\n".join(",".join(rows) for rows in observed).encode()
        ).hexdigest()
    baseline.close()
    candidate.close()
    if len(set(signatures.values())) != 1:
        raise AssertionError(f"ordered Top-K result mismatch: {signatures}")
    return signatures


def main() -> None:
    output = []
    with tempfile.TemporaryDirectory(prefix="humanity-graph-topk-") as directory:
        root = Path(directory)
        for skewed in (False, True):
            baseline = root / f"baseline-{skewed}.sqlite"
            composite = root / f"composite-{skewed}.sqlite"
            build_database(baseline, composite=False, skewed=skewed)
            build_database(composite, composite=True, skewed=skewed)
            probe_rng = random.Random(SEED + int(skewed))
            probes = [
                (
                    f"workspace-{probe_rng.randrange(WORKSPACES)}",
                    f"claim-{choose_claim(probe_rng, skewed):04d}",
                )
                for _ in range(PROBES_PER_REPETITION)
            ]
            for limit in LIMITS:
                signatures = validate_equivalence(
                    baseline, composite, probes, limit
                )
                results = measure_all(
                    baseline, composite, probes, limit, skewed
                )
                output.append(
                    {
                        "distribution": "skewed" if skewed else "uniform",
                        "limit": limit,
                        "rows": ROWS,
                        "probes": len(probes),
                        "repetitions": REPETITIONS,
                        "ordered_result_signatures": signatures,
                        "strategies": results,
                    }
                )
    print(
        json.dumps(
            {
                "environment": {
                    "python": platform.python_version(),
                    "sqlite": sqlite3.sqlite_version,
                    "platform": platform.platform(),
                },
                "scenarios": output,
                "interpretation": (
                    "Synthetic query-shape experiment only. Timing is local and "
                    "does not justify a production query or index change."
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
