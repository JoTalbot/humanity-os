"""Research-only mapping from immutable chunk offsets to parser source locators.

This module deliberately does not import or alter production code. It models the
half-open interval contract and binds each result to the source content digest.
"""
from __future__ import annotations

import hashlib
import json
import re

from collections.abc import Mapping, Sequence
from typing import Any


_DIGEST = re.compile(r"^[a-f0-9]{64}$")


def map_chunk_to_source_locators(
    *,
    source_sha256: str,
    source_text_length: int,
    chunk_start: int,
    chunk_end: int,
    locators: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Return every locator intersecting a chunk using half-open intervals.

    A locator intersects [chunk_start, chunk_end) iff
    locator.start_offset < chunk_end and locator.end_offset > chunk_start.
    Returned intersections are clipped to the chunk range and retain the
    parser-provided locator metadata. All offsets are Python string offsets.
    """
    if not isinstance(source_sha256, str) or not _DIGEST.fullmatch(source_sha256):
        raise ValueError("source_sha256 must be a lowercase SHA-256 hex digest")
    for name, value in (
        ("source_text_length", source_text_length),
        ("chunk_start", chunk_start),
        ("chunk_end", chunk_end),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be an integer")
    if source_text_length < 0:
        raise ValueError("source_text_length must be non-negative")
    if not 0 <= chunk_start < chunk_end <= source_text_length:
        raise ValueError("chunk range must be non-empty and within source text")
    if isinstance(locators, (str, bytes)) or not isinstance(locators, Sequence):
        raise TypeError("locators must be a sequence of mappings")

    matches: list[dict[str, Any]] = []
    for index, locator in enumerate(locators):
        if not isinstance(locator, Mapping):
            raise TypeError(f"locator {index} must be a mapping")
        start = locator.get("start_offset")
        end = locator.get("end_offset")
        for name, value in (("start_offset", start), ("end_offset", end)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"locator {index} {name} must be an integer")
        if not 0 <= start < end <= source_text_length:
            raise ValueError(f"locator {index} range must be non-empty and within source text")
        if start < chunk_end and end > chunk_start:
            intersection_start = max(start, chunk_start)
            intersection_end = min(end, chunk_end)
            matches.append({
                "locator_index": index,
                "locator": dict(locator),
                "intersection_start": intersection_start,
                "intersection_end": intersection_end,
            })

    matches.sort(key=lambda item: (
        item["intersection_start"], item["intersection_end"], item["locator_index"]
    ))
    return {
        "source_sha256": source_sha256,
        "chunk_range": {"start_offset": chunk_start, "end_offset": chunk_end},
        "matches": matches,
    }


def canonical_result_sha256(result: Mapping[str, Any]) -> str:
    """Digest a deterministic JSON representation of the mapping result."""
    encoded = json.dumps(
        result, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
