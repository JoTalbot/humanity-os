"""Synthetic benchmark for the bounded snapshot pagination research probe.

This measures Python-model traversal only; it is not a production capacity test.
Run with: python benchmarks/benchmark_bounded_document_snapshot.py
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import time

from benchmarks.prototype_bounded_document_snapshot import create_snapshot, read_snapshot_page

_BENCHMARK_KEY = b"bounded-snapshot-benchmark-key-material"


def _percentile(values: list[float], percentile: float) -> float:
    if (
        type(percentile) not in (int, float)
        or (type(percentile) is float and not math.isfinite(percentile))
        or not 0.0 <= percentile <= 1.0
    ):
        raise ValueError("percentile must be a finite number between 0 and 1")
    ordered = sorted(values)
    if not ordered:
        return 0.0
    # Nearest-rank: rank=ceil(n*p), converted to a zero-based index.
    index = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * percentile) - 1))
    return ordered[index]


def run_once(row_count: int, page_size: int, visibility_ratio: float) -> dict[str, int | float]:
    """Run one deterministic traversal and return counts plus elapsed seconds."""
    if type(row_count) is not int or not 0 <= row_count <= 10_000:
        raise ValueError("row_count must be between 0 and 10000")
    if type(page_size) is not int or not 1 <= page_size <= 100:
        raise ValueError("page_size must be between 1 and 100")
    if (
        type(visibility_ratio) not in (int, float)
        or (type(visibility_ratio) is float and not math.isfinite(visibility_ratio))
        or not 0.0 <= visibility_ratio <= 1.0
    ):
        raise ValueError("visibility_ratio must be a finite number between 0 and 1")
    resource_ids = [f"document-{index:05d}" for index in range(row_count)]
    visible_target = int(row_count * visibility_ratio)
    visible_ids = {
        resource_id
        for index, resource_id in enumerate(resource_ids)
        if row_count and index * visible_target // row_count
        != (index + 1) * visible_target // row_count
    }
    started = time.perf_counter()
    manifest = create_snapshot(
        resource_ids, workspace_id="benchmark-workspace",
        principal_id="benchmark-principal", filter_fingerprint="benchmark-v1",
        now=1_000, ttl_seconds=300, snapshot_id="benchmark-snapshot",
    )
    create_seconds = time.perf_counter() - started
    latencies: list[float] = []
    visible_count = 0
    empty_pages = 0
    cursor = None
    while True:
        page_started = time.perf_counter()
        items, cursor = read_snapshot_page(
            manifest, workspace_id="benchmark-workspace",
            principal_id="benchmark-principal", filter_fingerprint="benchmark-v1",
            now=1_001, currently_visible_ids=visible_ids, key=_BENCHMARK_KEY,
            page_size=page_size, cursor=cursor,
        )
        latencies.append(time.perf_counter() - page_started)
        visible_count += len(items)
        empty_pages += int(not items)
        if cursor is None:
            break
    return {
        "create_seconds": create_seconds,
        "traversal_seconds": sum(latencies),
        "page_count": len(latencies),
        "empty_page_count": empty_pages,
        "visible_count": visible_count,
        "id_payload_bytes": sum(len(item.encode("utf-8")) for item in resource_ids),
        "page_latency_p50_seconds": statistics.median(latencies),
        "page_latency_p95_seconds": _percentile(latencies, 0.95),
    }


def benchmark_case(
    row_count: int, page_size: int, visibility_ratio: float, repeats: int = 30
) -> dict[str, int | float]:
    if type(repeats) is not int or not 1 <= repeats <= 1_000:
        raise ValueError("repeats must be between 1 and 1000")
    samples = [run_once(row_count, page_size, visibility_ratio) for _ in range(repeats)]
    expected_visible = int(row_count * visibility_ratio)
    if any(sample["visible_count"] != expected_visible for sample in samples):
        raise AssertionError("benchmark traversal lost visible snapshot members")
    return {
        "rows": row_count, "page_size": page_size, "visibility_ratio": visibility_ratio,
        "repeats": repeats, "visible_count": expected_visible,
        "page_count": samples[0]["page_count"],
        "empty_page_count": samples[0]["empty_page_count"],
        "id_payload_bytes": samples[0]["id_payload_bytes"],
        "create_seconds_p50": statistics.median(s["create_seconds"] for s in samples),
        "traversal_seconds_p50": statistics.median(s["traversal_seconds"] for s in samples),
        "traversal_seconds_p95": _percentile(
            [s["traversal_seconds"] for s in samples], 0.95
        ),
        "page_latency_p50_seconds": statistics.median(
            s["page_latency_p50_seconds"] for s in samples
        ),
        "page_latency_p95_seconds": _percentile(
            [s["page_latency_p95_seconds"] for s in samples], 0.95
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", nargs="+", type=int, default=[1_000, 10_000])
    parser.add_argument("--page-sizes", nargs="+", type=int, default=[25, 50, 100])
    parser.add_argument("--visibility", nargs="+", type=float, default=[1.0, 0.5, 0.1, 0.01, 0.0])
    parser.add_argument("--repeats", type=int, default=30)
    args = parser.parse_args()
    results = [
        benchmark_case(rows, size, ratio, args.repeats)
        for rows in args.rows for size in args.page_sizes for ratio in args.visibility
    ]
    print(json.dumps({"benchmark": "bounded-snapshot-model-v1", "results": results}, indent=2))


if __name__ == "__main__":
    main()
