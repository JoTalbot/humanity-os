"""Measure newline-aware chunk-count and overlap amplification.

This is a stdlib-only model of DocumentStore._chunk_ranges. It deliberately
does not import the application or claim production corpus/latency results.
Run with: python benchmarks/probe_newline_chunk_amplification.py
"""
from __future__ import annotations

import json

CHUNK_SIZE = 1_200
CHUNK_OVERLAP = 150
MAX_DOCUMENT_CHARS = 1_000_000


def chunk_ranges(content: str) -> list[tuple[int, int]]:
    """Mirror the current newline-aware DocumentStore range selection."""
    ranges: list[tuple[int, int]] = []
    start = 0
    length = len(content)
    while start < length:
        end = min(start + CHUNK_SIZE, length)
        if end < length:
            boundary = content.rfind("\n", start + CHUNK_SIZE // 2, end)
            if boundary > start:
                end = boundary + 1
        ranges.append((start, end))
        if end >= length:
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return ranges


def make_early_boundary_fixture(length: int) -> str:
    """Put one newline at the earliest eligible offset of each search window.

    Newlines are spaced by half a nominal chunk. This is intentionally sparse:
    denser placement makes rfind() select a later newline in the current window,
    so it would not model the earliest eligible boundary.
    """
    chars = ["x"] * length
    position = CHUNK_SIZE // 2
    stride = CHUNK_SIZE // 2
    while position < length:
        chars[position] = "\n"
        position += stride
    return "".join(chars)


def summarize(name: str, content: str) -> dict[str, int | float | str]:
    ranges = chunk_ranges(content)
    chunk_chars = [end - start for start, end in ranges]
    materialized = sum(chunk_chars)
    duplicated = materialized - len(content)
    return {
        "fixture": name,
        "source_chars": len(content),
        "chunk_count": len(ranges),
        "min_chunk_chars": min(chunk_chars, default=0),
        "mean_chunk_chars": round(materialized / len(ranges), 2) if ranges else 0,
        "max_chunk_chars": max(chunk_chars, default=0),
        "materialized_chars": materialized,
        "duplicated_chars": duplicated,
        "duplication_pct_of_source": round(100 * duplicated / len(content), 2)
        if content else 0,
    }


def main() -> int:
    lengths = (100_000, 500_000, MAX_DOCUMENT_CHARS)
    results = []
    for length in lengths:
        results.append(summarize("no_newlines", "x" * length))
        results.append(
            summarize("earliest_eligible_newline", make_early_boundary_fixture(length))
        )
    print(json.dumps({
        "model": "DocumentStore._chunk_ranges mirror",
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
        "results": results,
        "limitations": [
            "synthetic text only; no production corpus sampled",
            "counts and character amplification only; no SQLite, FTS, RSS, or latency measured",
            "does not import or execute production application code",
        ],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
