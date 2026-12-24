"""Measure chunk-overlap recall and duplicated-context trade-offs.

This standard-library probe isolates the chunk-boundary mechanism used by
DocumentStore. It is synthetic and does not call the production store/API.
"""
from __future__ import annotations

import json

CHUNK_SIZE = 1_200
OVERLAPS = (0, 75, 150, 300)
BOUNDARY = CHUNK_SIZE
BOUNDARY_DISTANCES = range(1, 301)
LEFT_TOKEN = "leftmarker"
RIGHT_TOKEN = "rightmarker"


def chunk_ranges(length: int, overlap: int) -> list[tuple[int, int]]:
    if not 0 <= overlap < CHUNK_SIZE:
        raise ValueError("overlap must be in [0, CHUNK_SIZE)")
    ranges: list[tuple[int, int]] = []
    start = 0
    while start < length:
        end = min(start + CHUNK_SIZE, length)
        ranges.append((start, end))
        if end >= length:
            break
        start = max(end - overlap, start + 1)
    return ranges


def union_length(ranges: list[tuple[int, int]]) -> int:
    if not ranges:
        return 0
    ordered = sorted(ranges)
    total = 0
    current_start, current_end = ordered[0]
    for start, end in ordered[1:]:
        if start > current_end:
            total += current_end - current_start
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    return total + current_end - current_start


def boundary_query_hit(overlap: int, distance: int) -> bool:
    # Place one query term before the first chunk boundary and the other after.
    source = ["x"] * (CHUNK_SIZE * 3)
    left_start = BOUNDARY - distance - len(LEFT_TOKEN)
    right_start = BOUNDARY + 16
    source[left_start:left_start + len(LEFT_TOKEN)] = LEFT_TOKEN
    source[right_start:right_start + len(RIGHT_TOKEN)] = RIGHT_TOKEN
    text = "".join(source)
    terms = (LEFT_TOKEN, RIGHT_TOKEN)
    return any(
        all(term in text[start:end].casefold() for term in terms)
        for start, end in chunk_ranges(len(text), overlap)
    )


def summarize_overlap(overlap: int) -> dict:
    source_length = CHUNK_SIZE * 5 - 137
    ranges = chunk_ranges(source_length, overlap)
    materialized = sum(end - start for start, end in ranges)
    duplicated = materialized - union_length(ranges)
    selected = ranges[:3]
    selected_chars = sum(end - start for start, end in selected)
    selected_duplicate = selected_chars - union_length(selected)
    hits = sum(boundary_query_hit(overlap, distance) for distance in BOUNDARY_DISTANCES)
    return {
        "overlap": overlap,
        "chunk_count": len(ranges),
        "source_characters": source_length,
        "materialized_chunk_characters": materialized,
        "duplicated_characters": duplicated,
        "duplicate_fraction_of_materialized": round(duplicated / materialized, 4),
        "first_three_materialized_characters": selected_chars,
        "first_three_duplicated_characters": selected_duplicate,
        "boundary_queries_hit": hits,
        "boundary_queries_total": len(BOUNDARY_DISTANCES),
        "boundary_query_recall": round(hits / len(BOUNDARY_DISTANCES), 4),
    }


def main() -> None:
    report = {
        "method": "synthetic fixed-width chunks; all query terms must occur in one chunk",
        "chunk_size": CHUNK_SIZE,
        "boundary_distance_sweep": [BOUNDARY_DISTANCES.start, BOUNDARY_DISTANCES.stop - 1],
        "results": [summarize_overlap(overlap) for overlap in OVERLAPS],
        "limitations": [
            "No production database, DocumentStore, AnswerContextBuilder, HTTP path, or ACL predicate is exercised.",
            "The boundary fixture uses one fixed boundary, no newlines, and two synthetic terms.",
            "Recall is only for this constructed boundary-placement sweep, not corpus or user-query recall.",
            "Character duplication is not a relevance metric and does not imply that overlapping chunks should be dropped.",
            "No production chunk-size or overlap change is recommended from this probe.",
        ],
    }
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
