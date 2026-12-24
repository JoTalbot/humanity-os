"""Probe Unicode grapheme splits in the current document chunk boundary algorithm.

This is a dependency-free, synthetic diagnostic. It mirrors DocumentStore._chunk_ranges
at the inspected source revision; it does not import or alter production code.
"""
from __future__ import annotations

import json
import unicodedata

CHUNK_SIZE = 1_200
CHUNK_OVERLAP = 150


def chunk_ranges(content: str) -> list[tuple[int, int]]:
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


def is_extend(char: str) -> bool:
    code = ord(char)
    return (
        unicodedata.combining(char) != 0
        or 0xFE00 <= code <= 0xFE0F
        or 0xE0100 <= code <= 0xE01EF
        or 0x1F3FB <= code <= 0x1F3FF
    )


def boundary_splits_cluster(text: str, offset: int) -> bool:
    if not 0 < offset < len(text):
        return False
    left, right = text[offset - 1], text[offset]
    if is_extend(right) or left == "\u200d" or right == "\u200d":
        return True
    if 0x1F1E6 <= ord(left) <= 0x1F1FF and 0x1F1E6 <= ord(right) <= 0x1F1FF:
        run = 0
        index = offset - 1
        while index >= 0 and 0x1F1E6 <= ord(text[index]) <= 0x1F1FF:
            run += 1
            index -= 1
        return run % 2 == 1
    return False


def cases() -> list[tuple[str, str, int]]:
    return [
        ("combining_mark", "e\u0301", CHUNK_SIZE - 1),
        ("emoji_zwj", "👩\u200d💻", CHUNK_SIZE - 1),
        ("emoji_modifier", "👍🏽", CHUNK_SIZE - 1),
        ("regional_indicator_pair", "🇺🇦", CHUNK_SIZE - 1),
        ("variation_selector", "✈️", CHUNK_SIZE - 1),
    ]


def main() -> None:
    results = []
    for name, cluster, prefix_length in cases():
        text = ("x" * prefix_length) + cluster + (" y" * CHUNK_SIZE)
        ranges = chunk_ranges(text)
        split_offsets = [
            end for _, end in ranges[:-1] if boundary_splits_cluster(text, end)
        ]
        fragments = [
            {
                "ordinal": ordinal,
                "start": start,
                "end": end,
                "starts_with_extend": is_extend(text[start]) if start < len(text) else False,
                "ends_after_zwj": end > 0 and text[end - 1] == "\u200d",
            }
            for ordinal, (start, end) in enumerate(ranges)
        ]
        results.append({
            "case": name,
            "cluster_codepoints": len(cluster),
            "chunk_count": len(ranges),
            "split_boundary_offsets": split_offsets,
            "split_count": len(split_offsets),
            "ranges": fragments,
        })
    summary = {
        "algorithm": "DocumentStore._chunk_ranges source-equivalent copy",
        "chunk_size": CHUNK_SIZE,
        "overlap": CHUNK_OVERLAP,
        "cases": results,
        "split_cases": sum(bool(row["split_count"]) for row in results),
        "case_count": len(results),
        "scope": "synthetic Unicode boundary probe; not full UAX #29 conformance",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
