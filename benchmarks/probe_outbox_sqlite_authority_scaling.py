"""Measure retained-ledger validation cost of SQLite authority promotion.

Run from the repository root:
    python benchmarks/probe_outbox_sqlite_authority_scaling.py --sizes 10,50,100,250

Descriptive local research only; not a CI threshold or production capacity claim.
Each promotion revalidates the retained chain while holding a SQLite write lock.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import tempfile
import time
from pathlib import Path

from research_prototypes.outbox_sqlite_authority import (
    AuthorityVersion,
    SQLiteAuthorityPromotionWitness,
)


def percentile(values: list[float], fraction: float) -> float:
    """Return a nearest-rank percentile."""
    if not 0 <= fraction <= 1:
        raise ValueError("percentile_fraction_must_be_between_zero_and_one")
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(
        len(ordered) - 1,
        max(0, math.ceil(len(ordered) * fraction) - 1),
    )
    return ordered[index]


def run_size(database: Path, size: int, read_samples: int) -> dict[str, object]:
    with SQLiteAuthorityPromotionWitness(
        database, genesis_incarnation="authority-genesis", genesis_epoch=0
    ) as witness:
        current = AuthorityVersion("authority-genesis", 0)
        population_started = time.perf_counter()
        for index in range(size):
            successor = AuthorityVersion(f"authority-{index + 1}", index + 1)
            witness.promote(
                expected=current,
                successor=successor,
                request_id=f"promotion-{index + 1}",
                authorization_digest=f"research-authorization-{index + 1}",
            )
            current = successor
        population_seconds = time.perf_counter() - population_started

        read_latencies = []
        for _ in range(read_samples):
            started = time.perf_counter()
            observed = witness.read()
            read_latencies.append(time.perf_counter() - started)
            if observed != current:
                raise RuntimeError("authority_read_did_not_match_latest_version")

        successor = AuthorityVersion(f"authority-{size + 1}", size + 1)
        started = time.perf_counter()
        receipt = witness.promote(
            expected=current,
            successor=successor,
            request_id=f"promotion-{size + 1}",
            authorization_digest=f"research-authorization-{size + 1}",
        )
        append_seconds = time.perf_counter() - started
        if receipt.current != successor or receipt.replayed:
            raise RuntimeError("authority_promotion_did_not_commit_expected_version")


    # Verify the durable row count through an independent read-only connection;
    # the probe must not depend on the prototype's private connection attribute.
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as verification_db:
        row_count = verification_db.execute(
            "SELECT COUNT(*) FROM authority_promotions"
        ).fetchone()[0]
    if row_count != size + 1:
        raise RuntimeError("authority_promotion_ledger_count_mismatch")

    return {
        "ledger_rows_before_probe_promotion": size,
        "population_seconds": round(population_seconds, 6),
        "population_promotions_per_second": (
            round(size / population_seconds, 2) if population_seconds else 0
        ),
        "read_samples": read_samples,
        "read_latency_ms_p50": round(
            percentile(read_latencies, 0.50) * 1000, 3
        ),
        "read_latency_ms_p95": round(
            percentile(read_latencies, 0.95) * 1000, 3
        ),
        "next_promotion_validation_ms": round(append_seconds * 1000, 3),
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
        with tempfile.TemporaryDirectory(prefix="outbox-authority-scale-") as tmp:
            results.append(
                run_size(Path(tmp) / "authority.sqlite", size, args.read_samples)
            )
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
