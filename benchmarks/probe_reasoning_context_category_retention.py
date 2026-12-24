"""Synthetic probe for reasoning-context category retention under a character budget.

This mirrors the current fixed-order list trimming in answering._bounded_reasoning_context.
It deliberately uses synthetic JSON payloads; it is not an application or provider benchmark.

Run:
    python benchmarks/probe_reasoning_context_category_retention.py
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Iterable

# Mirrors the current cap applied to each list in _bounded_reasoning_context.
CATEGORY_CAPS = {
    "claims": 50,
    "relations": 100,
    "claim_assessments": 50,
    "evidence": 40,
    "paths": 50,
    "declared_dependency_paths": 50,
    "contradiction_candidates": 50,
    "potential_contradictions": 50,
    "temporal_claim_differences": 50,
    "limitations": 20,
}

# Mirrors the current source's ordered shrink loop. The omitted categories are
# intentional: they are not visited by that loop.
TRIM_ORDER = (
    "evidence",
    "relations",
    "claim_assessments",
    "potential_contradictions",
    "temporal_claim_differences",
    "declared_dependency_paths",
    "paths",
    "claims",
)

# Approximate serialized item sizes, not measurements from real user data.
ITEM_CHARS = {
    "claims": 520,
    "relations": 260,
    "claim_assessments": 360,
    "evidence": 620,
    "paths": 220,
    "declared_dependency_paths": 260,
    "contradiction_candidates": 300,
    "potential_contradictions": 300,
    "temporal_claim_differences": 240,
    "limitations": 180,
}


def make_item(category: str, index: int) -> dict[str, str]:
    target = ITEM_CHARS[category]
    return {
        "kind": category,
        "id": f"{category}-{index:03d}",
        "payload": "x" * max(0, target - len(category) - 24),
    }


def encode(context: dict) -> str:
    return json.dumps(context, ensure_ascii=False, sort_keys=True)


def initial_context() -> dict:
    context = {
        "id": "synthetic-run",
        "root_claim_id": "synthetic-root",
        "query": "synthetic query used only for budget testing",
        "evidence_independence": None,
    }
    for category, cap in CATEGORY_CAPS.items():
        context[category] = [make_item(category, index) for index in range(cap)]
    return context


def apply_current_trim_policy(budget: int) -> dict:
    """Reproduce the current category trim order and last-resort fallback."""
    context = initial_context()
    for category in TRIM_ORDER:
        minimum = 1 if category == "claims" else 0
        while len(encode(context)) > budget and len(context[category]) > minimum:
            context[category].pop()
    if len(encode(context)) > budget:
        context = {
            "id": str(context.get("id") or "")[:128],
            "root_claim_id": str(context.get("root_claim_id") or "")[:128],
            "query": str(context.get("query") or "")[:256],
            "claims": [],
            "relations": [],
            "claim_assessments": [],
            "evidence": [],
            "evidence_independence": None,
            "paths": [],
            "declared_dependency_paths": [],
            "contradiction_candidates": [],
            "potential_contradictions": [],
            "temporal_claim_differences": [],
            "limitations": [
                "Reasoning context was reduced to fit the provider prompt budget."
            ],
        }
        if len(encode(context)) > budget:
            context = {
                "limitations": [
                    "Reasoning context omitted: prompt budget exceeded."
                ]
            }
    return context


def summarize(budget: int) -> dict:
    result = apply_current_trim_policy(budget)
    counts = {
        category: len(result.get(category, []))
        for category in CATEGORY_CAPS
    }
    retained_categories = sum(count > 0 for count in counts.values())
    return {
        "budget_chars": budget,
        "serialized_chars": len(encode(result)),
        "retained_categories": retained_categories,
        "item_counts": counts,
        "fallback_only": (
            set(result) == {"limitations"}
            and result["limitations"] == [
                "Reasoning context omitted: prompt budget exceeded."
            ]
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--budgets",
        type=int,
        nargs="+",
        default=[24_000, 18_000, 12_000, 8_000, 4_000],
        help="One or more synthetic serialized-context budgets",
    )
    args = parser.parse_args()
    if any(value < 128 for value in args.budgets):
        parser.error("all budgets must be at least 128 characters")
    print(
        json.dumps(
            {
                "benchmark": "reasoning-context-category-retention",
                "mode": "synthetic-current-policy-reproduction",
                "item_character_targets": ITEM_CHARS,
                "results": [summarize(value) for value in args.budgets],
                "limitations": [
                    "Synthetic item sizes; no real graph corpus was sampled.",
                    "Character count is not a tokenizer token count.",
                    "No model provider, network, application database, or production path is used.",
                    "This probe measures retention policy shape, not answer quality.",
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
