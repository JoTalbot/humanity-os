"""Measure the retained-ledger validation cost of SQLiteFakeWitness.

Run from the repository root:
    python benchmarks/probe_outbox_sqlite_witness_scaling.py --sizes 10,50,100,250

This is a descriptive local research probe, not a CI threshold, production
capacity claim, or durability/provider guarantee. Each append revalidates the
entire retained ledger by design; results expose the resulting growth curve.
"""
from __future__ import annotations

import argparse
import json
import math
import tempfile
import time
from pathlib import Path

from research_prototypes.outbox_sqlite_witness import SQLiteFakeWitness


def percentile(values: list[float], fraction: float) -> float:
    """Return a nearest-rank percentile."""
    if not 0 <= fraction <= 1:
        raise ValueError("percentile_fraction_must_be_between_zero_and_one")
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * fraction) - 1))
    return ordered[index]


def run_size(database: Path, size: int, read_samples: int) -> dict[str, object]:
    with SQLiteFakeWitness(database) as witness:
        current = witness.create_operation(
            operation_id="benchmark-operation",
            incarnation_id="benchmark-incarnation",
        )
        population_started = time.perf_counter()
        for index in range(size):
            next_value = type(current)(
                incarnation_id=current.incarnation_id,
                epoch=current.epoch,
                generation=current.generation + 1,
                attempt_count=current.attempt_count + 1,
                chain_head=f"{index + 1:064x}",
            )
            result = witness.advance(
                operation_id="benchmark-operation",
                expected=current,
                next_value=next_value,
                request_id=f"request-{index + 1}",
                payload_digest=f"payload-{index + 1}",
            )
            current = result.current
        population_seconds = time.perf_counter() - population_started

        read_latencies = []
        for _ in range(read_samples):
            started = time.perf_counter()
            observed = witness.read("benchmark-operation")
            read_latencies.append(time.perf_counter() - started)
            if observed != current:
                raise RuntimeError("witness_read_did_not_match_latest_tuple")

        next_value = type(current)(
            incarnation_id=current.incarnation_id,
            epoch=current.epoch,
            generation=current.generation + 1,
            attempt_count=current.attempt_count + 1,
            chain_head=f"{size + 1:064x}",
        )
        started = time.perf_counter()
        appended = witness.advance(
            operation_id="benchmark-operation",
            expected=current,
            next_value=next_value,
            request_id=f"request-{size + 1}",
            payload_digest=f"payload-{size + 1}",
        )
        append_seconds = time.perf_counter() - started
        if appended.current != next_value:
            raise RuntimeError("witness_append_did_not_commit_expected_tuple")

    return {
        "ledger_rows_before_probe_append": size,
        "population_seconds": round(population_seconds, 6),
        "population_rows_per_second": (
            round(size / population_seconds, 2) if population_seconds else 0
        ),
        "read_samples": read_samples,
        "read_latency_ms_p50": round(percentile(read_latencies, 0.50) * 1000, 3),
        "read_latency_ms_p95": round(percentile(read_latencies, 0.95) * 1000, 3),
        "next_append_validation_ms": round(append_seconds * 1000, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", default="10,50,100,250")
    parser.add_argument("--read-samples", type=int, default=20)
    args = parser.parse_args()
    try:
        sizes = [int(value) for value in args.sizes.split(",")]
    except ValueError:
        parser.error("--sizes must be a comma-separated list of integers")
    if not sizes or any(size < 1 for size in sizes) or args.read_samples < 1:
        parser.error("sizes and --read-samples must be positive")

    results = []
    for size in sizes:
        with tempfile.TemporaryDirectory(prefix="outbox-witness-scale-") as tmp:
            results.append(
                run_size(Path(tmp) / "witness.sqlite", size, args.read_samples)
            )
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
