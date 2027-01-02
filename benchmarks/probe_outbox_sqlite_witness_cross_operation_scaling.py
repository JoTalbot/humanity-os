"""Probe cross-operation coupling in SQLiteFakeWitness ledger validation.

Run from the repository root:
    python benchmarks/probe_outbox_sqlite_witness_cross_operation_scaling.py \
        --total-rows 200 --operation-counts 1,4,10,20

Every read/advance currently verifies every retained operation ledger. Keeping
the total row count fixed while changing the number of operations isolates the
fixed per-operation overhead from the global retained-row scan. This is a
descriptive local research probe, not a CI threshold or production capacity
claim.
"""
from __future__ import annotations

import argparse
import json
import math
import tempfile
import time
from pathlib import Path

from research_prototypes.outbox_sqlite_witness import (
    SQLiteFakeWitness,
    WitnessTuple,
)


def percentile(values: list[float], fraction: float) -> float:
    """Return a nearest-rank percentile."""
    if not 0 <= fraction <= 1:
        raise ValueError("percentile_fraction_must_be_between_zero_and_one")
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * fraction) - 1))
    return ordered[index]


def populate(
    witness: SQLiteFakeWitness, operation_count: int, rows_per_operation: int
) -> dict[str, WitnessTuple]:
    current_by_operation = {}
    for operation_index in range(operation_count):
        operation_id = f"operation-{operation_index + 1}"
        current = witness.create_operation(
            operation_id=operation_id,
            incarnation_id=f"incarnation-{operation_index + 1}",
        )
        for row_index in range(rows_per_operation):
            next_value = WitnessTuple(
                incarnation_id=current.incarnation_id,
                epoch=current.epoch,
                generation=current.generation + 1,
                attempt_count=current.attempt_count + 1,
                chain_head=f"{operation_index + 1:08x}{row_index + 1:056x}",
            )
            result = witness.advance(
                operation_id=operation_id,
                expected=current,
                next_value=next_value,
                request_id=f"request-{row_index + 1}",
                payload_digest=f"payload-{operation_index + 1}-{row_index + 1}",
            )
            current = result.current
        current_by_operation[operation_id] = current
    return current_by_operation


def run_shape(
    database: Path, total_rows: int, operation_count: int, read_samples: int
) -> dict[str, object]:
    rows_per_operation = total_rows // operation_count
    with SQLiteFakeWitness(database) as witness:
        current_by_operation = populate(
            witness, operation_count, rows_per_operation
        )
        target_id = f"operation-{operation_count}"
        expected = current_by_operation[target_id]

        read_latencies = []
        for _ in range(read_samples):
            started = time.perf_counter()
            observed = witness.read(target_id)
            read_latencies.append(time.perf_counter() - started)
            if observed != expected:
                raise RuntimeError("witness_read_did_not_match_latest_tuple")

        next_value = WitnessTuple(
            incarnation_id=expected.incarnation_id,
            epoch=expected.epoch,
            generation=expected.generation + 1,
            attempt_count=expected.attempt_count + 1,
            chain_head=f"{operation_count:08x}{total_rows + 1:056x}",
        )
        started = time.perf_counter()
        result = witness.advance(
            operation_id=target_id,
            expected=expected,
            next_value=next_value,
            request_id=f"probe-{total_rows + 1}",
            payload_digest=f"probe-payload-{operation_count}",
        )
        append_seconds = time.perf_counter() - started
        if result.current != next_value:
            raise RuntimeError("witness_append_did_not_commit_expected_tuple")

    return {
        "total_retained_rows_before_probe_append": total_rows,
        "operation_count": operation_count,
        "rows_per_operation": rows_per_operation,
        "read_samples": read_samples,
        "read_latency_ms_p50": round(percentile(read_latencies, 0.50) * 1000, 3),
        "read_latency_ms_p95": round(percentile(read_latencies, 0.95) * 1000, 3),
        "next_append_validation_ms": round(append_seconds * 1000, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--total-rows", type=int, default=200)
    parser.add_argument("--operation-counts", default="1,4,10,20")
    parser.add_argument("--read-samples", type=int, default=30)
    args = parser.parse_args()
    try:
        operation_counts = [
            int(value) for value in args.operation_counts.split(",")
        ]
    except ValueError:
        parser.error("--operation-counts must be comma-separated integers")
    if (
        args.total_rows < 1
        or args.read_samples < 1
        or not operation_counts
        or any(
            count < 1
            or count > args.total_rows
            or args.total_rows % count != 0
            for count in operation_counts
        )
    ):
        parser.error(
            "total rows and samples must be positive; operation counts must "
            "be positive divisors of total rows"
        )

    results = []
    for operation_count in operation_counts:
        with tempfile.TemporaryDirectory(
            prefix="outbox-witness-cross-operation-"
        ) as tmp:
            results.append(
                run_shape(
                    Path(tmp) / "witness.sqlite",
                    args.total_rows,
                    operation_count,
                    args.read_samples,
                )
            )
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
