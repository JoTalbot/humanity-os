"""Measure CPython heap amplification for bounded snapshot manifests.

This is a synthetic process-local probe, not a production RSS or capacity test.
Run with: python benchmarks/benchmark_bounded_snapshot_memory.py
"""
from __future__ import annotations

import argparse
import gc
import json
import tracemalloc

from benchmarks.prototype_bounded_document_snapshot import create_snapshot


def measure_memory(
    snapshot_count: int, row_count: int
) -> dict[str, int | float | None]:
    """Measure traced allocations without taking ownership of a caller's tracer.

    When this helper starts tracing, it reports an isolated peak. If tracing was
    already active, the caller's peak cannot be reset without mutating caller
    state, so peak_traced_bytes is None; the existing tracer remains active.
    """
    if type(snapshot_count) is not int or not 1 <= snapshot_count <= 100:
        raise ValueError("snapshot_count must be between 1 and 100")
    if type(row_count) is not int or not 0 <= row_count <= 10_000:
        raise ValueError("row_count must be between 0 and 10000")

    gc.collect()
    owns_tracer = not tracemalloc.is_tracing()
    if owns_tracer:
        tracemalloc.start()
    before, _ = tracemalloc.get_traced_memory()
    manifests = []
    try:
        for snapshot_index in range(snapshot_count):
            resource_ids = [
                f"snapshot-{snapshot_index:03d}-document-{row_index:05d}"
                for row_index in range(row_count)
            ]
            manifests.append(
                create_snapshot(
                    resource_ids,
                    workspace_id=f"workspace-{snapshot_index:03d}",
                    principal_id=f"principal-{snapshot_index:03d}",
                    filter_fingerprint="memory-benchmark-v1",
                    now=1_000,
                    ttl_seconds=300,
                    snapshot_id=f"snapshot-{snapshot_index:03d}",
                )
            )
        del resource_ids
        gc.collect()
        current, peak = tracemalloc.get_traced_memory()
    finally:
        if owns_tracer:
            # Read the final counters before releasing the tracer we own.
            current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

    id_payload_bytes = sum(
        len(resource_id.encode("utf-8"))
        for manifest in manifests
        for resource_id in manifest.resource_ids
    )
    retained_bytes = current - before
    peak_bytes = peak - before if owns_tracer else None
    return {
        "snapshots": snapshot_count,
        "rows_per_snapshot": row_count,
        "total_rows": snapshot_count * row_count,
        "id_payload_bytes": id_payload_bytes,
        "retained_traced_bytes": retained_bytes,
        "peak_traced_bytes": peak_bytes,
        "retained_amplification": (
            retained_bytes / id_payload_bytes if id_payload_bytes else 0.0
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshots", nargs="+", type=int, default=[1, 5, 10])
    parser.add_argument("--rows", nargs="+", type=int, default=[1_000, 10_000])
    args = parser.parse_args()
    results = [
        measure_memory(snapshot_count, row_count)
        for snapshot_count in args.snapshots
        for row_count in args.rows
    ]
    print(
        json.dumps(
            {"benchmark": "bounded-snapshot-memory-v1", "results": results},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
