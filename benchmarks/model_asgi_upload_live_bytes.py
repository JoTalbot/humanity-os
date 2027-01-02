"""Model live upload representations; this is arithmetic, not an RSS benchmark.

Run: python benchmarks/model_asgi_upload_live_bytes.py --bytes 10485760 --chunk-bytes 65536
"""
from __future__ import annotations

import argparse
import json


def estimate_live_representations(source_bytes: int, chunk_bytes: int) -> dict[str, int]:
    if isinstance(source_bytes, bool) or not isinstance(source_bytes, int) or source_bytes < 1:
        raise ValueError("source_bytes must be a positive integer")
    if isinstance(chunk_bytes, bool) or not isinstance(chunk_bytes, int) or chunk_bytes < 1:
        raise ValueError("chunk_bytes must be a positive integer")

    chunk_count = (source_bytes + chunk_bytes - 1) // chunk_bytes
    base64_bytes = 4 * ((source_bytes + 2) // 3)
    # At join: original chunks + contiguous joined bytes.
    join_phase = source_bytes * 2
    # At Base64 decode: chunks + joined bytes + encoded bytes + ASCII str.
    base64_phase = source_bytes * 2 + base64_bytes * 2
    return {
        "source_bytes": source_bytes,
        "chunk_bytes_assumed_max": chunk_bytes,
        "chunk_count_if_chunks_at_most_assumed_max": chunk_count,
        "base64_characters": base64_bytes,
        "join_phase_payload_bytes": join_phase,
        "base64_phase_payload_bytes": base64_phase,
        "modeled_peak_payload_bytes": max(join_phase, base64_phase),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bytes", type=int, required=True, dest="source_bytes")
    parser.add_argument(
        "--chunk-bytes",
        type=int,
        default=64 * 1024,
        help="assumed maximum chunk size for a conditional chunk-count estimate (not enforced by the app)",
    )
    args = parser.parse_args()
    print(json.dumps(estimate_live_representations(args.source_bytes, args.chunk_bytes), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
