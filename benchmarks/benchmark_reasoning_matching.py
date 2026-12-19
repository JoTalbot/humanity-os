#!/usr/bin/env python3
"""Microbenchmark the reasoning engine's structured-claim pair matching.

This is an isolated algorithm benchmark, not an end-to-end SQLite/API benchmark.
It compares the current pairwise scan with a semantics-preserving keyed prototype.
Run: python benchmarks/benchmark_reasoning_matching.py
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from collections import defaultdict
from collections.abc import Callable
from typing import Any

Claim = dict[str, Any]
Result = tuple[int, int, str]


def make_claims(size: int, seed: int = 17) -> list[Claim]:
    """Build repeatable structured claims with collisions and mixed polarities."""
    rng = random.Random(seed)
    return [
        {
            "subject": f"subject-{index % 25}",
            "predicate": f"predicate-{index % 7}",
            "object": f"object-{index % 13}",
            "scope": f"scope-{index % 3}",
            "modality": "asserted",
            "temporal_scope": str(2020 + index % 5),
            "polarity": "affirmed" if rng.randrange(2) else "negated",
        }
        for index in range(size)
    ]


def _key(claim: Claim) -> tuple[tuple[str, str, str], str | None, str]:
    terms = tuple(
        " ".join(str(claim[field] or "").casefold().split())
        for field in ("subject", "predicate", "object")
    )
    return terms, claim.get("scope"), claim.get("modality", "asserted")


def pairwise_reference(claims: list[Claim]) -> list[Result]:
    """Reference implementation matching ReasoningEngine's current pair scan."""
    results: list[Result] = []
    for left_index, left in enumerate(claims):
        if left.get("polarity") not in {"affirmed", "negated"}:
            continue
        left_key = _key(left)
        if any(not term for term in left_key[0]):
            continue
        for right_index in range(left_index + 1, len(claims)):
            right = claims[right_index]
            if right.get("polarity") not in {"affirmed", "negated"}:
                continue
            right_key = _key(right)
            if any(not term for term in right_key[0]) or left_key != right_key:
                continue
            left_time = left.get("temporal_scope")
            right_time = right.get("temporal_scope")
            if left_time and right_time and left_time != right_time:
                results.append((left_index, right_index, "temporal"))
            elif left["polarity"] != right["polarity"]:
                results.append((left_index, right_index, "contradiction"))
    return results


def indexed_prototype(claims: list[Claim]) -> list[Result]:
    """Group exact proposition/scope/modality matches before comparing pairs."""
    groups: dict[tuple[tuple[str, str, str], str | None, str], list[tuple[int, Claim]]]
    groups = defaultdict(list)
    for index, claim in enumerate(claims):
        if claim.get("polarity") not in {"affirmed", "negated"}:
            continue
        key = _key(claim)
        if any(not term for term in key[0]):
            continue
        groups[key].append((index, claim))

    results: list[Result] = []
    for group in groups.values():
        for offset, (left_index, left) in enumerate(group):
            for right_index, right in group[offset + 1 :]:
                left_time = left.get("temporal_scope")
                right_time = right.get("temporal_scope")
                if left_time and right_time and left_time != right_time:
                    results.append((left_index, right_index, "temporal"))
                elif left["polarity"] != right["polarity"]:
                    results.append((left_index, right_index, "contradiction"))
    return sorted(results)


def median_ms(function: Callable[[list[Claim]], list[Result]], claims: list[Claim],
              repeats: int) -> float:
    samples = []
    for _ in range(repeats):
        started = time.perf_counter()
        function(claims)
        samples.append((time.perf_counter() - started) * 1_000)
    return statistics.median(samples)


def run(sizes: list[int], repeats: int) -> dict[str, Any]:
    rows = []
    for size in sizes:
        claims = make_claims(size)
        expected = pairwise_reference(claims)
        actual = indexed_prototype(claims)
        if sorted(expected) != actual:
            raise AssertionError(f"semantic mismatch at size={size}")
        reference_ms = median_ms(pairwise_reference, claims, repeats)
        indexed_ms = median_ms(indexed_prototype, claims, repeats)
        rows.append({
            "claims": size,
            "reference_median_ms": round(reference_ms, 3),
            "indexed_median_ms": round(indexed_ms, 3),
            "speedup": round(reference_ms / indexed_ms, 2) if indexed_ms else None,
            "matched_pairs": len(actual),
            "equivalent": True,
        })
    return {
        "benchmark": "reasoning_structured_claim_matching",
        "kind": "synthetic_algorithm_microbenchmark",
        "repeats": repeats,
        "rows": rows,
        "limitations": [
            "Excludes SQLite, graph traversal, evidence lookup, Pydantic serialization and HTTP overhead.",
            "Synthetic collision distribution is deterministic and may not represent real workspaces.",
            "Timings are machine- and interpreter-dependent; compare on the same host.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[50, 100, 250, 500, 1_000, 2_500])
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    if args.repeats < 3 or any(size < 1 for size in args.sizes):
        parser.error("repeats must be >= 3 and sizes must be positive")
    print(json.dumps(run(args.sizes, args.repeats), indent=2))


if __name__ == "__main__":
    main()
