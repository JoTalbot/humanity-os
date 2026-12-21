"""Compare SQLite index layouts for bounded bidirectional graph adjacency reads."""
from __future__ import annotations

import hashlib
import json
import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

ROWS = 60_000
HUBS = 600
LIMIT = 100
REPETITIONS = 9
QUERIES_PER_REPETITION = 300

QUERY = """SELECT id, payload FROM claim_relations
WHERE workspace_id = ? AND (source_claim_id = ? OR target_claim_id = ?)
ORDER BY created_at DESC, id DESC LIMIT ?"""


def build_database(path: Path, candidate: bool) -> None:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("""CREATE TABLE claim_relations (
        id TEXT PRIMARY KEY, source_claim_id TEXT NOT NULL,
        target_claim_id TEXT NOT NULL, created_at TEXT NOT NULL,
        payload TEXT NOT NULL, workspace_id TEXT NOT NULL
    )""")
    if candidate:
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
    rng = random.Random(20261221)
    rows = []
    for index in range(ROWS):
        source = rng.randrange(HUBS)
        target = rng.randrange(HUBS)
        rows.append((
            f"rel-{index:07d}", f"claim-{source:04d}", f"claim-{target:04d}",
            f"2026-12-{1 + index % 20:02d}T{index % 24:02d}:{index % 60:02d}:00Z",
            "{}", "workspace-a" if index % 5 else "workspace-b",
        ))
    connection.executemany(
        "INSERT INTO claim_relations VALUES (?, ?, ?, ?, ?, ?)", rows
    )
    connection.commit()
    connection.close()


def measure(path: Path) -> dict[str, object]:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA cache_size = -32768")
    plans = connection.execute(
        "EXPLAIN QUERY PLAN " + QUERY,
        ("workspace-a", "claim-0007", "claim-0007", LIMIT),
    ).fetchall()
    rng = random.Random(17)
    probes = [f"claim-{rng.randrange(HUBS):04d}" for _ in range(QUERIES_PER_REPETITION)]
    for claim_id in probes:
        connection.execute(QUERY, ("workspace-a", claim_id, claim_id, LIMIT)).fetchall()
    samples = []
    reference = None
    for _ in range(REPETITIONS):
        started = time.perf_counter()
        observed = []
        for claim_id in probes:
            rows = connection.execute(
                QUERY, ("workspace-a", claim_id, claim_id, LIMIT)
            ).fetchall()
            observed.append(tuple(row[0] for row in rows))
        samples.append((time.perf_counter() - started) * 1000)
        if reference is None:
            reference = observed
        elif observed != reference:
            raise AssertionError("query result order differs between repetitions")
    connection.close()
    return {
        "median_ms": round(statistics.median(samples), 3),
        "min_ms": round(min(samples), 3),
        "max_ms": round(max(samples), 3),
        "query_plan": [row[3] for row in plans],
        "result_rows_per_probe": sum(len(rows) for rows in reference or []) // len(probes),
        "result_signature": hashlib.sha256(
            "\n".join(",".join(rows) for rows in reference or []).encode()
        ).hexdigest(),
    }


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-graph-index-") as directory:
        root = Path(directory)
        baseline = root / "baseline.sqlite"
        candidate = root / "candidate.sqlite"
        build_database(baseline, candidate=False)
        build_database(candidate, candidate=True)
        baseline_result = measure(baseline)
        candidate_result = measure(candidate)
        if baseline_result["result_signature"] != candidate_result["result_signature"]:
            raise AssertionError("baseline and candidate query results are not equivalent")
        print(json.dumps({
            "fixture": {
                "rows": ROWS, "hub_claims": HUBS, "workspace_a_fraction": 0.8,
                "limit": LIMIT, "repetitions": REPETITIONS,
                "queries_per_repetition": QUERIES_PER_REPETITION,
            },
            "baseline_current_indexes": baseline_result,
            "candidate_workspace_and_tie_break_indexes": candidate_result,
            "timing_ratio_baseline_over_candidate": round(
                baseline_result["median_ms"] / candidate_result["median_ms"], 3
            ),
            "interpretation": (
                "Synthetic local query-shape experiment only; no production schema, "
                "throughput, or index-migration recommendation."
            ),
        }, indent=2))


if __name__ == "__main__":
    main()
