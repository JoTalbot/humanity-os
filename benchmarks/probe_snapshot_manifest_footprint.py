"""Measure the storage and CPython heap footprint of bounded snapshot manifests.

This is a synthetic research probe. It does not import production stores,
create database rows, or recommend a production concurrency limit.
"""
from __future__ import annotations

import argparse
import gc
import json
import sys
import tracemalloc


MAX_ROWS = 10_000
MAX_ID_LENGTH = 256
MAX_PROBE_ESTIMATED_BYTES = 128 * 1024 * 1024


def build_ids(rows: int, id_length: int) -> tuple[str, ...]:
    if type(rows) is not int or not 1 <= rows <= MAX_ROWS:
        raise ValueError("rows_out_of_range")
    if type(id_length) is not int or not 1 <= id_length <= MAX_ID_LENGTH:
        raise ValueError("id_length_out_of_range")
    width = id_length - 1
    if rows - 1 >= 10**width and width:
        raise ValueError("id_length_too_small")
    if width == 0 and rows > 1:
        raise ValueError("id_length_too_small")
    return tuple("r" + str(index).zfill(width) for index in range(rows))


def serialized_manifest_bytes(resource_ids: tuple[str, ...]) -> int:
    return len(json.dumps(resource_ids, separators=(",", ":")).encode("utf-8"))


def shallow_manifest_bytes(resource_ids: tuple[str, ...]) -> int:
    """Tuple plus directly referenced string objects; excludes allocator overhead."""
    return sys.getsizeof(resource_ids) + sum(sys.getsizeof(item) for item in resource_ids)


def measure_heap(rows: int, active_snapshots: int, id_length: int) -> dict[str, int]:
    if type(rows) is not int or not 1 <= rows <= MAX_ROWS:
        raise ValueError("rows_out_of_range")
    if type(id_length) is not int or not 1 <= id_length <= MAX_ID_LENGTH:
        raise ValueError("id_length_out_of_range")
    if type(active_snapshots) is not int or not 1 <= active_snapshots <= 1_000:
        raise ValueError("active_snapshots_out_of_range")
    # Keep a synthetic probe from allocating an accidentally enormous fixture.
    estimated_bytes = rows * active_snapshots * (id_length + 64)
    if estimated_bytes > MAX_PROBE_ESTIMATED_BYTES:
        raise ValueError("probe_allocation_budget_exceeded")
    gc.collect()
    tracemalloc.start()
    before, _ = tracemalloc.get_traced_memory()
    manifests = [
        build_ids(rows, id_length)
        for _ in range(active_snapshots)
    ]
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    first = manifests[0]
    return {
        "tracemalloc_current_delta_bytes": current - before,
        "tracemalloc_peak_delta_bytes": peak - before,
        "shallow_bytes_per_manifest": shallow_manifest_bytes(first),
        "serialized_bytes_per_manifest": serialized_manifest_bytes(first),
        "serialized_bytes_all_manifests": (
            serialized_manifest_bytes(first) * active_snapshots
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=10_000)
    parser.add_argument("--active-snapshots", type=int, default=10)
    parser.add_argument("--id-length", type=int, default=36)
    args = parser.parse_args()
    try:
        result = measure_heap(args.rows, args.active_snapshots, args.id_length)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps({
        "python": sys.version.split()[0],
        "implementation": sys.implementation.name,
        "rows_per_snapshot": args.rows,
        "active_snapshots": args.active_snapshots,
        "resource_id_length": args.id_length,
        "measured": result,
        "scope": (
            "synthetic CPython tuple/string heap and compact JSON bytes; "
            "excludes database/index overhead, allocator fragmentation, "
            "manifest metadata, concurrent request buffers and process RSS"
        ),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
