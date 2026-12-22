#!/usr/bin/env python3
"""Synthetic bound probe for ReasoningEngine.compare structured-claim coverage gaps.

This is a standard-library research harness, not production application code.
"""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from typing import TypeAlias

Key: TypeAlias = tuple[str, str, str, str | None, str, str | None]
Rows: TypeAlias = dict[str, dict[Key, tuple[str, ...]]]


def make_rows(alternatives: int, claims_per_alternative: int, shared_ratio: float) -> Rows:
    shared_count = round(claims_per_alternative * shared_ratio)
    shared = [
        (f"shared-{i}", "has-state", f"value-{i}", None, "asserted", None)
        for i in range(shared_count)
    ]
    rows: Rows = {}
    for alt in range(alternatives):
        unique = [
            (f"alt-{alt}-claim-{i}", "has-state", f"value-{i}", None, "asserted", None)
            for i in range(claims_per_alternative - shared_count)
        ]
        rows[f"root-{alt:02d}"] = {
            key: (f"claim-{alt}-{i}",)
            for i, key in enumerate(shared + unique)
        }
    return rows


def production_shape(rows: Rows, limit: int = 500) -> list[tuple[str, Key, tuple[tuple[str, tuple[str, ...]], ...]]]:
    """Mirror the current set-union / per-target difference / sorted-output shape."""
    all_keys = set().union(*(set(items) for items in rows.values()))
    output = []
    for target in sorted(rows):
        own = rows[target]
        for key in sorted(all_keys - set(own), key=repr):
            represented = tuple(
                (peer, tuple(sorted(set(rows[peer][key]))))
                for peer in sorted(rows)
                if peer != target and key in rows[peer]
            )
            if not represented:
                continue
            output.append((target, key, represented))
            if len(output) >= limit:
                break
        if len(output) >= limit:
            break
    return output


def reference_shape(rows: Rows, limit: int = 500) -> list[tuple[str, Key, tuple[tuple[str, tuple[str, ...]], ...]]]:
    """Straightforward oracle: inspect every proposition against every alternative."""
    all_keys = sorted(set().union(*(set(items) for items in rows.values())), key=repr)
    output = []
    for target in sorted(rows):
        for key in all_keys:
            if key in rows[target]:
                continue
            represented = tuple(
                (peer, tuple(sorted(set(rows[peer][key]))))
                for peer in sorted(rows)
                if peer != target and key in rows[peer]
            )
            if represented:
                output.append((target, key, represented))
                if len(output) >= limit:
                    return output
    return output


def nearest_rank(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((percentile * len(ordered) + 0.999999999) - 1)))
    return ordered[index]


def measure(rows: Rows, warmups: int, iterations: int) -> dict[str, float | int]:
    expected = reference_shape(rows)
    actual = production_shape(rows)
    if actual != expected:
        raise AssertionError("production-shaped result differs from reference oracle")
    for _ in range(warmups):
        if production_shape(rows) != expected:
            raise AssertionError("warm-up output changed")
    samples = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        result = production_shape(rows)
        elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
        if result != expected:
            raise AssertionError("timed output differs from reference oracle")
        samples.append(elapsed_ms)
    return {
        "alternatives": len(rows),
        "claims_per_alternative": len(next(iter(rows.values()), {})),
        "unique_propositions": len(set().union(*(set(items) for items in rows.values()))),
        "returned_gaps": len(expected),
        "warmups": warmups,
        "iterations": iterations,
        "p50_ms": statistics.median(samples),
        "p95_ms": nearest_rank(samples, 0.95),
        "max_ms": max(samples),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alternatives", type=int, default=10)
    parser.add_argument("--claims", type=int, default=50)
    parser.add_argument("--warmups", type=int, default=5)
    parser.add_argument("--iterations", type=int, default=30)
    args = parser.parse_args()
    if not 2 <= args.alternatives <= 10:
        parser.error("--alternatives must be between 2 and 10")
    if not 1 <= args.claims <= 50:
        parser.error("--claims must be between 1 and 50")
    if args.warmups < 0 or args.iterations < 1:
        parser.error("warmups must be >= 0 and iterations must be >= 1")
    cases = []
    for overlap in (0.0, 0.5, 0.9):
        rows = make_rows(args.alternatives, args.claims, overlap)
        result = measure(rows, args.warmups, args.iterations)
        result["shared_ratio"] = overlap
        cases.append(result)
    print(json.dumps({
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "method": "production-shaped set difference; nearest-rank p95",
        "cases": cases,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
