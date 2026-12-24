"""Probe the interaction between candidate-window starvation and whole-chunk budgets.

Synthetic model only. It preserves newest-document-first candidate ordering,
whole-chunk admission, per-document and total-chunk caps. It does not execute
the application or model workspace/authorship SQL predicates.
"""
from __future__ import annotations

import argparse
import json

DOCUMENTS = 80
CHUNKS_PER_DOCUMENT = 100
NEWEST_DOCUMENT_CHUNK_CHARS = 1_200
OLDER_DOCUMENT_CHUNK_CHARS = 120
CANDIDATE_WINDOWS = (50, 100, 200, 400, 800)
BUDGETS = (128, 512, 1_200, 2_400, 4_096, 8_000)
MAX_CHUNKS = 8
PER_DOCUMENT_LIMIT = 3


def candidates() -> list[tuple[int, int, int]]:
    """Return rows in current recency/ordinal order (newest document first)."""
    return [
        (document, ordinal,
         NEWEST_DOCUMENT_CHUNK_CHARS if document == 0 else OLDER_DOCUMENT_CHUNK_CHARS)
        for document in range(DOCUMENTS)
        for ordinal in range(CHUNKS_PER_DOCUMENT)
    ]


def select(rows: list[tuple[int, int, int]], window: int, budget: int) -> dict:
    selected: list[tuple[int, int, int]] = []
    per_document: dict[int, int] = {}
    used = 0
    omitted_context_budget = 0
    for document, ordinal, length in rows[:window]:
        if len(selected) >= MAX_CHUNKS:
            continue
        if per_document.get(document, 0) >= PER_DOCUMENT_LIMIT:
            continue
        if used + length > budget:
            omitted_context_budget += 1
            continue
        selected.append((document, ordinal, length))
        per_document[document] = per_document.get(document, 0) + 1
        used += length
    return {
        "selected_chunks": len(selected),
        "selected_documents": len({row[0] for row in selected}),
        "selected_characters": used,
        "omitted_context_budget": omitted_context_budget,
        "selected_document_ids": sorted({row[0] for row in selected}),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--windows", type=int, nargs="*", default=list(CANDIDATE_WINDOWS))
    parser.add_argument("--budgets", type=int, nargs="*", default=list(BUDGETS))
    args = parser.parse_args()
    if any(value < 1 for value in args.windows):
        parser.error("candidate windows must be >= 1")
    if any(value < 128 or value > 12_000 for value in args.budgets):
        parser.error("budgets must be within the API's 128..12000 range")

    rows = candidates()
    results = {
        str(budget): {
            str(window): select(rows, window, budget)
            for window in args.windows
        }
        for budget in args.budgets
    }

    # Check known fixture outcomes whenever a custom sweep includes them.
    # Custom --windows/--budgets subsets must remain valid CLI inputs.
    expected = {
        ("128", "50"): 0,
        ("128", "200"): 1,
        ("512", "50"): 0,
        ("512", "200"): 3,
        ("4096", "50"): 3,
        ("4096", "400"): 7,
    }
    for (budget, window), selected_chunks in expected.items():
        if budget in results and window in results[budget]:
            assert results[budget][window]["selected_chunks"] == selected_chunks
    assert all(
        result["selected_chunks"] <= MAX_CHUNKS
        for by_window in results.values()
        for result in by_window.values()
    )

    print(json.dumps({
        "fixture": {
            "documents": DOCUMENTS,
            "chunks_per_document": CHUNKS_PER_DOCUMENT,
            "newest_document_chunk_chars": NEWEST_DOCUMENT_CHUNK_CHARS,
            "older_document_chunk_chars": OLDER_DOCUMENT_CHUNK_CHARS,
            "max_chunks": MAX_CHUNKS,
            "per_document_limit": PER_DOCUMENT_LIMIT,
            "windows": args.windows,
            "budgets": args.budgets,
        },
        "results": results,
        "interpretation": (
            "At low budgets, the newest document's long chunks do not fit. "
            "A fixed top-50 window contains only those chunks, so shorter "
            "matching chunks in older documents are invisible. A wider window "
            "can admit them, but this is a synthetic structural result."
        ),
    }, indent=2))


if __name__ == "__main__":
    main()
