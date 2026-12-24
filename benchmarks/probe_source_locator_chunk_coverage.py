"""Measure how source page locators intersect overlapping document chunks.

This dependency-free probe mirrors the PDF parser's page-segment locator layout
and DocumentStore._chunk_ranges(). It is synthetic evidence, not a parser test.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

CHUNK_SIZE = 1_200
CHUNK_OVERLAP = 150


@dataclass(frozen=True)
class Locator:
    page: int
    start: int
    end: int


def chunk_ranges(content: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    start = 0
    while start < len(content):
        end = min(start + CHUNK_SIZE, len(content))
        if end < len(content):
            boundary = content.rfind("\n", start + CHUNK_SIZE // 2, end)
            if boundary > start:
                end = boundary + 1
        ranges.append((start, end))
        if end >= len(content):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return ranges


def build_page_document(lengths: list[int]) -> tuple[str, list[Locator]]:
    segments: list[str] = []
    locators: list[Locator] = []
    offset = 0
    for page, length in enumerate(lengths, start=1):
        segment = f"[Page {page}]\n" + (chr(64 + (page - 1) % 26 + 1) * length)
        start = offset + (2 if segments else 0)
        end = start + len(segment)
        locators.append(Locator(page, start, end))
        segments.append(segment)
        offset = end
    return "\n\n".join(segments), locators


def measure(lengths: list[int]) -> dict:
    text, locators = build_page_document(lengths)
    ranges = chunk_ranges(text)
    mapped = []
    for ordinal, (start, end) in enumerate(ranges):
        hits = [
            locator for locator in locators
            if locator.start < end and locator.end > start
        ]
        covered = sum(
            max(0, min(end, item.end) - max(start, item.start))
            for item in hits
        )
        mapped.append({
            "ordinal": ordinal,
            "start_offset": start,
            "end_offset": end,
            "pages": [item.page for item in hits],
            "page_count": len(hits),
            "characters_outside_page_locators": (end - start) - covered,
        })
    assert ranges[0][0] == 0 and ranges[-1][1] == len(text)
    assert all(0 <= start < end <= len(text) for start, end in ranges)
    assert all(item.start < item.end for item in locators)
    assert all(
        any(item.start < end and item.end > start for item in locators)
        for start, end in ranges
    )
    return {
        "page_lengths": lengths,
        "source_characters": len(text),
        "page_count": len(locators),
        "chunk_count": len(ranges),
        "chunks_intersecting_multiple_pages": sum(row["page_count"] > 1 for row in mapped),
        "chunks_with_single_page": sum(row["page_count"] == 1 for row in mapped),
        "max_pages_per_chunk": max(row["page_count"] for row in mapped),
        "chunks": mapped,
    }


def main() -> None:
    scenarios = {
        "short_pages": [300] * 20,
        "medium_pages": [900] * 10,
        "chunk_sized_pages": [1_200] * 8,
        "long_pages": [1_800] * 6,
        "mixed_pages": [250, 2_400, 600, 1_600, 450, 1_900, 700, 1_300],
    }
    results = {name: measure(lengths) for name, lengths in scenarios.items()}
    summary = {
        "chunk_size": CHUNK_SIZE,
        "overlap": CHUNK_OVERLAP,
        "mapping_rule": (
            "half-open interval intersection: locator.start < chunk.end "
            "and locator.end > chunk.start"
        ),
        "scenarios": results,
        "scope": (
            "synthetic page-locator/chunk intersection diagnostic; "
            "not PDF/DOCX parser validation"
        ),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
