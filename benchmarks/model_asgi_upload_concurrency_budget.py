"""Estimate concurrent payload-only upload memory; not an RSS/capacity benchmark."""
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

MAX_SOURCE_BYTES = 10 * 1024 * 1024


def _positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def estimate_concurrent_payload_budget(
    source_sizes: Sequence[int], chunk_bytes_assumed_max: int
) -> dict[str, object]:
    """Return a conservative sum of per-upload payload peaks.

    Every listed upload is assumed live at once. Each upload is charged its own
    worst modeled phase (2*S + 2*Base64(S)); this deliberately assumes phases
    can align and excludes all non-payload/process overhead.
    """
    if isinstance(source_sizes, (str, bytes)) or not isinstance(source_sizes, Sequence):
        raise TypeError("source_sizes must be a sequence of positive integers")
    chunk_bytes = _positive_int(chunk_bytes_assumed_max, "chunk_bytes_assumed_max")
    if not source_sizes:
        raise ValueError("source_sizes must contain at least one upload")

    uploads: list[dict[str, int]] = []
    for index, raw_size in enumerate(source_sizes):
        size = _positive_int(raw_size, f"source_sizes[{index}]")
        if size > MAX_SOURCE_BYTES:
            raise ValueError(f"source_sizes[{index}] exceeds the 10 MiB route limit")
        base64_bytes = 4 * ((size + 2) // 3)
        peak = 2 * size + 2 * base64_bytes
        uploads.append({
            "source_bytes": size,
            "base64_characters": base64_bytes,
            "modeled_peak_payload_bytes": peak,
            "chunk_count_if_chunks_at_most_assumed_max": (
                size + chunk_bytes - 1
            ) // chunk_bytes,
        })

    return {
        "concurrent_uploads": len(uploads),
        "assumed_max_chunk_bytes": chunk_bytes,
        "aggregate_source_bytes": sum(item["source_bytes"] for item in uploads),
        "aggregate_base64_characters": sum(
            item["base64_characters"] for item in uploads
        ),
        "conservative_aggregate_peak_payload_bytes": sum(
            item["modeled_peak_payload_bytes"] for item in uploads
        ),
        "uploads": uploads,
        "assumptions": [
            "all listed uploads are simultaneously live",
            "each upload is charged its own worst modeled phase",
            "chunk count is conditional on the assumed maximum chunk size",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bytes", type=int, nargs="+", required=True, dest="source_sizes")
    parser.add_argument("--chunk-bytes", type=int, default=64 * 1024)
    args = parser.parse_args()
    print(json.dumps(
        estimate_concurrent_payload_budget(args.source_sizes, args.chunk_bytes),
        sort_keys=True,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
