"""Measure bounded claim-neighborhood recall under high-degree skew.

The probe mirrors the current newest-first relation cap and compares a
research-only stratified candidate selector. It does not call HUMANITY OS.
"""
from __future__ import annotations

import json
import sqlite3
import statistics
import time

PAGE_SIZE = 100
NODE_BUDGET = 50
SELECTED_NEIGHBORS = NODE_BUDGET - 1
AGE_BANDS = 10
SAMPLES = 15
DEGREES = (100, 1_000, 10_000)


def percentile_95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[int(0.95 * (len(ordered) - 1))]


def make_database(degree: int) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """CREATE TABLE claim_relations (
            id TEXT PRIMARY KEY,
            source_claim_id TEXT NOT NULL,
            target_claim_id TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            workspace_id TEXT NOT NULL
        )"""
    )
    connection.execute(
        "CREATE INDEX idx_rel_source_time "
        "ON claim_relations(source_claim_id, created_at DESC, id DESC)"
    )
    connection.executemany(
        "INSERT INTO claim_relations VALUES (?, ?, ?, ?, ?)",
        [
            (f"edge-{index:07d}", "root", f"node-{index:07d}", index, "workspace")
            for index in range(degree)
        ],
    )
    connection.commit()
    return connection


def current_candidates(connection: sqlite3.Connection) -> list[tuple]:
    return connection.execute(
        """SELECT id, created_at FROM claim_relations
           WHERE source_claim_id = ? AND workspace_id = ?
           ORDER BY created_at DESC, id DESC LIMIT ?""",
        ("root", "workspace", PAGE_SIZE),
    ).fetchall()


def stratified_candidates(
    connection: sqlite3.Connection, degree: int
) -> list[tuple]:
    """Sample ten rows from each recency decile, then interleave the bands."""
    per_band = PAGE_SIZE // AGE_BANDS
    bands: list[list[tuple]] = []
    for band in range(AGE_BANDS):
        offset = (degree * (band + 1) // AGE_BANDS) - per_band
        rows = connection.execute(
            """SELECT id, created_at FROM claim_relations
               WHERE source_claim_id = ? AND workspace_id = ?
               ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?""",
            ("root", "workspace", per_band, offset),
        ).fetchall()
        bands.append(rows)
    return [
        bands[band][index]
        for index in range(per_band)
        for band in range(AGE_BANDS)
    ]


def age_band_coverage(rows: list[tuple], degree: int) -> int:
    return len({min(AGE_BANDS - 1, row[1] * AGE_BANDS // degree) for row in rows})


def measure(function, repeats: int = SAMPLES) -> dict[str, float]:
    durations = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        function()
        durations.append((time.perf_counter_ns() - started) / 1_000_000)
    return {
        "p50_ms": round(statistics.median(durations), 4),
        "p95_ms": round(percentile_95(durations), 4),
    }


def keyset_page_count(connection: sqlite3.Connection, degree: int) -> int:
    cursor = None
    count = 0
    pages = 0
    while True:
        if cursor is None:
            rows = connection.execute(
                """SELECT id, created_at FROM claim_relations
                   WHERE source_claim_id = ? AND workspace_id = ?
                   ORDER BY created_at DESC, id DESC LIMIT ?""",
                ("root", "workspace", PAGE_SIZE),
            ).fetchall()
        else:
            rows = connection.execute(
                """SELECT id, created_at FROM claim_relations
                   WHERE source_claim_id = ? AND workspace_id = ?
                     AND (created_at < ? OR (created_at = ? AND id < ?))
                   ORDER BY created_at DESC, id DESC LIMIT ?""",
                (
                    "root", "workspace", cursor[1], cursor[1], cursor[0], PAGE_SIZE
                ),
            ).fetchall()
        if not rows:
            break
        count += len(rows)
        pages += 1
        cursor = rows[-1]
    assert count == degree
    return pages


def run() -> dict:
    results = []
    for degree in DEGREES:
        connection = make_database(degree)
        current = current_candidates(connection)
        stratified = stratified_candidates(connection, degree)
        assert len(current) == PAGE_SIZE
        assert len(stratified) == PAGE_SIZE
        assert len({row[0] for row in stratified}) == PAGE_SIZE
        current_selected = current[:SELECTED_NEIGHBORS]
        stratified_order = stratified[:SELECTED_NEIGHBORS]
        assert len({row[0] for row in stratified_order}) == SELECTED_NEIGHBORS
        results.append(
            {
                "degree": degree,
                "current_selected_age_bands": age_band_coverage(
                    current_selected, degree
                ),
                "stratified_selected_age_bands": age_band_coverage(
                    stratified_order, degree
                ),
                "current_selected_created_at": [
                    min(row[1] for row in current_selected),
                    max(row[1] for row in current_selected),
                ],
                "stratified_selected_created_at": [
                    min(row[1] for row in stratified_order),
                    max(row[1] for row in stratified_order),
                ],
                "current_page_latency": measure(
                    lambda connection=connection: current_candidates(connection)
                ),
                "stratified_100_candidate_latency": measure(
                    lambda connection=connection, degree=degree: stratified_candidates(connection, degree)
                ),
                "keyset_pages_for_full_coverage": keyset_page_count(
                    connection, degree
                ),
            }
        )
        connection.close()
    return {
        "method": {
            "sqlite": sqlite3.sqlite_version,
            "page_size": PAGE_SIZE,
            "node_budget": NODE_BUDGET,
            "neighbors_selected_after_root": SELECTED_NEIGHBORS,
            "age_bands": AGE_BANDS,
            "repeats": SAMPLES,
            "degrees": DEGREES,
        },
        "results": results,
        "limits": [
            "In-memory synthetic star graph; no production store or visibility joins.",
            "Stratified selection uses ten OFFSET queries and is not a drop-in implementation.",
            "Latency is host-specific microbenchmark data, not production SLO evidence.",
            "The model assumes every returned neighbor is visible and eligible.",
        ],
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
