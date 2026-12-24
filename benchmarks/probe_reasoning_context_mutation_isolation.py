"""Probe nested-input mutation in the reasoning-context bounding shape.

This is a stdlib-only structural reproduction, not an import of production code.
It mirrors the shallow top-level projection and nested field clipping in
humanity_os.answering._bounded_reasoning_context().
"""
from __future__ import annotations

import argparse
import copy
import json
import statistics
import time


def make_context(items: int) -> dict:
    return {
        "id": "run-1",
        "root_claim_id": "root-1",
        "query": "why does the system behave this way?",
        "claims": [
            {
                "id": f"claim-{index}",
                "statement": "claim statement " * 60,
                "evidence_ids": [f"evidence-{item}" for item in range(30)],
            }
            for index in range(items)
        ],
        "relations": [
            {"id": f"relation-{index}", "rationale": "relation rationale " * 30}
            for index in range(items)
        ],
        "claim_assessments": [{"id": f"assessment-{index}"} for index in range(items)],
        "evidence": [
            {
                "id": f"evidence-{index}",
                "excerpt": "evidence excerpt " * 50,
                "assessments": [{"id": f"assessment-{n}"} for n in range(4)],
            }
            for index in range(items)
        ],
        "evidence_independence": None,
        "paths": [],
        "declared_dependency_paths": [],
        "contradiction_candidates": [],
        "potential_contradictions": [],
        "temporal_claim_differences": [],
        "limitations": [],
    }


def bound_like_production(context: dict, max_chars: int) -> dict:
    compact = {
        key: context.get(key)
        for key in (
            "id", "root_claim_id", "query", "claims", "relations",
            "claim_assessments", "evidence", "evidence_independence", "paths",
            "declared_dependency_paths", "contradiction_candidates",
            "potential_contradictions", "temporal_claim_differences", "limitations",
        )
    }
    list_keys = (
        "claims", "relations", "claim_assessments", "evidence", "paths",
        "declared_dependency_paths", "contradiction_candidates",
        "potential_contradictions", "temporal_claim_differences", "limitations",
    )
    for key in list_keys:
        compact[key] = compact.get(key) or []

    for claim in compact["claims"]:
        if isinstance(claim.get("statement"), str):
            claim["statement"] = claim["statement"][:600]
        claim["evidence_ids"] = claim.get("evidence_ids", [])[:20]
    for relation in compact["relations"]:
        if isinstance(relation.get("rationale"), str):
            relation["rationale"] = relation["rationale"][:300]
    for item in compact["evidence"]:
        if isinstance(item.get("excerpt"), str):
            item["excerpt"] = item["excerpt"][:400]
        item["assessments"] = item.get("assessments", [])[:2]

    limits = (
        ("claims", 50), ("relations", 100), ("claim_assessments", 50),
        ("evidence", 40), ("paths", 50), ("declared_dependency_paths", 50),
        ("contradiction_candidates", 50), ("potential_contradictions", 50),
        ("temporal_claim_differences", 50), ("limitations", 20),
    )
    for key, limit in limits:
        compact[key] = compact[key][:limit]

    encoded = json.dumps(compact, ensure_ascii=False, sort_keys=True)
    for key in (
        "evidence", "relations", "claim_assessments",
        "potential_contradictions", "temporal_claim_differences",
        "declared_dependency_paths", "paths", "claims",
    ):
        while len(encoded) > max_chars and len(compact[key]) > (1 if key == "claims" else 0):
            compact[key].pop()
            encoded = json.dumps(compact, ensure_ascii=False, sort_keys=True)
    return compact


def bound_deepcopy(context: dict, max_chars: int) -> dict:
    return bound_like_production(copy.deepcopy(context), max_chars)


def bound_item_copy(context: dict, max_chars: int) -> dict:
    # Only these item dictionaries have top-level fields rewritten by the
    # production-shaped routine; copying them is enough to isolate the input.
    isolated = {
        **context,
        "claims": [dict(item) for item in context.get("claims", [])],
        "relations": [dict(item) for item in context.get("relations", [])],
        "evidence": [dict(item) for item in context.get("evidence", [])],
    }
    return bound_like_production(isolated, max_chars)


def verify() -> dict:
    original = make_context(8)
    snapshot = copy.deepcopy(original)
    shallow = bound_like_production(original, max_chars=2_500)
    assert len(original["claims"]) == len(snapshot["claims"])
    assert len(original["evidence"]) == len(snapshot["evidence"])
    changed = {
        "claim_statement": len(original["claims"][0]["statement"])
        != len(snapshot["claims"][0]["statement"]),
        "claim_evidence_ids": len(original["claims"][0]["evidence_ids"])
        != len(snapshot["claims"][0]["evidence_ids"]),
        "relation_rationale": len(original["relations"][0]["rationale"])
        != len(snapshot["relations"][0]["rationale"]),
        "evidence_excerpt": len(original["evidence"][0]["excerpt"])
        != len(snapshot["evidence"][0]["excerpt"]),
        "evidence_assessments": len(original["evidence"][0]["assessments"])
        != len(snapshot["evidence"][0]["assessments"]),
    }
    assert all(changed.values()), changed

    deep_input = make_context(8)
    deep_snapshot = copy.deepcopy(deep_input)
    deep_output = bound_deepcopy(deep_input, max_chars=2_500)
    assert deep_input == deep_snapshot
    item_input = make_context(8)
    item_snapshot = copy.deepcopy(item_input)
    item_output = bound_item_copy(item_input, max_chars=2_500)
    assert item_input == item_snapshot
    assert deep_output == item_output == shallow
    return {
        "outer_list_membership_preserved": (
            len(original["claims"]) == 8 and len(original["evidence"]) == 8
        ),
        "nested_fields_mutated_by_shallow_shape": changed,
        "deepcopy_candidate_preserves_input": deep_input == deep_snapshot,
        "item_dict_copy_preserves_input": item_input == item_snapshot,
        "bounded_output_equivalent": shallow == deep_output == item_output,
    }


def timed(function, items: int, repeats: int) -> tuple[float, float]:
    samples = []
    for _ in range(repeats):
        context = make_context(items)
        started = time.perf_counter()
        function(context, max_chars=24_000)
        samples.append((time.perf_counter() - started) * 1_000)
    ordered = sorted(samples)
    return statistics.median(samples), ordered[int(0.95 * (len(ordered) - 1))]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=25)
    parser.add_argument("--sizes", type=int, nargs="+", default=[8, 50, 200])
    args = parser.parse_args()
    if args.repeats < 3 or any(size < 1 for size in args.sizes):
        parser.error("repeats must be >= 3 and sizes must be positive")
    print("Correctness:", json.dumps(verify(), sort_keys=True))
    print("Timing (synthetic in-process, milliseconds; median / p95):")
    for size in args.sizes:
        shallow = timed(bound_like_production, size, args.repeats)
        item_copy = timed(bound_item_copy, size, args.repeats)
        deep = timed(bound_deepcopy, size, args.repeats)
        print(
            f"items={size}: shallow={shallow[0]:.3f}/{shallow[1]:.3f} "
            f"item-copy={item_copy[0]:.3f}/{item_copy[1]:.3f} "
            f"deepcopy={deep[0]:.3f}/{deep[1]:.3f}"
        )


if __name__ == "__main__":
    main()
