"""Probe whole-chunk answer-context budget feasibility.

Synthetic selection model only. It mirrors the current whole-chunk budget
check; it does not open the application or estimate production latency.
"""
from __future__ import annotations

import argparse
import json

CHUNK_SIZE = 1_200
MAX_CHUNKS = 8
PER_DOCUMENT_LIMIT = 3
BUDGETS = (128, 256, 512, 1_024, 1_200, 2_048, 4_096, 8_000)
PROFILES = {
    "full_chunks": [CHUNK_SIZE] * 8,
    "mixed_chunks": [1_200, 900, 600, 300, 300, 300, 300, 300],
    "short_chunks": [120] * 8,
}


def select(lengths: list[int], budget: int) -> dict[str, object]:
    selected: list[int] = []
    omitted: list[dict[str, int | str]] = []
    used = 0
    per_document: dict[str, int] = {}
    # Three candidates per document, ordered like the retrieval result.
    candidates = [
        (f"doc-{index // 3}", f"chunk-{index}", length)
        for index, length in enumerate(lengths)
    ]
    for document_id, chunk_id, length in candidates:
        if len(selected) >= MAX_CHUNKS:
            reason = "max_chunks"
        elif per_document.get(document_id, 0) >= PER_DOCUMENT_LIMIT:
            reason = "per_document_limit"
        elif used + length > budget:
            reason = "context_budget"
        else:
            selected.append(length)
            per_document[document_id] = per_document.get(document_id, 0) + 1
            used += length
            continue
        omitted.append(
            {"document_id": document_id, "chunk_id": chunk_id, "reason": reason}
        )
    return {
        "selected_chunks": len(selected),
        "selected_characters": used,
        "omitted_context_budget": sum(
            item["reason"] == "context_budget" for item in omitted
        ),
        "selected_lengths": selected,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--budgets", type=int, nargs="*", default=list(BUDGETS))
    args = parser.parse_args()
    if any(value < 128 or value > 12_000 for value in args.budgets):
        parser.error("budgets must be within the API's 128..12000 range")
    results = {
        profile: {
            str(budget): select(lengths, budget)
            for budget in args.budgets
        }
        for profile, lengths in PROFILES.items()
    }
    assert results["full_chunks"]["128"]["selected_chunks"] == 0
    assert results["full_chunks"]["1200"]["selected_chunks"] == 1
    assert results["short_chunks"]["128"]["selected_chunks"] == 1
    print(
        json.dumps(
            {
                "model": {
                    "document_chunk_upper_bound": CHUNK_SIZE,
                    "max_chunks": MAX_CHUNKS,
                    "per_document_limit": PER_DOCUMENT_LIMIT,
                    "budgets": args.budgets,
                    "profiles": PROFILES,
                },
                "results": results,
                "interpretation": (
                    "A schema-valid budget below the length of every matching "
                    "whole chunk can produce an empty context. Whole-chunk "
                    "preservation is retained; no excerpt truncation is modeled."
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
