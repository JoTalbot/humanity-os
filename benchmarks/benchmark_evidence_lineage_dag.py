"""Benchmark bounded evidence-lineage DAG traversal shapes.

This standard-library probe mirrors the memoized root propagation and
shared-root clustering in EvidenceIndependenceEngine. It does not instantiate
the production Pydantic models or access a HUMANITY OS database.

Run: python benchmarks/benchmark_evidence_lineage_dag.py
"""
from __future__ import annotations

import json
import math
import statistics
import time
import tracemalloc


RECORD_COUNT = 5
SOURCES_PER_RECORD = 100
REPEATS = 25


def make_records(shape: str) -> list[list[tuple[str, list[str]]]]:
    records = []
    for record_index in range(RECORD_COUNT):
        prefix = f"record-{record_index}-"
        if shape == "independent":
            sources = [(f"{prefix}s{i}", []) for i in range(SOURCES_PER_RECORD)]
        elif shape == "wide_fanout":
            root = f"{prefix}root"
            sources = [(root, [])] + [
                (f"{prefix}child-{i}", [root])
                for i in range(SOURCES_PER_RECORD - 1)
            ]
        elif shape == "chain":
            # Reverse declaration order forces the first requested root walk
            # through the full dependency depth before memoization is populated.
            sources = [
                (
                    f"{prefix}s{i}",
                    [] if i == 0 else [f"{prefix}s{i - 1}"],
                )
                for i in reversed(range(SOURCES_PER_RECORD))
            ]
        elif shape == "dense_fanin":
            root_count = SOURCES_PER_RECORD // 2
            roots = [f"{prefix}root-{i}" for i in range(root_count)]
            sources = [(source_id, []) for source_id in roots]
            sources.extend(
                (f"{prefix}derived-{i}", roots.copy())
                for i in range(SOURCES_PER_RECORD - root_count)
            )
        else:
            raise ValueError(f"unknown shape: {shape}")
        records.append(sources)
    return records


def analyze(records: list[list[tuple[str, list[str]]]]) -> dict[str, int]:
    edge_visits = 0
    root_memberships = 0
    dependent_clusters = 0
    max_recursion_depth = 0

    for sources in records:
        source_map = {source_id: parents for source_id, parents in sources}
        memo: dict[str, set[str]] = {}

        def roots(source_id: str, depth: int = 1) -> set[str]:
            nonlocal edge_visits, root_memberships, max_recursion_depth
            max_recursion_depth = max(max_recursion_depth, depth)
            if source_id in memo:
                return memo[source_id]
            result: set[str] = set()
            parents = source_map[source_id]
            if not parents:
                result.add(source_id)
            else:
                for parent_id in parents:
                    edge_visits += 1
                    result.update(roots(parent_id, depth + 1))
            memo[source_id] = result
            root_memberships += len(result)
            return result

        roots_by_source = {
            source_id: roots(source_id) for source_id, _ in sources
        }
        members_by_root: dict[str, set[str]] = {}
        for source_id, root_ids in roots_by_source.items():
            for root_id in root_ids:
                members_by_root.setdefault(root_id, set()).add(source_id)
        dependent_clusters += sum(
            len(members) >= 2 and root_id in members
            for root_id, members in members_by_root.items()
        )

    return {
        "source_count": sum(len(record) for record in records),
        "edge_visits": edge_visits,
        "root_memberships": root_memberships,
        "dependent_clusters": dependent_clusters,
        "max_recursion_depth": max_recursion_depth,
    }


def benchmark(shape: str) -> dict:
    records = make_records(shape)
    samples_ms = []
    peak_bytes = []
    counters = {}
    for _ in range(REPEATS):
        tracemalloc.start()
        started = time.perf_counter()
        counters = analyze(records)
        samples_ms.append((time.perf_counter() - started) * 1_000)
        peak_bytes.append(tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()

    ordered = sorted(samples_ms)
    return {
        "shape": shape,
        **counters,
        "repeats": REPEATS,
        "median_ms": round(statistics.median(samples_ms), 3),
        "p95_ms": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 3),
        "median_tracemalloc_peak_bytes": int(statistics.median(peak_bytes)),
    }


def main() -> None:
    shapes = ("independent", "wide_fanout", "chain", "dense_fanin")
    report = {
        "method": "stdlib equivalent of memoized lineage-root propagation and clustering",
        "limits_modelled": {
            "knowledge_ids_max": 50,
            "sources_per_record_max": 100,
            "request_max_sources_max": 500,
            "fixture_records": RECORD_COUNT,
            "fixture_sources_per_record": SOURCES_PER_RECORD,
            "fixture_total_sources": RECORD_COUNT * SOURCES_PER_RECORD,
        },
        "results": [benchmark(shape) for shape in shapes],
        "preflight_observation": (
            "The production engine fetches and validates all requested records "
            "before summing source counts and enforcing max_sources. A request "
            "with five 100-source records and max_sources=1 can therefore "
            "materialize 500 sources before rejection."
        ),
        "limitations": [
            "Does not instantiate KnowledgeRecord/Pydantic or call KnowledgeStore.",
            "Does not measure SQLite I/O, JSON validation, API overhead, or concurrent requests.",
            "Synthetic shapes are bounded fixtures, not a representative user corpus.",
            "tracemalloc excludes native SQLite allocations and is not process RSS.",
            "Timings are local exploratory measurements, not production capacity forecasts.",
        ],
    }
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
