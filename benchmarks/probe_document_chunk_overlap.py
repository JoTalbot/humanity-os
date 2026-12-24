#!/usr/bin/env python3
"""Measure newline-sensitive chunk-count and overlap amplification.

This mirrors DocumentStore._chunk_ranges() without importing application code,
so it remains a dependency-free diagnostic. It is not a production benchmark.
"""
from __future__ import annotations

import argparse
import json
import time

CHUNK_SIZE = 1_200
CHUNK_OVERLAP = 150
DEFAULT_CHARACTERS = 1_000_000


def chunk_ranges(content: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    start = 0
    length = len(content)
    while start < length:
        end = min(start + CHUNK_SIZE, length)
        if end < length:
            boundary = content.rfind("\\n", start + CHUNK_SIZE // 2, end)
            if boundary > start:
                end = boundary + 1
        ranges.append((start, end))
        if end >= length:
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return ranges


def corpus(characters: int, line_width: int | None) -> str:
    if line_width is None:
        return "x" * characters
    if line_width < 2:
        raise ValueError("line width must be at least 2")
    return (("\\n" + "x" * (line_width - 1)) * (characters // line_width + 2))[:characters]


def measure(characters: int, line_width: int | None) -> dict[str, int | float | str | None]:
    content = corpus(characters, line_width)
    started = time.perf_counter()
    ranges = chunk_ranges(content)
    elapsed_ms = (time.perf_counter() - started) * 1_000
    retained = sum(end - start for start, end in ranges)
    assert ranges and ranges[0][0] == 0 and ranges[-1][1] == len(content)
    assert all(0 <= start < end <= len(content) for start, end in ranges)
    assert all(ranges[index][1] > ranges[index + 1][0] for index in range(len(ranges) - 1))
    assert all(content[start:end] for start, end in ranges)
    return {
        "line_width": line_width,
        "source_characters": len(content),
        "chunks": len(ranges),
        "retained_chunk_characters": retained,
        "overlap_amplification": round(retained / len(content), 4),
        "minimum_chunk_characters": min(end - start for start, end in ranges),
        "maximum_chunk_characters": max(end - start for start, end in ranges),
        "chunking_elapsed_ms": round(elapsed_ms, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--characters", type=int, default=DEFAULT_CHARACTERS)
    parser.add_argument(
        "--line-widths",
        default="none,50,600,601,700,1000,1199,1200,1500",
        help="comma-separated widths; use 'none' for no newlines",
    )
    args = parser.parse_args()
    if args.characters < 1:
        parser.error("--characters must be positive")
    results = []
    for raw in args.line_widths.split(","):
        width = None if raw.strip().lower() == "none" else int(raw)
        results.append(measure(args.characters, width))
    print(json.dumps({"chunk_size": CHUNK_SIZE, "overlap": CHUNK_OVERLAP, "results": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
