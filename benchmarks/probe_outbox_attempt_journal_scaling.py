"""Measure SQLiteAttemptJournal retained-history validation cost.

Run from the repository root:
    python benchmarks/probe_outbox_attempt_journal_scaling.py --sizes 10,50,100,250

This descriptive probe measures local SQLite behavior only. It is not a CI
threshold, production capacity claim, provider guarantee, or durability proof.
"""
from __future__ import annotations

import argparse
import json
import math
import tempfile
import time
from pathlib import Path

from research_prototypes.outbox_durable_attempt_journal import SQLiteAttemptJournal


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
    with SQLiteAttemptJournal(
        database, signing_key=b"outbox-journal-scaling-research-key"
    ) as journal:
        journal.create_operation(
            operation_id="benchmark-operation",
            idempotency_key="benchmark-idempotency-key",
            scope_fingerprint="benchmark:outbox",
        )
        population_started = time.perf_counter()
        for index in range(size):
            journal.append_attempt(
                operation_id="benchmark-operation",
                capability_revision="benchmark-provider-v1",
                transmitted_at_lower_epoch_seconds=index * 10,
                transmitted_at_upper_epoch_seconds=index * 10 + 1,
                max_inflight_commit_delay_seconds=5,
                max_replication_lag_seconds=3,
                clock_uncertainty_seconds=1,
                safety_margin_seconds=1,
                expected_attempt_count=index,
            )
        population_seconds = time.perf_counter() - population_started

        history = journal.load_history("benchmark-operation")
        if not history.valid or history.attempt_count != size:
            raise RuntimeError("journal_history_failed_post_population_validation")

        read_latencies = []
        for _ in range(read_samples):
            started = time.perf_counter()
            observed = journal.load_history("benchmark-operation")
            read_latencies.append(time.perf_counter() - started)
            if not observed.valid or observed.attempt_count != size:
                raise RuntimeError("journal_read_failed_retained_history_validation")

        started = time.perf_counter()
        appended = journal.append_attempt(
            operation_id="benchmark-operation",
            capability_revision="benchmark-provider-v1",
            transmitted_at_lower_epoch_seconds=size * 10,
            transmitted_at_upper_epoch_seconds=size * 10 + 1,
            max_inflight_commit_delay_seconds=5,
            max_replication_lag_seconds=3,
            clock_uncertainty_seconds=1,
            safety_margin_seconds=1,
            expected_attempt_count=size,
        )
        append_seconds = time.perf_counter() - started
        if appended.attempt_index != size:
            raise RuntimeError("journal_append_returned_unexpected_attempt_index")

    return {
        "retained_attempts_before_probe_append": size,
        "population_seconds": round(population_seconds, 6),
        "population_attempts_per_second": (
            round(size / population_seconds, 2) if population_seconds else 0
        ),
        "read_samples": read_samples,
        "history_read_latency_ms_p50": round(
            percentile(read_latencies, 0.50) * 1000, 3
        ),
        "history_read_latency_ms_p95": round(
            percentile(read_latencies, 0.95) * 1000, 3
        ),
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
        with tempfile.TemporaryDirectory(prefix="outbox-journal-scale-") as tmp:
            results.append(
                run_size(Path(tmp) / "journal.sqlite", size, args.read_samples)
            )
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
